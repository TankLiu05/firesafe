"""DXF to semantic building geometry (rules-based, FireSafe).

Pipeline (v2):
    DXF entities -> metric linework -> wall centerlines (parallel faces paired)
    -> split at junctions -> corner extension -> door/window openings
    -> Three.js-friendly boxes + floors + room polygons.

Deliberately out of scope: raster/PDF/VR features, fire equipment recognition.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO, StringIO
import math
import re
import time
from typing import Iterable

import ezdxf
from ezdxf import recover
from ezdxf.math import Vec2, bulge_to_arc
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union


SCHEMA_VERSION = "firesafe-semantic-model@2"
ENGINE_VERSION = "firesafe-rules@2"

ANNOTATION_LAYER = re.compile(
    r"dim|text|border|center|hatch|hidden|phantom|defpoint|axis|title|标注|文字|图框|中心线|轴线",
    re.IGNORECASE,
)
WALL_LAYER = re.compile(r"wall|a-wall|墙", re.IGNORECASE)
DOOR_LAYER = re.compile(r"door|a-door|门", re.IGNORECASE)
WINDOW_LAYER = re.compile(r"window|glaz|a-window|窗", re.IGNORECASE)
FURNITURE_LAYER = re.compile(r"furn|furniture|fixture|家具", re.IGNORECASE)

SILL_HEIGHT = 0.9  # window sill height (m)
WINDOW_HEIGHT = 1.2  # window opening height (m)
DOOR_HEIGHT = 2.1  # door opening height (m)
DOOR_LEAF_THICKNESS = 0.05  # door leaf thickness (m)

MIN_SEGMENT_LENGTH = 0.08
MIN_WALL_SEGMENT = 0.45
JUNCTION_TOLERANCE = 0.02  # t-range near wall ends that is not a junction
JUNCTION_RASTER_DRIFT = 0.15  # metres of endpoint slop for junction detection
CORNER_RASTER_DRIFT = 0.10  # metres of endpoint drift for corner extension
DOOR_MIN_WIDTH = 0.4
DOOR_MAX_WIDTH = 2.6
WINDOW_MIN_WIDTH = 0.3
WINDOW_MAX_WIDTH = 3.6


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
    layer: str = "WALL"

    @property
    def length(self) -> float:
        return math.hypot(self.end.x - self.start.x, self.end.y - self.start.y)

    @property
    def direction(self) -> tuple[float, float]:
        length = self.length
        if length < 1e-9:
            return 1.0, 0.0
        return (self.end.x - self.start.x) / length, (self.end.y - self.start.y) / length

    @property
    def angle_deg(self) -> float:
        return math.degrees(math.atan2(self.end.y - self.start.y, self.end.x - self.start.x))


def _angle_difference(a: Segment, b: Segment) -> float:
    ad = math.atan2(a.end.y - a.start.y, a.end.x - a.start.x)
    bd = math.atan2(b.end.y - b.start.y, b.end.x - b.start.x)
    delta = abs(ad - bd) % math.pi
    return min(delta, math.pi - delta)


def _pair_geometry(a: Segment, b: Segment) -> tuple[Point, Point, float, float, float] | None:
    """Return centerline, face distance, axial overlap ratio and length ratio."""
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


def _project_to_line(point: Point, wall: Wall) -> tuple[float, float, Point]:
    """Project point onto the infinite wall line: (t, perpendicular distance, projection)."""
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        return 0.0, math.hypot(point.x - wall.start.x, point.y - wall.start.y), wall.start
    t = ((point.x - wall.start.x) * dx + (point.y - wall.start.y) * dy) / length_sq
    proj = Point(wall.start.x + t * dx, wall.start.y + t * dy)
    return t, math.hypot(point.x - proj.x, point.y - proj.y), proj


def _closest_wall(point: Point, walls: list[Wall], max_distance: float) -> tuple[int, float, float] | None:
    """Nearest wall (index, t, perpendicular distance) within max_distance."""
    best: tuple[int, float, float] | None = None
    for index, wall in enumerate(walls):
        t, distance, _ = _project_to_line(point, wall)
        if distance <= max_distance and (best is None or distance < best[2]):
            best = (index, max(0.0, min(1.0, t)), distance)
    return best


class FloorVizConverter:
    """Rules-based DXF -> semantic 3D model converter."""

    def __init__(self, wall_height: float = 3.0, wall_thickness: float = 0.2, room_gap: float = 3.2):
        self.wall_height = max(2.0, min(wall_height, 8.0))
        self.wall_thickness = max(0.08, min(wall_thickness, 0.6))
        self.room_gap = max(1.0, min(room_gap, 6.0))

    # ------------------------------------------------------------------ public

    def convert(
        self,
        content: bytes,
        file_name: str,
        *,
        scale: float | None = None,
        auto_scale: bool = True,
        wall_height: float | None = None,
        wall_thickness: float | None = None,
    ) -> dict:
        started = time.perf_counter()
        height = max(2.0, min(wall_height if wall_height is not None else self.wall_height, 8.0))
        thickness = max(0.08, min(wall_thickness if wall_thickness is not None else self.wall_thickness, 0.6))
        previous = (self.wall_height, self.wall_thickness)
        self.wall_height, self.wall_thickness = height, thickness
        try:
            return self._convert(content, file_name, scale, auto_scale, started)
        finally:
            self.wall_height, self.wall_thickness = previous

    def _convert(
        self,
        content: bytes,
        file_name: str,
        scale: float | None,
        auto_scale: bool,
        started: float,
    ) -> dict:
        text = content.decode("utf-8", errors="ignore")
        warnings: list[str] = []
        document = None
        try:
            document = ezdxf.read(StringIO(text))
        except Exception:
            try:
                document, auditor = recover.read(BytesIO(content))
                warnings.extend(str(error) for error in auditor.errors[:8])
            except Exception:
                document = None
                warnings.append("DXF 结构不完整，已使用兼容解析器恢复基础实体")

        if document is not None:
            raw_segments, labels, raw_arcs = self._extract(document.modelspace(), 1.0)
            scale_value, scale_source = self._resolve_scale(document, raw_segments, scale, auto_scale)
        else:
            raw_segments, labels = self._extract_ascii(text)
            raw_arcs = []
            scale_value, scale_source = self._resolve_scale(None, raw_segments, scale, auto_scale)
            warnings.append("兼容解析模式不支持块引用（INSERT），门窗与家具可能缺失")

        segments = [
            Segment(
                Point(item.start.x * scale_value, item.start.y * scale_value),
                Point(item.end.x * scale_value, item.end.y * scale_value),
                item.layer,
                item.entity_type,
            )
            for item in raw_segments
        ]
        labels = [(Point(point.x * scale_value, point.y * scale_value), text) for point, text in labels]
        arcs = [
            {
                "center": Point(arc["center"].x * scale_value, arc["center"].y * scale_value),
                "radius": arc["radius"] * scale_value,
                "startAngle": arc["startAngle"],
                "endAngle": arc["endAngle"],
                "layer": arc["layer"],
            }
            for arc in raw_arcs
        ]

        usable = [segment for segment in segments if segment.length >= MIN_SEGMENT_LENGTH]
        if len(usable) < 4:
            raise ValueError("DXF 中没有足够的可用建筑线段")

        explicit_walls = [segment for segment in usable if WALL_LAYER.search(segment.layer)]
        candidates = explicit_walls or [
            segment
            for segment in usable
            if not ANNOTATION_LAYER.search(segment.layer)
            and segment.entity_type not in {"ARC", "CIRCLE"}
            and segment.length >= MIN_WALL_SEGMENT
        ]
        walls = self._detect_walls(candidates, bool(explicit_walls))
        if not walls:
            raise ValueError("没有识别到墙体，请检查墙体图层或图纸比例")

        wall_centerlines = len(walls)
        bounds = self._bounds(walls)

        door_segments = [segment for segment in usable if DOOR_LAYER.search(segment.layer)]
        window_segments = [segment for segment in usable if WINDOW_LAYER.search(segment.layer)]
        furniture_segments = [segment for segment in usable if FURNITURE_LAYER.search(segment.layer)]

        # Room polygons are computed from unmodified centerlines so net area is exact.
        rooms = self._detect_rooms(walls, labels)

        split_walls = self._split_walls_at_junctions(walls)
        junction_splits = len(split_walls) - len(walls)
        extensions = self._compute_wall_extensions(split_walls)
        extended_walls = self._apply_extensions(split_walls, extensions)
        extended_count = sum(1 for start, end in extensions if start > 0 or end > 0)

        openings = self._detect_openings(door_segments, window_segments, arcs, extended_walls)
        wall_boxes, doors, windows = self._build_boxes(extended_walls, openings)
        furniture = self._build_furniture(furniture_segments)
        floors = self._build_floors(bounds)

        if not explicit_walls:
            warnings.append("未发现明确 WALL 图层，已通过平行线配对推断墙体")
        if not door_segments and not arcs:
            warnings.append("未发现明确 DOOR 图层或门弧")
        if not window_segments:
            warnings.append("未发现明确 WINDOW 图层")
        warnings.append(self._scale_warning(scale_value, scale_source))

        return {
            "schema": SCHEMA_VERSION,
            "engine": ENGINE_VERSION,
            "source": {
                "fileName": file_name,
                "scaleToMeters": round(scale_value, 8),
                "scaleSource": scale_source,
            },
            "bounds": bounds,
            "walls": wall_boxes,
            "doors": doors,
            "windows": windows,
            "furniture": furniture,
            "rooms": rooms,
            "floors": floors,
            "devices": [],
            "metadata": {
                "sourceSegments": len(usable),
                "wallCenterlines": wall_centerlines,
                "wallBoxes": len(wall_boxes),
                "pairedWalls": sum(1 for wall in walls if wall.paired),
                "doorCount": len(doors),
                "windowCount": len(windows),
                "furnitureCount": len(furniture),
                "roomCount": len(rooms),
                "floorCount": len(floors),
                "junctionSplits": junction_splits,
                "extendedWalls": extended_count,
                "wallHeight": round(self.wall_height, 4),
                "wallThickness": round(self.wall_thickness, 4),
            },
            "warnings": warnings,
            "processingTimeMs": round((time.perf_counter() - started) * 1000, 1),
        }

    # ------------------------------------------------------------------ scale

    def _resolve_scale(
        self,
        document,
        raw_segments: list[Segment],
        explicit: float | None,
        auto_scale: bool,
    ) -> tuple[float, str]:
        if explicit is not None and explicit > 0:
            return float(explicit), "manual"
        if document is not None:
            unit_code = int(document.header.get("$INSUNITS", 0) or 0)
            # 1=inch 2=foot 4=mm 5=cm 6=m
            unit_scales = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
            if unit_code in unit_scales:
                return unit_scales[unit_code], "units"
        if not auto_scale:
            return 1.0, "default"
        span = self._raw_span(raw_segments)
        if span <= 0:
            return 1.0, "default"
        if span > 2000:
            return 0.001, "inferred"
        if span > 200:
            return 0.01, "inferred"
        return 1.0, "inferred"

    @staticmethod
    def _raw_span(segments: list[Segment]) -> float:
        if not segments:
            return 0.0
        xs = [value for segment in segments for value in (segment.start.x, segment.end.x)]
        ys = [value for segment in segments for value in (segment.start.y, segment.end.y)]
        return max(max(xs) - min(xs), max(ys) - min(ys))

    @staticmethod
    def _scale_warning(scale_value: float, scale_source: str) -> str:
        if scale_source == "units":
            return f"比例：1 绘图单位 = {scale_value:g} 米（来自 $INSUNITS）"
        if scale_source == "manual":
            return f"比例：1 绘图单位 = {scale_value:g} 米（用户指定）"
        if scale_source == "inferred":
            return f"比例：按图幅跨度推断 1 绘图单位 = {scale_value:g} 米，如尺寸不符请在导入时指定比例"
        return "比例：未定义单位，按 1 绘图单位 = 1 米处理"

    # --------------------------------------------------------------- extraction

    def _extract(
        self,
        entities: Iterable,
        scale: float,
    ) -> tuple[list[Segment], list[tuple[Point, str]], list[dict]]:
        segments: list[Segment] = []
        labels: list[tuple[Point, str]] = []
        arcs: list[dict] = []

        def add_point_chain(points: list[Point], layer: str, entity_type: str, closed: bool = False) -> None:
            for index in range(1, len(points)):
                segments.append(Segment(points[index - 1], points[index], layer, entity_type))
            if closed and len(points) > 2:
                segments.append(Segment(points[-1], points[0], layer, entity_type))

        def add_arc_points(
            center: Vec2,
            radius: float,
            start_angle: float,
            end_angle: float,
            layer: str,
            entity_type: str,
        ) -> None:
            if end_angle <= start_angle:
                end_angle += math.tau
            steps = max(12, math.ceil((end_angle - start_angle) / (math.pi / 18)))
            points = [
                Point(
                    (center.x + math.cos(start_angle + (end_angle - start_angle) * i / steps) * radius) * scale,
                    (center.y + math.sin(start_angle + (end_angle - start_angle) * i / steps) * radius) * scale,
                )
                for i in range(steps + 1)
            ]
            add_point_chain(points, layer, entity_type)

        def add_bulge_chain(raw_points: list[tuple[float, float, float]], layer: str, closed: bool, entity_type: str) -> None:
            points: list[Point] = []
            count = len(raw_points)
            for index, (x, y, bulge) in enumerate(raw_points):
                if index == count - 1 and not closed:
                    points.append(Point(x * scale, y * scale))
                    break
                next_index = (index + 1) % count
                nx, ny, _ = raw_points[next_index]
                start = Vec2(x, y)
                end = Vec2(nx, ny)
                if abs(bulge) < 1e-9:
                    points.append(Point(x * scale, y * scale))
                    continue
                center, start_angle, end_angle, radius = bulge_to_arc(start, end, bulge)
                if bulge < 0:
                    if end_angle >= start_angle:
                        end_angle -= math.tau
                    span = start_angle - end_angle
                else:
                    if end_angle <= start_angle:
                        end_angle += math.tau
                    span = end_angle - start_angle
                steps = max(4, math.ceil(abs(span) / (math.pi / 18)))
                for step in range(steps):
                    angle = start_angle + (span * step / steps)
                    points.append(Point((center.x + math.cos(angle) * radius) * scale, (center.y + math.sin(angle) * radius) * scale))
            add_point_chain(points, layer, entity_type, closed)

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
                elif kind == "LWPOLYLINE":
                    raw = [(float(x), float(y), float(b)) for x, y, b in entity.get_points("xyb")]
                    add_bulge_chain(raw, layer, bool(entity.is_closed), kind)
                elif kind == "POLYLINE":
                    raw = [
                        (
                            float(vertex.dxf.location.x),
                            float(vertex.dxf.location.y),
                            float(getattr(vertex.dxf, "bulge", 0.0) or 0.0),
                        )
                        for vertex in entity.vertices
                    ]
                    add_bulge_chain(raw, layer, bool(entity.is_closed), kind)
                elif kind in {"ARC", "CIRCLE"}:
                    center, radius = entity.dxf.center, float(entity.dxf.radius)
                    start_angle = math.radians(float(getattr(entity.dxf, "start_angle", 0.0)))
                    end_angle = math.radians(float(getattr(entity.dxf, "end_angle", 360.0)))
                    if kind == "ARC" or end_angle <= start_angle:
                        if kind == "ARC":
                            arcs.append(
                                {
                                    "center": Point(center.x, center.y),
                                    "radius": radius,
                                    "startAngle": start_angle,
                                    "endAngle": end_angle,
                                    "layer": layer,
                                }
                            )
                        add_arc_points(center, radius, start_angle, end_angle, layer, kind)
                    else:
                        add_arc_points(center, radius, 0.0, math.tau, layer, kind)
                elif kind in {"SPLINE", "ELLIPSE"}:
                    points = [Point(point.x * scale, point.y * scale) for point in entity.flattening(0.05)]
                    add_point_chain(points, layer, kind, bool(getattr(entity, "closed", False)))
                elif kind in {"TEXT", "MTEXT", "ATTRIB"}:
                    insert = entity.dxf.insert
                    value = entity.plain_mtext() if kind == "MTEXT" else entity.dxf.text
                    if value and value.strip():
                        labels.append((Point(insert.x * scale, insert.y * scale), value.strip()))
            except Exception:
                return

        for item in entities:
            visit(item)
        return segments, labels, arcs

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
                points = [
                    Point(center.x + math.cos(start + (end - start) * i / steps) * radius, center.y + math.sin(start + (end - start) * i / steps) * radius)
                    for i in range(steps + 1)
                ]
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

    # ------------------------------------------------------------------- walls

    def _detect_walls(self, segments: list[Segment], explicit: bool) -> list[Wall]:
        walls: list[Wall] = []
        used: set[int] = set()
        ordered = sorted(range(len(segments)), key=lambda index: segments[index].length, reverse=True)
        for index in ordered:
            if index in used:
                continue
            first = segments[index]
            best: tuple[float, int, Point, Point, float] | None = None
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
                    best = score, other_index, start, end, overlap_ratio
            if best:
                _, other_index, start, end, overlap_ratio = best
                used.update((index, other_index))
                paired_wall = _pair_geometry(first, segments[other_index])
                distance = paired_wall[2] if paired_wall else self.wall_thickness
                walls.append(
                    Wall(start, end, distance, self.wall_height, min(0.99, 0.72 + overlap_ratio * 0.27), True, first.layer)
                )

        if explicit:
            for index in ordered:
                if index not in used and segments[index].length >= 0.35:
                    segment = segments[index]
                    walls.append(Wall(segment.start, segment.end, self.wall_thickness, self.wall_height, 0.78, False, segment.layer))
        elif len(walls) < 4:
            for index in ordered:
                segment = segments[index]
                if index not in used and segment.length >= 2.0:
                    walls.append(Wall(segment.start, segment.end, self.wall_thickness, self.wall_height, 0.45, False, segment.layer))
        return walls

    # ------------------------------------------------------------ wall topology

    @staticmethod
    def _line_intersection_t(wa: Wall, wb: Wall) -> tuple[float, float] | None:
        dx1, dy1 = wa.end.x - wa.start.x, wa.end.y - wa.start.y
        dx2, dy2 = wb.end.x - wb.start.x, wb.end.y - wb.start.y
        denominator = dx1 * dy2 - dy1 * dx2
        if abs(denominator) < 1e-9:
            return None
        dx3, dy3 = wb.start.x - wa.start.x, wb.start.y - wa.start.y
        t_a = (dx3 * dy2 - dy3 * dx2) / denominator
        t_b = (dx3 * dy1 - dy3 * dx1) / denominator
        return t_a, t_b

    def _split_walls_at_junctions(self, walls: list[Wall]) -> list[Wall]:
        """Cut walls where another perpendicular wall physically reaches them."""
        result: list[Wall] = []
        for index, wall_a in enumerate(walls):
            length_a = wall_a.length
            if length_a < 1e-6:
                result.append(wall_a)
                continue
            cut_positions: list[float] = []
            for other_index, wall_b in enumerate(walls):
                if index == other_index or wall_b.length < 1e-6:
                    continue
                angle = abs(wall_a.angle_deg - wall_b.angle_deg) % 180
                if not 70.0 <= angle <= 110.0:
                    continue
                intersection = self._line_intersection_t(wall_a, wall_b)
                if intersection is None:
                    continue
                t_a, t_b = intersection
                if t_a <= JUNCTION_TOLERANCE or t_a >= 1 - JUNCTION_TOLERANCE:
                    continue
                reach = wall_b.thickness / 2.0 + JUNCTION_RASTER_DRIFT
                distance_along_b = t_b * wall_b.length
                if distance_along_b < -reach or distance_along_b > wall_b.length + reach:
                    continue
                cut_positions.append(round(t_a, 6))
            if not cut_positions:
                result.append(wall_a)
                continue
            cut_positions.sort()
            merged: list[float] = []
            for position in cut_positions:
                if not merged or position - merged[-1] > 0.01:
                    merged.append(position)
            boundaries = [0.0, *merged, 1.0]
            for start_t, end_t in zip(boundaries, boundaries[1:]):
                if (end_t - start_t) * length_a < 0.05:
                    continue
                result.append(
                    Wall(
                        Point(wall_a.start.x + start_t * (wall_a.end.x - wall_a.start.x), wall_a.start.y + start_t * (wall_a.end.y - wall_a.start.y)),
                        Point(wall_a.start.x + end_t * (wall_a.end.x - wall_a.start.x), wall_a.start.y + end_t * (wall_a.end.y - wall_a.start.y)),
                        wall_a.thickness,
                        wall_a.height,
                        wall_a.confidence,
                        wall_a.paired,
                        wall_a.layer,
                    )
                )
        return result

    def _compute_wall_extensions(self, walls: list[Wall]) -> list[tuple[float, float]]:
        """Extend wall ends at L/T junctions so wall faces meet without gaps."""
        count = len(walls)
        ext_start = [0.0] * count
        ext_end = [0.0] * count
        for index, wall_a in enumerate(walls):
            length_a = wall_a.length
            if length_a < 1e-6:
                continue
            ux, uy = wall_a.direction
            for other_index, wall_b in enumerate(walls):
                if index == other_index or wall_b.length < 1e-6:
                    continue
                angle = abs(wall_a.angle_deg - wall_b.angle_deg) % 180
                if not 75.0 <= angle <= 105.0:
                    continue
                tolerance = wall_a.thickness / 2.0 + wall_b.thickness / 2.0 + CORNER_RASTER_DRIFT
                for wall_b_end, ext_list in (("start", ext_start), ("end", ext_end)):
                    point = wall_b.start if wall_b_end == "start" else wall_b.end
                    t_raw = ((point.x - wall_a.start.x) * ux + (point.y - wall_a.start.y) * uy) / length_a
                    projection = Point(wall_a.start.x + t_raw * length_a * ux, wall_a.start.y + t_raw * length_a * uy)
                    perpendicular = math.hypot(point.x - projection.x, point.y - projection.y)
                    if perpendicular > tolerance:
                        continue
                    t_clamped = max(0.0, min(1.0, t_raw))
                    if t_clamped < 0.08:
                        ext_list[other_index] = min(0.6, max(ext_list[other_index], wall_a.thickness / 2.0))
                        ext_start[index] = min(0.6, max(ext_start[index], wall_b.thickness / 2.0))
                    elif t_clamped > 0.92:
                        ext_list[other_index] = min(0.6, max(ext_list[other_index], wall_a.thickness / 2.0))
                        ext_end[index] = min(0.6, max(ext_end[index], wall_b.thickness / 2.0))
                    else:
                        # T-junction: only the incoming stub extends.
                        ext_list[other_index] = min(0.6, max(ext_list[other_index], wall_a.thickness / 2.0))
        return list(zip(ext_start, ext_end))

    def _apply_extensions(self, walls: list[Wall], extensions: list[tuple[float, float]]) -> list[Wall]:
        result: list[Wall] = []
        for wall, (ext_start, ext_end) in zip(walls, extensions):
            if ext_start <= 0.0 and ext_end <= 0.0:
                result.append(wall)
                continue
            length = wall.length
            if length <= ext_start + ext_end + 0.05:
                result.append(wall)
                continue
            ux, uy = wall.direction
            result.append(
                Wall(
                    Point(wall.start.x - ux * ext_start, wall.start.y - uy * ext_start),
                    Point(wall.end.x + ux * ext_end, wall.end.y + uy * ext_end),
                    wall.thickness,
                    wall.height,
                    wall.confidence,
                    wall.paired,
                    wall.layer,
                )
            )
        return result

    # ---------------------------------------------------------------- openings

    def _detect_openings(
        self,
        doors: list[Segment],
        windows: list[Segment],
        arcs: list[dict],
        walls: list[Wall],
    ) -> list[dict]:
        openings: list[dict] = []
        arc_doors = self._detect_arc_doors(arcs, walls)
        openings.extend(arc_doors)
        for opening in self._detect_line_doors(doors, walls):
            if not any(self._same_opening(opening, existing) for existing in arc_doors):
                openings.append(opening)
        openings.extend(self._detect_windows(windows))
        return openings

    def _detect_arc_doors(self, arcs: list[dict], walls: list[Wall]) -> list[dict]:
        result: list[dict] = []
        for arc in arcs:
            layer = arc.get("layer") or ""
            if layer and not DOOR_LAYER.search(layer):
                continue
            radius = float(arc["radius"])
            if not DOOR_MIN_WIDTH <= radius <= DOOR_MAX_WIDTH:
                continue
            center: Point = arc["center"]
            start_angle = float(arc["startAngle"])
            end_angle = float(arc["endAngle"])
            start_point = Point(center.x + math.cos(start_angle) * radius, center.y + math.sin(start_angle) * radius)
            end_point = Point(center.x + math.cos(end_angle) * radius, center.y + math.sin(end_angle) * radius)
            nearest = _closest_wall(center, walls, max(radius * 1.5, 2.0))
            closed_end = start_point
            rotation = 0.0
            if nearest is not None:
                wall = walls[nearest[0]]
                _, distance_start, _ = _project_to_line(start_point, wall)
                _, distance_end, _ = _project_to_line(end_point, wall)
                closed_end = start_point if distance_start <= distance_end else end_point
                rotation = math.atan2(closed_end.y - center.y, closed_end.x - center.x)
            width = math.hypot(closed_end.x - center.x, closed_end.y - center.y)
            if width < radius * 0.5:
                width = radius
                closed_end = Point(center.x + math.cos(rotation) * radius, center.y + math.sin(rotation) * radius)
            result.append(
                {
                    "kind": "door",
                    "x1": center.x,
                    "y1": center.y,
                    "x2": closed_end.x,
                    "y2": closed_end.y,
                    "width": width,
                    "source": "arc",
                    "swingSide": "right",
                    "hinge": {"x": center.x, "y": center.y},
                }
            )
        return result

    def _detect_line_doors(self, doors: list[Segment], walls: list[Wall]) -> list[dict]:
        result: list[dict] = []
        for segment in doors:
            if segment.entity_type in {"ARC", "CIRCLE"} or segment.length < DOOR_MIN_WIDTH:
                continue
            hinge, tip = self._door_hinge(segment, walls)
            if hinge is None or tip is None:
                continue
            best = _closest_wall(hinge, walls, 2.0)
            if best is None:
                continue
            wall = walls[best[0]]
            hinge_t, _, hinge_projection = _project_to_line(hinge, wall)
            tip_t, _, _ = _project_to_line(tip, wall)
            width = abs(tip_t - hinge_t) * wall.length
            if width < 0.3:
                width = segment.length
            if not DOOR_MIN_WIDTH <= width <= DOOR_MAX_WIDTH:
                continue
            direction = 1.0 if tip_t >= hinge_t else -1.0
            ux, uy = wall.direction
            start = hinge_projection
            end = Point(start.x + ux * width * direction, start.y + uy * width * direction)
            result.append(
                {
                    "kind": "door",
                    "x1": start.x,
                    "y1": start.y,
                    "x2": end.x,
                    "y2": end.y,
                    "width": width,
                    "source": "segment",
                    "swingSide": "right",
                    "hinge": {"x": start.x, "y": start.y},
                }
            )
        return result

    @staticmethod
    def _door_hinge(segment: Segment, walls: list[Wall]) -> tuple[Point | None, Point | None]:
        candidates = []
        for hinge, tip in ((segment.start, segment.end), (segment.end, segment.start)):
            nearest = _closest_wall(hinge, walls, 2.0)
            if nearest is None:
                continue
            candidates.append((nearest[2], hinge, tip))
        if not candidates:
            return None, None
        candidates.sort(key=lambda item: item[0])
        _, hinge, tip = candidates[0]
        return hinge, tip

    def _detect_windows(self, windows: list[Segment]) -> list[dict]:
        result: list[dict] = []
        for segment in windows:
            if segment.entity_type in {"ARC", "CIRCLE"}:
                continue
            width = segment.length
            if not WINDOW_MIN_WIDTH <= width <= WINDOW_MAX_WIDTH:
                continue
            result.append(
                {
                    "kind": "window",
                    "x1": segment.start.x,
                    "y1": segment.start.y,
                    "x2": segment.end.x,
                    "y2": segment.end.y,
                    "width": width,
                    "source": "segment",
                }
            )
        return result

    @staticmethod
    def _same_opening(a: dict, b: dict) -> bool:
        center_a = ((a["x1"] + a["x2"]) / 2, (a["y1"] + a["y2"]) / 2)
        center_b = ((b["x1"] + b["x2"]) / 2, (b["y1"] + b["y2"]) / 2)
        return math.hypot(center_a[0] - center_b[0], center_a[1] - center_b[1]) < 0.6

    def _attach_interval(self, opening: dict, wall: Wall) -> tuple[float, float] | None:
        """Return the clamped [t0, t1] interval if the opening sits on this wall."""
        start = Point(opening["x1"], opening["y1"])
        end = Point(opening["x2"], opening["y2"])
        t_start, distance_start, _ = _project_to_line(start, wall)
        t_end, distance_end, _ = _project_to_line(end, wall)
        if max(distance_start, distance_end) > wall.thickness / 2.0 + 0.45:
            return None
        t0, t1 = sorted((t_start, t_end))
        clamped_start = max(0.0, min(1.0, t0))
        clamped_end = max(0.0, min(1.0, t1))
        if (clamped_end - clamped_start) * wall.length < 0.12:
            return None
        return clamped_start, clamped_end

    # ------------------------------------------------------------- model output

    def _build_boxes(self, walls: list[Wall], openings: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
        wall_boxes: list[dict] = []
        doors: list[dict] = []
        windows: list[dict] = []
        attached = [False] * len(openings)

        for wall in walls:
            candidates: list[tuple[float, float, int]] = []
            for index, opening in enumerate(openings):
                if attached[index]:
                    continue
                interval = self._attach_interval(opening, wall)
                if interval is None:
                    continue
                candidates.append((interval[0], interval[1], index))
            candidates.sort()
            cursor = 0.0
            for start_t, end_t, index in candidates:
                start_t = max(start_t, cursor)
                if end_t - start_t < 0.01:
                    continue
                if start_t > cursor + 0.01:
                    wall_boxes.append(self._wall_box(wall, cursor, start_t))
                opening = openings[index]
                if opening["kind"] == "window":
                    wall_boxes.append(self._wall_box(wall, start_t, end_t, height=SILL_HEIGHT, center_y=SILL_HEIGHT / 2))
                    header_height = wall.height - (SILL_HEIGHT + WINDOW_HEIGHT)
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=SILL_HEIGHT + WINDOW_HEIGHT + header_height / 2))
                    windows.append(self._window_object(opening, wall))
                else:
                    header_height = wall.height - DOOR_HEIGHT
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=DOOR_HEIGHT + header_height / 2))
                    doors.append(self._door_object(opening, wall))
                attached[index] = True
                cursor = max(cursor, end_t)
            if cursor < 0.99:
                wall_boxes.append(self._wall_box(wall, cursor, 1.0))

        for index, opening in enumerate(openings):
            if attached[index]:
                continue
            if opening["kind"] == "window":
                windows.append(self._window_object(opening, None))
            else:
                doors.append(self._door_object(opening, None))

        return wall_boxes, doors, windows

    def _wall_box(
        self,
        wall: Wall,
        start_t: float,
        end_t: float,
        height: float | None = None,
        center_y: float | None = None,
    ) -> dict:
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

    def _door_object(self, opening: dict, wall: Wall | None) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        thickness = wall.thickness if wall is not None else self.wall_thickness
        rotation = -math.atan2(y2 - y1, x2 - x1) if math.hypot(x2 - x1, y2 - y1) > 1e-9 else 0.0
        return {
            "type": "door",
            "position": {"x": round((x1 + x2) / 2, 4), "y": round(DOOR_HEIGHT / 2, 4), "z": round(-(y1 + y2) / 2, 4)},
            "dimensions": {"width": round(width, 4), "height": DOOR_HEIGHT, "depth": 0.05},
            "rotationY": round(rotation, 6),
            "isExit": False,
            "source": opening.get("source"),
            "swingSide": opening.get("swingSide"),
            "leaf": self._door_leaf(opening, thickness),
        }

    def _door_leaf(self, opening: dict, thickness: float) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        ux, uy = (x2 - x1) / width, (y2 - y1) / width
        sign = 1.0 if opening.get("swingSide", "right") == "right" else -1.0
        sweep = math.pi * 0.44
        cos_s, sin_s = math.cos(sweep), math.sin(sweep)
        swung_x = ux * cos_s - uy * sin_s * sign
        swung_y = ux * sin_s * sign + uy * cos_s
        leaf_length = min(width, 2.2)
        center_x = x1 + leaf_length / 2 * swung_x
        center_y = y1 + leaf_length / 2 * swung_y
        return {
            "position": {"x": round(center_x, 4), "y": round(DOOR_HEIGHT / 2, 4), "z": round(-center_y, 4)},
            "dimensions": {"width": round(leaf_length, 4), "height": DOOR_HEIGHT, "depth": DOOR_LEAF_THICKNESS},
            "rotationY": round(-math.atan2(swung_y, swung_x), 6),
        }

    def _window_object(self, opening: dict, wall: Wall | None) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        thickness = wall.thickness if wall is not None else self.wall_thickness
        rotation = -math.atan2(y2 - y1, x2 - x1) if math.hypot(x2 - x1, y2 - y1) > 1e-9 else 0.0
        return {
            "type": "window",
            "position": {"x": round((x1 + x2) / 2, 4), "y": round(SILL_HEIGHT + WINDOW_HEIGHT / 2, 4), "z": round(-(y1 + y2) / 2, 4)},
            "dimensions": {"width": round(width, 4), "height": WINDOW_HEIGHT, "depth": round(max(0.03, thickness * 0.2), 4)},
            "rotationY": round(rotation, 6),
            "sillHeight": SILL_HEIGHT,
            "source": opening.get("source"),
            "pieces": ["sill", "header", "glass"],
        }

    def _build_floors(self, bounds: dict) -> list[dict]:
        width = max(0.1, bounds["maxX"] - bounds["minX"])
        depth = max(0.1, bounds["maxZ"] - bounds["minZ"])
        return [
            {
                "type": "floor",
                "position": {
                    "x": round((bounds["minX"] + bounds["maxX"]) / 2, 4),
                    "y": 0.0,
                    "z": round((bounds["minZ"] + bounds["maxZ"]) / 2, 4),
                },
                "dimensions": {"width": round(width, 4), "depth": round(depth, 4)},
                "area": round(width * depth, 2),
                "inset": round(self.wall_thickness / 2, 4),
            }
        ]

    # ------------------------------------------------------------------ rooms

    def _detect_rooms(self, walls: list[Wall], labels: list[tuple[Point, str]]) -> list[dict]:
        lines = self._room_boundary_lines(walls)
        polygons = list(polygonize(unary_union(lines)))
        rooms: list[dict] = []
        inset = self.wall_thickness / 2
        for polygon in sorted(polygons, key=lambda item: item.area, reverse=True):
            if polygon.area < 1.0:
                continue
            gross_area = polygon.area
            net_polygon = polygon
            if inset > 0:
                try:
                    buffered = polygon.buffer(-inset)
                except Exception:
                    buffered = polygon
                if not buffered.is_empty and buffered.area >= 1.0:
                    net_polygon = max(buffered.geoms, key=lambda item: item.area) if hasattr(buffered, "geoms") else buffered
            centroid = net_polygon.centroid
            label = "房间"
            if labels:
                nearest = min(labels, key=lambda item: math.hypot(item[0].x - centroid.x, item[0].y - centroid.y))
                if math.hypot(nearest[0].x - centroid.x, nearest[0].y - centroid.y) < max(3.5, math.sqrt(net_polygon.area)):
                    label = nearest[1]
            exterior = list(net_polygon.exterior.coords)[:-1] if net_polygon.geom_type == "Polygon" else []
            rooms.append(
                {
                    "id": len(rooms) + 1,
                    "label": label,
                    "area": round(net_polygon.area, 2),
                    "grossArea": round(gross_area, 2),
                    "centroid": {"x": round(centroid.x, 4), "z": round(-centroid.y, 4)},
                    "polygon": [{"x": round(x, 4), "z": round(-y, 4)} for x, y in exterior],
                }
            )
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

        def merge(spans: list[tuple[float, float]], max_gap: float) -> list[tuple[float, float]]:
            result: list[list[float]] = []
            for start, end in sorted(spans):
                if result and start - result[-1][1] <= max_gap:
                    result[-1][1] = max(result[-1][1], end)
                else:
                    result.append([start, end])
            return [(start, end) for start, end in result]

        lines = diagonal
        for y, spans in horizontal.items():
            lines.extend(LineString(((start, y), (end, y))) for start, end in merge(spans, self.room_gap))
        for x, spans in vertical.items():
            lines.extend(LineString(((x, start), (x, end))) for start, end in merge(spans, self.room_gap))
        return lines

    # -------------------------------------------------------------- furniture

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
            furniture.append(
                {
                    "type": "furniture",
                    "position": {
                        "x": round((segment.start.x + segment.end.x) / 2, 4),
                        "y": round(height / 2, 4),
                        "z": round(-(segment.start.y + segment.end.y) / 2, 4),
                    },
                    "dimensions": {"width": round(segment.length, 4), "height": height, "depth": 0.035},
                    "rotationY": round(-math.atan2(segment.end.y - segment.start.y, segment.end.x - segment.start.x), 6),
                }
            )
        return furniture

    # ----------------------------------------------------------------- bounds

    @staticmethod
    def _bounds(walls: list[Wall]) -> dict:
        xs = [value for wall in walls for value in (wall.start.x, wall.end.x)]
        ys = [value for wall in walls for value in (wall.start.y, wall.end.y)]
        return {
            "minX": round(min(xs), 4),
            "maxX": round(max(xs), 4),
            "minZ": round(-max(ys), 4),
            "maxZ": round(-min(ys), 4),
        }


floorviz_converter = FloorVizConverter()
