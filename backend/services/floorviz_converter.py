"""DXF to semantic building geometry.

This module implements the small FloorViz-style subset FireSafe needs:
DXF entities are converted to metric linework, parallel wall faces are paired,
openings are projected onto walls, and Three.js-friendly boxes are emitted.
It intentionally does not include raster/PDF/VR features.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO, StringIO
import math
import re
from typing import Iterable

import ezdxf
from ezdxf import recover
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union


ANNOTATION_LAYER = re.compile(
    r"dim|text|border|center|hatch|hidden|phantom|defpoint|axis|title|标注|文字|图框|中心线|轴线",
    re.IGNORECASE,
)
WALL_LAYER = re.compile(r"wall|a-wall|墙", re.IGNORECASE)
DOOR_LAYER = re.compile(r"door|a-door|门", re.IGNORECASE)
WINDOW_LAYER = re.compile(r"window|glaz|a-window|窗", re.IGNORECASE)
FURNITURE_LAYER = re.compile(r"furn|furniture|fixture|家具", re.IGNORECASE)


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True)
class Segment:
    start: Point
    end: Point
    layer: str
    entity_type: str

    @property
    def length(self) -> float:
        return math.hypot(self.end.x - self.start.x, self.end.y - self.start.y)

    @property
    def direction(self) -> tuple[float, float]:
        length = self.length
        if length < 1e-9:
            return 1.0, 0.0
        return (self.end.x - self.start.x) / length, (self.end.y - self.start.y) / length


@dataclass(frozen=True)
class Wall:
    start: Point
    end: Point
    thickness: float
    height: float
    confidence: float
    paired: bool

    @property
    def length(self) -> float:
        return math.hypot(self.end.x - self.start.x, self.end.y - self.start.y)


def _angle_difference(a: Segment, b: Segment) -> float:
    ad = math.atan2(a.end.y - a.start.y, a.end.x - a.start.x)
    bd = math.atan2(b.end.y - b.start.y, b.end.x - b.start.x)
    delta = abs(ad - bd) % math.pi
    return min(delta, math.pi - delta)


def _pair_geometry(a: Segment, b: Segment) -> tuple[Point, Point, float, float, float] | None:
    """Return centerline, face distance, long-side overlap and length ratio."""
    ux, uy = a.direction
    nx, ny = -uy, ux
    origin = a.start

    def axial(point: Point) -> float:
        return (point.x - origin.x) * ux + (point.y - origin.y) * uy

    def normal(point: Point) -> float:
        return (point.x - origin.x) * nx + (point.y - origin.y) * ny

    a0, a1 = sorted((axial(a.start), axial(a.end)))
    b0, b1 = sorted((axial(b.start), axial(b.end)))
    start_t, end_t = max(a0, b0), min(a1, b1)
    overlap = end_t - start_t
    if overlap <= 0:
        return None
    overlap_ratio = overlap / max(0.001, max(a.length, b.length))
    length_ratio = min(a.length, b.length) / max(0.001, max(a.length, b.length))
    offset = (normal(b.start) + normal(b.end)) / 2
    distance = abs(offset)
    center_offset = offset / 2
    start = Point(origin.x + ux * start_t + nx * center_offset, origin.y + uy * start_t + ny * center_offset)
    end = Point(origin.x + ux * end_t + nx * center_offset, origin.y + uy * end_t + ny * center_offset)
    return start, end, distance, overlap_ratio, length_ratio


def _nearest_wall(point: Point, walls: list[Wall], max_distance: float = 1.2) -> tuple[int, float] | None:
    best: tuple[int, float, float] | None = None
    for index, wall in enumerate(walls):
        dx = wall.end.x - wall.start.x
        dy = wall.end.y - wall.start.y
        length_sq = dx * dx + dy * dy
        if length_sq < 1e-9:
            continue
        t = max(0.0, min(1.0, ((point.x - wall.start.x) * dx + (point.y - wall.start.y) * dy) / length_sq))
        px = wall.start.x + t * dx
        py = wall.start.y + t * dy
        distance = math.hypot(point.x - px, point.y - py)
        if distance <= max_distance and (best is None or distance < best[2]):
            best = index, t, distance
    return (best[0], best[1]) if best else None


class FloorVizConverter:
    def __init__(self, wall_height: float = 3.0, wall_thickness: float = 0.2):
        self.wall_height = max(2.0, min(wall_height, 8.0))
        self.wall_thickness = max(0.08, min(wall_thickness, 0.6))

    def convert(self, content: bytes, file_name: str) -> dict:
        text = content.decode("utf-8", errors="ignore")
        try:
            document = ezdxf.read(StringIO(text))
            audit_errors: list[str] = []
        except Exception:
            try:
                document, auditor = recover.read(BytesIO(content))
                audit_errors = [str(error) for error in auditor.errors[:8]]
            except Exception:
                document = None
                audit_errors = ["DXF 结构不完整，已使用兼容解析器恢复基础实体"]

        if document is not None:
            scale = self._drawing_scale(document)
            segments, labels = self._extract(document.modelspace(), scale)
        else:
            segments, labels = self._extract_ascii(text)
            scale = self._infer_scale(segments)
            segments = [Segment(Point(item.start.x * scale, item.start.y * scale), Point(item.end.x * scale, item.end.y * scale), item.layer, item.entity_type) for item in segments]
            labels = [(Point(point.x * scale, point.y * scale), label) for point, label in labels]
        usable = [segment for segment in segments if segment.length >= 0.08]
        if len(usable) < 4:
            raise ValueError("DXF 中没有足够的可用建筑线段")

        explicit_walls = [segment for segment in usable if WALL_LAYER.search(segment.layer)]
        candidates = explicit_walls or [
            segment for segment in usable
            if not ANNOTATION_LAYER.search(segment.layer)
            and segment.entity_type not in {"ARC", "CIRCLE"}
            and segment.length >= 0.45
        ]
        walls = self._detect_walls(candidates, bool(explicit_walls))
        if not walls:
            raise ValueError("没有识别到墙体，请检查墙体图层或图纸比例")

        door_segments = [segment for segment in usable if DOOR_LAYER.search(segment.layer)]
        window_segments = [segment for segment in usable if WINDOW_LAYER.search(segment.layer)]
        furniture_segments = [segment for segment in usable if FURNITURE_LAYER.search(segment.layer)]
        openings = self._detect_openings(door_segments, window_segments, walls)
        wall_boxes, doors, windows = self._build_boxes(walls, openings)
        furniture = self._build_furniture(furniture_segments)
        rooms = self._detect_rooms(walls, labels)
        bounds = self._bounds(walls)

        warnings: list[str] = audit_errors
        if not explicit_walls:
            warnings.append("未发现明确 WALL 图层，已通过平行线配对推断墙体")
        if not door_segments:
            warnings.append("未发现明确 DOOR 图层")
        if not window_segments:
            warnings.append("未发现明确 WINDOW 图层")

        return {
            "schema": "firesafe-semantic-model@1",
            "engine": "floorviz-style",
            "source": {"fileName": file_name, "scaleToMeters": scale},
            "bounds": bounds,
            "walls": wall_boxes,
            "doors": doors,
            "windows": windows,
            "furniture": furniture,
            "rooms": rooms,
            "metadata": {
                "sourceSegments": len(usable),
                "wallCenterlines": len(walls),
                "wallBoxes": len(wall_boxes),
                "pairedWalls": sum(1 for wall in walls if wall.paired),
                "doorCount": len(doors),
                "windowCount": len(windows),
                "furnitureCount": len(furniture),
                "roomCount": len(rooms),
            },
            "warnings": warnings,
        }

    def _drawing_scale(self, document) -> float:
        unit_code = int(document.header.get("$INSUNITS", 0) or 0)
        unit_scales = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
        if unit_code in unit_scales:
            return unit_scales[unit_code]

        points: list[tuple[float, float]] = []
        for entity in document.modelspace():
            try:
                if entity.dxftype() == "LINE":
                    points.extend(((entity.dxf.start.x, entity.dxf.start.y), (entity.dxf.end.x, entity.dxf.end.y)))
            except Exception:
                continue
        if not points:
            return 1.0
        span = max(max(x for x, _ in points) - min(x for x, _ in points), max(y for _, y in points) - min(y for _, y in points))
        return self._scale_from_span(span)

    def _infer_scale(self, segments: list[Segment]) -> float:
        if not segments:
            return 1.0
        xs = [value for segment in segments for value in (segment.start.x, segment.end.x)]
        ys = [value for segment in segments for value in (segment.start.y, segment.end.y)]
        return self._scale_from_span(max(max(xs) - min(xs), max(ys) - min(ys)))

    @staticmethod
    def _scale_from_span(span: float) -> float:
        if span > 2000:
            return 0.001
        if span > 200:
            return 0.01
        return 1.0

    def _extract_ascii(self, text: str) -> tuple[list[Segment], list[tuple[Point, str]]]:
        """Read basic entities from minimal DXF files rejected by strict parsers."""
        lines = text.replace("\r", "").split("\n")
        pairs: list[tuple[int, str]] = []
        for index in range(0, len(lines) - 1, 2):
            try:
                pairs.append((int(lines[index].strip()), lines[index + 1].strip()))
            except ValueError:
                continue

        segments: list[Segment] = []
        labels: list[tuple[Point, str]] = []
        current_type = ""
        values: dict[int, list[str]] = {}

        def number(code: int, position: int = 0, default: float = 0.0) -> float:
            try:
                return float(values.get(code, [])[position])
            except (IndexError, ValueError):
                return default

        def flush() -> None:
            nonlocal values, current_type
            layer = values.get(8, ["0"])[0]
            if current_type == "LINE":
                segments.append(Segment(Point(number(10), number(20)), Point(number(11), number(21)), layer, current_type))
            elif current_type == "LWPOLYLINE":
                xs, ys = values.get(10, []), values.get(20, [])
                points = [Point(float(x), float(y)) for x, y in zip(xs, ys)]
                for point_index in range(1, len(points)):
                    segments.append(Segment(points[point_index - 1], points[point_index], layer, current_type))
                closed = int(number(70)) & 1
                if closed and len(points) > 2:
                    segments.append(Segment(points[-1], points[0], layer, current_type))
            elif current_type in {"ARC", "CIRCLE"}:
                center = Point(number(10), number(20))
                radius = number(40)
                start = math.radians(number(50, default=0.0))
                end = math.radians(number(51, default=360.0))
                if end <= start:
                    end += math.tau
                steps = max(12, math.ceil((end - start) / (math.pi / 18)))
                points = [Point(center.x + math.cos(start + (end - start) * i / steps) * radius, center.y + math.sin(start + (end - start) * i / steps) * radius) for i in range(steps + 1)]
                for point_index in range(1, len(points)):
                    segments.append(Segment(points[point_index - 1], points[point_index], layer, current_type))
            elif current_type in {"TEXT", "MTEXT"} and values.get(1):
                labels.append((Point(number(10), number(20)), values[1][0]))
            values = {}

        for code, value in pairs:
            if code == 0:
                flush()
                current_type = value
            else:
                values.setdefault(code, []).append(value)
        flush()
        return segments, labels

    def _extract(self, entities: Iterable, scale: float) -> tuple[list[Segment], list[tuple[Point, str]]]:
        segments: list[Segment] = []
        labels: list[tuple[Point, str]] = []

        def visit(entity, inherited_layer: str = "0", depth: int = 0) -> None:
            if depth > 8:
                return
            kind = entity.dxftype()
            layer = getattr(entity.dxf, "layer", inherited_layer) or inherited_layer
            if kind == "INSERT":
                try:
                    for child in entity.virtual_entities():
                        visit(child, layer, depth + 1)
                except Exception:
                    return
                return
            try:
                if kind == "LINE":
                    start, end = entity.dxf.start, entity.dxf.end
                    segments.append(Segment(Point(start.x * scale, start.y * scale), Point(end.x * scale, end.y * scale), layer, kind))
                elif kind in {"LWPOLYLINE", "POLYLINE"}:
                    if kind == "LWPOLYLINE":
                        raw_points = [(point[0], point[1]) for point in entity.get_points("xy")]
                    else:
                        raw_points = [(vertex.dxf.location.x, vertex.dxf.location.y) for vertex in entity.vertices]
                    points = [Point(x * scale, y * scale) for x, y in raw_points]
                    for index in range(1, len(points)):
                        segments.append(Segment(points[index - 1], points[index], layer, kind))
                    if entity.is_closed and len(points) > 2:
                        segments.append(Segment(points[-1], points[0], layer, kind))
                elif kind in {"ARC", "CIRCLE"}:
                    center, radius = entity.dxf.center, float(entity.dxf.radius)
                    start_angle = math.radians(float(getattr(entity.dxf, "start_angle", 0.0)))
                    end_angle = math.radians(float(getattr(entity.dxf, "end_angle", 360.0)))
                    if end_angle <= start_angle:
                        end_angle += math.tau
                    steps = max(12, math.ceil((end_angle - start_angle) / (math.pi / 18)))
                    points = [Point((center.x + math.cos(start_angle + (end_angle - start_angle) * i / steps) * radius) * scale, (center.y + math.sin(start_angle + (end_angle - start_angle) * i / steps) * radius) * scale) for i in range(steps + 1)]
                    for index in range(1, len(points)):
                        segments.append(Segment(points[index - 1], points[index], layer, kind))
                elif kind in {"TEXT", "MTEXT", "ATTRIB"}:
                    insert = entity.dxf.insert
                    value = entity.plain_mtext() if kind == "MTEXT" else entity.dxf.text
                    if value and value.strip():
                        labels.append((Point(insert.x * scale, insert.y * scale), value.strip()))
            except Exception:
                return

        for item in entities:
            visit(item)
        return segments, labels

    def _detect_walls(self, segments: list[Segment], explicit: bool) -> list[Wall]:
        walls: list[Wall] = []
        used: set[int] = set()
        ordered = sorted(range(len(segments)), key=lambda index: segments[index].length, reverse=True)
        for index in ordered:
            if index in used:
                continue
            first = segments[index]
            best: tuple[float, int, Point, Point, float, float, float] | None = None
            for other_index in ordered:
                if other_index == index or other_index in used:
                    continue
                second = segments[other_index]
                if _angle_difference(first, second) > math.radians(4):
                    continue
                paired = _pair_geometry(first, second)
                if not paired:
                    continue
                start, end, distance, overlap_ratio, length_ratio = paired
                if not 0.07 <= distance <= 0.55:
                    continue
                if overlap_ratio < 0.62 or length_ratio < 0.68:
                    continue
                score = abs(distance - self.wall_thickness) + (1 - overlap_ratio) * 0.45 + (1 - length_ratio) * 0.25
                if best is None or score < best[0]:
                    best = score, other_index, start, end, distance, overlap_ratio, length_ratio
            if best:
                _, other_index, start, end, distance, overlap_ratio, _ = best
                used.update((index, other_index))
                walls.append(Wall(start, end, distance, self.wall_height, min(0.99, 0.72 + overlap_ratio * 0.27), True))

        if explicit:
            for index in ordered:
                if index not in used and segments[index].length >= 0.35:
                    segment = segments[index]
                    walls.append(Wall(segment.start, segment.end, self.wall_thickness, self.wall_height, 0.78, False))
        elif len(walls) < 4:
            for index in ordered:
                segment = segments[index]
                if index not in used and segment.length >= 2.0:
                    walls.append(Wall(segment.start, segment.end, self.wall_thickness, self.wall_height, 0.45, False))
        return walls

    def _detect_openings(self, doors: list[Segment], windows: list[Segment], walls: list[Wall]) -> dict[int, list[dict]]:
        result: dict[int, list[dict]] = {}
        for kind, segments, minimum, maximum in (("door", doors, 0.5, 2.5), ("window", windows, 0.3, 3.5)):
            for segment in segments:
                if segment.entity_type in {"ARC", "CIRCLE"}:
                    continue
                width = segment.length
                if not minimum <= width <= maximum:
                    continue
                if kind == "door" and width > 1.8:
                    width /= math.sqrt(2)
                midpoint = Point((segment.start.x + segment.end.x) / 2, (segment.start.y + segment.end.y) / 2)
                anchors = [midpoint] if kind == "window" else [segment.start, segment.end, midpoint]
                matches = [(anchor, _nearest_wall(anchor, walls, max_distance=0.75)) for anchor in anchors]
                matches = [(anchor, match) for anchor, match in matches if match is not None]
                if not matches:
                    continue
                anchor, nearest = min(
                    matches,
                    key=lambda item: self._point_wall_distance(item[0], walls[item[1][0]]),
                )
                wall_index, t = nearest
                if kind == "window" and self._segment_wall_angle_difference(segment, walls[wall_index]) > math.radians(18):
                    continue
                existing = result.setdefault(wall_index, [])
                duplicate = any(
                    item["kind"] == kind
                    and abs(item["t"] - t) * walls[wall_index].length < max(0.2, min(item["width"], width) * 0.45)
                    for item in existing
                )
                if not duplicate:
                    existing.append({
                        "kind": kind,
                        "t": t,
                        "width": width,
                        "anchor": {"x": anchor.x, "y": anchor.y},
                    })
        return result

    def _build_boxes(self, walls: list[Wall], openings: dict[int, list[dict]]) -> tuple[list[dict], list[dict], list[dict]]:
        wall_boxes: list[dict] = []
        doors: list[dict] = []
        windows: list[dict] = []
        for wall_index, wall in enumerate(walls):
            length = wall.length
            if length < 0.05:
                continue
            intervals = []
            for opening in openings.get(wall_index, []):
                half = min(opening["width"] / length / 2, 0.45)
                intervals.append((
                    max(0.0, opening["t"] - half),
                    min(1.0, opening["t"] + half),
                    opening["kind"],
                ))
            intervals.sort(key=lambda item: item[0])
            cursor = 0.0
            for start_t, end_t, kind in intervals:
                if start_t > cursor + 0.01:
                    wall_boxes.append(self._wall_box(wall, cursor, start_t))
                if kind == "window":
                    wall_boxes.append(self._wall_box(wall, start_t, end_t, height=0.9, center_y=0.45))
                    header_height = max(0.0, wall.height - 2.1)
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=2.1 + header_height / 2))
                elif kind == "door":
                    header_height = max(0.0, wall.height - 2.1)
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=2.1 + header_height / 2))
                opening_box = self._opening_box(wall, start_t, end_t, kind)
                (doors if kind == "door" else windows).append(opening_box)
                cursor = max(cursor, end_t)
            if cursor < 0.99:
                wall_boxes.append(self._wall_box(wall, cursor, 1.0))
        return wall_boxes, doors, windows

    def _wall_box(self, wall: Wall, start_t: float, end_t: float, height: float | None = None, center_y: float | None = None) -> dict:
        dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
        sx, sy = wall.start.x + dx * start_t, wall.start.y + dy * start_t
        ex, ey = wall.start.x + dx * end_t, wall.start.y + dy * end_t
        length = math.hypot(ex - sx, ey - sy)
        box_height = wall.height if height is None else height
        box_center_y = box_height / 2 if center_y is None else center_y
        return {
            "type": "wall",
            "position": {"x": round((sx + ex) / 2, 4), "y": round(box_center_y, 4), "z": round(-(sy + ey) / 2, 4)},
            "dimensions": {"width": round(length, 4), "height": round(box_height, 4), "depth": round(wall.thickness, 4)},
            "rotationY": round(-math.atan2(ey - sy, ex - sx), 6),
            "confidence": round(wall.confidence, 3),
            "paired": wall.paired,
        }

    def _opening_box(self, wall: Wall, start_t: float, end_t: float, kind: str) -> dict:
        dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
        sx, sy = wall.start.x + dx * start_t, wall.start.y + dy * start_t
        ex, ey = wall.start.x + dx * end_t, wall.start.y + dy * end_t
        width = math.hypot(ex - sx, ey - sy)
        rotation = -math.atan2(ey - sy, ex - sx)
        if kind == "door":
            return {
                "type": "door",
                "position": {"x": round((sx + ex) / 2, 4), "y": 1.05, "z": round(-(sy + ey) / 2, 4)},
                "dimensions": {"width": round(width, 4), "height": 2.1, "depth": 0.05},
                "rotationY": round(rotation, 6),
            }
        return {
            "type": "window",
            "position": {"x": round((sx + ex) / 2, 4), "y": 1.5, "z": round(-(sy + ey) / 2, 4)},
            "dimensions": {"width": round(width, 4), "height": 1.2, "depth": round(max(0.03, wall.thickness * 0.2), 4)},
            "rotationY": round(rotation, 6),
            "sillHeight": 0.9,
        }

    @staticmethod
    def _point_wall_distance(point: Point, wall: Wall) -> float:
        dx = wall.end.x - wall.start.x
        dy = wall.end.y - wall.start.y
        length_sq = dx * dx + dy * dy
        if length_sq < 1e-9:
            return math.inf
        t = max(0.0, min(1.0, ((point.x - wall.start.x) * dx + (point.y - wall.start.y) * dy) / length_sq))
        return math.hypot(point.x - (wall.start.x + t * dx), point.y - (wall.start.y + t * dy))

    @staticmethod
    def _segment_wall_angle_difference(segment: Segment, wall: Wall) -> float:
        segment_angle = math.atan2(segment.end.y - segment.start.y, segment.end.x - segment.start.x)
        wall_angle = math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x)
        delta = abs(segment_angle - wall_angle) % math.pi
        return min(delta, math.pi - delta)

    def _build_furniture(self, segments: list[Segment]) -> list[dict]:
        """Keep furniture linework visible as low, non-structural 3D outlines."""
        furniture: list[dict] = []
        seen: set[tuple[int, int, int, int]] = set()
        for segment in segments:
            if not 0.08 <= segment.length <= 5.0:
                continue
            forward = (
                round(segment.start.x * 100), round(segment.start.y * 100),
                round(segment.end.x * 100), round(segment.end.y * 100),
            )
            backward = (forward[2], forward[3], forward[0], forward[1])
            key = min(forward, backward)
            if key in seen:
                continue
            seen.add(key)
            height = 0.5
            furniture.append({
                "type": "furniture",
                "position": {
                    "x": round((segment.start.x + segment.end.x) / 2, 4),
                    "y": round(height / 2, 4),
                    "z": round(-(segment.start.y + segment.end.y) / 2, 4),
                },
                "dimensions": {
                    "width": round(segment.length, 4),
                    "height": height,
                    "depth": 0.035,
                },
                "rotationY": round(-math.atan2(segment.end.y - segment.start.y, segment.end.x - segment.start.x), 6),
            })
        return furniture

    def _detect_rooms(self, walls: list[Wall], labels: list[tuple[Point, str]]) -> list[dict]:
        lines = self._room_boundary_lines(walls)
        polygons = list(polygonize(unary_union(lines)))
        rooms = []
        for polygon in sorted(polygons, key=lambda item: item.area, reverse=True):
            if polygon.area < 1.0:
                continue
            centroid = polygon.centroid
            label = "房间"
            if labels:
                nearest = min(labels, key=lambda item: math.hypot(item[0].x - centroid.x, item[0].y - centroid.y))
                if math.hypot(nearest[0].x - centroid.x, nearest[0].y - centroid.y) < max(2.5, math.sqrt(polygon.area)):
                    label = nearest[1]
            coordinates = [{"x": round(x, 4), "z": round(-y, 4)} for x, y in list(polygon.exterior.coords)[:-1]]
            rooms.append({
                "id": len(rooms) + 1,
                "label": label,
                "area": round(polygon.area, 2),
                "centroid": {"x": round(centroid.x, 4), "z": round(-centroid.y, 4)},
                "polygon": coordinates,
            })
        return rooms

    def _room_boundary_lines(self, walls: list[Wall]) -> list[LineString]:
        """Close short door/corridor gaps only for room polygon detection."""
        horizontal: dict[float, list[tuple[float, float]]] = {}
        vertical: dict[float, list[tuple[float, float]]] = {}
        diagonal: list[LineString] = []
        for wall in walls:
            dx = wall.end.x - wall.start.x
            dy = wall.end.y - wall.start.y
            if abs(dy) <= max(0.03, abs(dx) * 0.02):
                key = round((wall.start.y + wall.end.y) / 2, 1)
                horizontal.setdefault(key, []).append(tuple(sorted((wall.start.x, wall.end.x))))
            elif abs(dx) <= max(0.03, abs(dy) * 0.02):
                key = round((wall.start.x + wall.end.x) / 2, 1)
                vertical.setdefault(key, []).append(tuple(sorted((wall.start.y, wall.end.y))))
            else:
                diagonal.append(LineString(((wall.start.x, wall.start.y), (wall.end.x, wall.end.y))))

        def merge(spans: list[tuple[float, float]], max_gap: float = 3.2) -> list[tuple[float, float]]:
            result: list[list[float]] = []
            for start, end in sorted(spans):
                if result and start - result[-1][1] <= max_gap:
                    result[-1][1] = max(result[-1][1], end)
                else:
                    result.append([start, end])
            return [(start, end) for start, end in result]

        lines = diagonal
        for y, spans in horizontal.items():
            lines.extend(LineString(((start, y), (end, y))) for start, end in merge(spans))
        for x, spans in vertical.items():
            lines.extend(LineString(((x, start), (x, end))) for start, end in merge(spans))
        return lines

    def _bounds(self, walls: list[Wall]) -> dict:
        xs = [value for wall in walls for value in (wall.start.x, wall.end.x)]
        ys = [value for wall in walls for value in (wall.start.y, wall.end.y)]
        return {
            "minX": round(min(xs), 4),
            "maxX": round(max(xs), 4),
            "minZ": round(-max(ys), 4),
            "maxZ": round(-min(ys), 4),
        }


floorviz_converter = FloorVizConverter()
