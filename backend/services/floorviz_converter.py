"""DXF to semantic building geometry (rules-based, FireSafe).

Pipeline (v2):
    DXF entities -> metric linework -> wall centerlines (parallel faces paired)
    -> split at junctions -> corner extension -> door/window openings
    -> Three.js-friendly boxes + floors + room polygons.

Deliberately out of scope: raster/PDF/VR features, fire equipment recognition.
"""

from __future__ import annotations

from collections import Counter
from copy import copy
from dataclasses import dataclass, field, replace
from io import BytesIO, StringIO
import math
import re
import time
from typing import Iterable

import ezdxf
from ezdxf import recover
from ezdxf.entities.boundary_paths import PolylinePath
from ezdxf.math import Vec2, bulge_to_arc
from ezdxf.tools.codepage import toencoding
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from services.wall_graph import build_plan
from services.tianzheng_dxf import TianzhengOpening, TianzhengStair, TianzhengWall, read_objects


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
ELEVATOR_LAYER = re.compile(r"evtr|elev|elevator|lift|电梯", re.IGNORECASE)
STAIR_LAYER = re.compile(r"stair|e_stair|a-stair|楼梯", re.IGNORECASE)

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
    source_handle: str | None = None
    method: str = "wall_layer"
    height_source: str = "configured"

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


def _near_wall_span(point: Point, wall: Wall, tolerance: float) -> bool:
    t, _, _ = _project_to_line(point, wall)
    t = min(1.0, max(0.0, t))
    x = wall.start.x + t * (wall.end.x - wall.start.x)
    y = wall.start.y + t * (wall.end.y - wall.start.y)
    return math.hypot(point.x - x, point.y - y) <= tolerance


def _closest_wall(point: Point, walls: list[Wall], max_distance: float) -> tuple[int, float, float] | None:
    """Nearest wall (index, t, perpendicular distance) within max_distance."""
    best: tuple[int, float, float] | None = None
    for index, wall in enumerate(walls):
        t, distance, _ = _project_to_line(point, wall)
        if distance <= max_distance and (best is None or distance < best[2]):
            best = (index, max(0.0, min(1.0, t)), distance)
    return best


def _decode_dxf_bytes(content: bytes) -> str:
    """Decode DXF bytes respecting $DWGCODEPAGE before falling back to UTF-8/GB18030."""
    header_probe = content[:8192].decode("ascii", errors="ignore")
    match = re.search(r"\$DWGCODEPAGE\s+3\s+([^\r\n]+)", header_probe)
    header_encoding = toencoding(match.group(1).strip()) if match else None
    if header_encoding and header_encoding not in {"cp1252", "ascii", "latin_1", "latin-1"}:
        try:
            return content.decode(header_encoding)
        except (LookupError, UnicodeDecodeError):
            return content.decode(header_encoding, errors="ignore")
    for encoding in ("utf-8", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    if header_encoding:
        return content.decode(header_encoding, errors="ignore")
    return content.decode("utf-8", errors="ignore")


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
        converter = copy(self)
        converter.wall_height, converter.wall_thickness = height, thickness
        return converter._convert(content, file_name, scale, auto_scale, started, wall_height is None)

    def _convert(
        self,
        content: bytes,
        file_name: str,
        scale: float | None,
        auto_scale: bool,
        started: float,
        use_drawing_height: bool,
    ) -> dict:
        text = _decode_dxf_bytes(content)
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

        tch_walls, tch_openings, tch_inserts, tch_stairs, tch_skipped = {}, [], [], [], {}
        wall_axes: list[Segment] = []
        if document is not None:
            raw_segments, labels, raw_arcs = self._extract(document.modelspace(), 1.0)
            tch_walls, tch_openings, tch_inserts, tch_stairs, tch_skipped = read_objects(document)
            if tch_walls and "DOTE" in document.layers:
                layer = document.layers.get("DOTE")
                for line in document.modelspace().query('LINE[layer=="DOTE"]i'):
                    linetype = line.dxf.linetype.upper()
                    if linetype == "BYLAYER":
                        linetype = layer.dxf.linetype.upper()
                    if linetype == "CONTINUOUS":
                        start, end = Vec2(line.dxf.start), Vec2(line.dxf.end)
                        wall_axes.append(Segment(Point(*start), Point(*end), "DOTE", "LINE"))
            reference_segments = [
                Segment(Point(*wall.start), Point(*wall.end), "WALL", "LINE")
                for wall in tch_walls.values() if wall.start.distance(wall.end) > 1e-6
            ]
            scale_value, scale_source = self._resolve_scale(
                document, reference_segments or raw_segments, scale, auto_scale
            )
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
        explicit_walls = [segment for segment in usable if WALL_LAYER.search(segment.layer)]
        native_walls = self._tianzheng_walls(tch_walls, tch_openings, wall_axes, scale_value, use_drawing_height)
        outline_walls = self._wall_outlines(document.modelspace(), scale_value, list(native_walls.values())) if document else []
        if len(usable) < 4 and not tch_walls and not outline_walls:
            if tch_openings or tch_inserts or tch_stairs or tch_skipped:
                raise ValueError("天正图纸缺少可读取的墙体几何，请转成普通 CAD 后重新导出 DXF")
            raise ValueError("DXF 中没有足够的可用建筑线段")
        if outline_walls:
            explicit_walls = [
                segment for segment in explicit_walls
                if not any(
                    _near_wall_span(segment.start, outline, outline.thickness / 2 + 0.015)
                    and _near_wall_span(segment.end, outline, outline.thickness / 2 + 0.015)
                    for outline in outline_walls
                )
            ]
        candidates = explicit_walls or [
            segment
            for segment in usable
            if not ANNOTATION_LAYER.search(segment.layer)
            and not ELEVATOR_LAYER.search(segment.layer)
            and not STAIR_LAYER.search(segment.layer)
            and segment.entity_type not in {"ARC", "CIRCLE"}
            and segment.length >= MIN_WALL_SEGMENT
        ]
        walls = self._detect_walls(
            explicit_walls if native_walls or outline_walls else candidates, bool(explicit_walls)
        ) + list(native_walls.values()) + outline_walls
        recovered_walls = []
        if len(native_walls) < len(tch_walls):
            recovered_walls = self._recover_wall_axis_spans(wall_axes, walls, list(native_walls.values()), scale_value)
            walls.extend(recovered_walls)
        if not walls:
            if tch_walls or tch_openings or tch_inserts or tch_skipped:
                raise ValueError("天正墙体缺少有效端点或可匹配的轴线，请转成普通 CAD 后重新导出 DXF")
            raise ValueError("没有识别到墙体，请检查墙体图层或图纸比例")

        wall_centerlines = len(walls)
        bounds = self._bounds(walls)

        door_segments = [segment for segment in usable if DOOR_LAYER.search(segment.layer)]
        window_segments = [segment for segment in usable if WINDOW_LAYER.search(segment.layer)]
        elevator_segments = [segment for segment in usable if ELEVATOR_LAYER.search(segment.layer)]
        stair_segments = [segment for segment in usable if STAIR_LAYER.search(segment.layer)]
        furniture_segments = [segment for segment in usable if FURNITURE_LAYER.search(segment.layer)]
        fixture_lines, _, _ = self._extract(
            tch_inserts, scale_value, force_layer="FURNITURE", curve_tolerance=0.005
        )
        furniture_segments.extend(fixture_lines)
        span_m = max(bounds["maxX"] - bounds["minX"], bounds["maxZ"] - bounds["minZ"], 1.0)
        furniture_margin = max(4.0, span_m * 0.25)
        furniture_segments = [
            segment for segment in furniture_segments
            if self._within_bounds(segment, bounds, furniture_margin)
        ]
        fixture_lines = [
            segment for segment in fixture_lines
            if self._within_bounds(segment, bounds, furniture_margin)
        ]

        # Room polygons are computed from unmodified centerlines so net area is exact.
        rooms = self._detect_rooms(walls, labels)

        split_walls = self._split_walls_at_junctions(walls)
        junction_splits = len(split_walls) - len(walls)
        extensions = self._compute_wall_extensions(split_walls)
        extended_walls = self._apply_extensions(split_walls, extensions)
        extended_count = sum(1 for start, end in extensions if start > 0 or end > 0)

        openings = self._detect_openings(door_segments, window_segments, arcs, extended_walls)
        native_openings = self._tianzheng_openings(tch_openings, native_walls, scale_value, extended_walls)
        openings = [
            opening for opening in openings
            if not any(opening["kind"] == known["kind"] and self._same_opening(opening, known)
                       for known in native_openings)
        ] + native_openings
        wall_boxes, doors, windows = self._build_boxes(extended_walls, openings)
        elevators = self._detect_elevators(elevator_segments, doors)
        tianzheng_stairs = self._tianzheng_stairs(tch_stairs, scale_value)
        stairs = tianzheng_stairs + self._detect_stairs(stair_segments, tianzheng_stairs)
        furniture = self._build_furniture(furniture_segments)
        floors = self._build_floors(bounds)

        plan = None
        try:
            plan = build_plan(
                {
                    "walls": wall_boxes,
                    "doors": doors,
                    "windows": windows,
                    "elevators": elevators,
                    "stairs": stairs,
                    "rooms": rooms,
                    "bounds": bounds,
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            warnings.append(f"平面图数据生成失败：{exc}")

        if not explicit_walls and not native_walls and not outline_walls:
            warnings.append("未发现明确 WALL 图层，已通过平行线配对推断墙体")
        if not doors:
            warnings.append("未发现明确 DOOR 图层或门弧")
        if not windows:
            warnings.append("未发现明确 WINDOW 图层")
        warnings.append(self._scale_warning(scale_value, scale_source))

        if tch_walls or tch_openings or tch_inserts or tch_stairs or tch_skipped:
            stair_note = f"，{len(tch_stairs)} 部楼梯" if tch_stairs else ""
            warnings.append(
                f"天正对象兼容解析：{len(native_walls)}/{len(tch_walls)} 段可用墙体，"
                f"{len(native_openings)} 个门窗开口{stair_note}，读取 {len(tch_inserts)} 个内嵌块。"
            )
            if len(native_walls) < len(tch_walls):
                warnings.append("部分天正墙体的端点重合，无法逐条恢复原始墙体。")
            if recovered_walls:
                warnings.append(
                    f"根据与天正墙体吻合的 DOTE 实线补建 {len(recovered_walls)} 段墙，"
                    f"补建段使用配置墙厚 {self.wall_thickness:g} 米。"
                )
            restored_door_hosts = sum(wall.method == "tianzheng_door_anchor" for wall in native_walls.values())
            if restored_door_hosts:
                warnings.append(f"依据门洞和原墙端点恢复 {restored_door_hosts} 段宿主墙，补建范围止于门洞边缘。")
            if any(not opening.get("attached") for opening in native_openings):
                warnings.append("部分天正门窗未能匹配宿主墙，仅保留门窗位置。")
            if tch_skipped:
                counts = "、".join(f"{kind} × {count}" for kind, count in sorted(tch_skipped.items()))
                warnings.append(f"未恢复的天正对象：{counts}。需要完整几何时，请在天正中转为普通 CAD 后重新上传。")

        result = {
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
            "elevators": elevators,
            "stairs": stairs,
            "furniture": furniture,
            "rooms": rooms,
            "floors": floors,
            "devices": [],
            "plan": plan,
            "metadata": {
                "sourceSegments": len(usable),
                "wallCenterlines": wall_centerlines,
                "wallBoxes": len(wall_boxes),
                "pairedWalls": sum(1 for wall in walls if wall.paired),
                "doorCount": len(doors),
                "windowCount": len(windows),
                "elevatorCount": len(elevators),
                "stairCount": len(stairs),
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
        if native_walls or native_openings or fixture_lines or tch_stairs or any(wall.method == "closed_hatch" for wall in outline_walls):
            preview = self._compatible_preview(
                document, raw_segments, labels, fixture_lines, wall_boxes, native_openings, stairs, scale_value
            )
            if preview:
                result["previewDxf"] = preview
            else:
                warnings.append("兼容预览超过处理上限，已保留原图预览和结构识别结果。")
        return result

    def _tianzheng_walls(
        self, records: dict[str, TianzhengWall], openings: list[TianzhengOpening],
        wall_axes: list[Segment], scale: float, use_drawing_height: bool,
    ) -> dict[str, Wall]:
        result: dict[str, Wall] = {}

        def make_wall(handle: str, start: Vec2, end: Vec2, confidence: float, method: str) -> Wall:
            record = records[handle]
            drawing_height = (record.height or 0) * scale
            has_height = use_drawing_height and 0.5 <= drawing_height <= 15.0
            return Wall(
                Point(*(start * scale)), Point(*(end * scale)), (record.left + record.right) * scale,
                drawing_height if has_height else self.wall_height, confidence, False,
                source_handle=handle, method=method, height_source="drawing" if has_height else "configured",
            )

        for handle, record in records.items():
            if record.start.distance(record.end) * scale < 0.05:
                continue
            start, end = record.centerline()
            result[handle] = make_wall(handle, start, end, 1.0, "tianzheng")

        # Some custom wall records have collapsed endpoints, but the drawing
        # still contains a separate axis. Use it only when the hosted opening
        # and the stored wall endpoint agree with a unique axis.
        axes = [line for line in wall_axes if line.length * scale >= MIN_WALL_SEGMENT]
        native_anchors = list(result.values())
        hosted_counts = Counter(opening.host for opening in openings)
        for opening in openings:
            record = records.get(opening.host)
            if record is None or opening.host in result:
                continue
            matches = []
            for axis in axes:
                start = Vec2(axis.start.x, axis.start.y)
                end = Vec2(axis.end.x, axis.end.y)
                direction = (end - start).normalize()
                if abs(direction.dot(opening.direction)) < 0.99:
                    continue
                if min(record.start.distance(start), record.start.distance(end)) * scale > 0.15:
                    continue
                relative = opening.center - start
                along = relative.dot(direction)
                reach = opening.width / 2 - 0.05 / scale
                if not reach <= along <= axis.length - reach:
                    continue
                if abs(relative.det(direction)) * scale > max(record.left, record.right) * scale + 0.05:
                    continue
                matches.append((start, end))
            if len(matches) == 1:
                result[opening.host] = make_wall(opening.host, *matches[0], 0.75, "tianzheng_axis")
            elif not matches and opening.kind == "door" and hosted_counts[opening.host] == 1:
                span = self._door_host_stub(record, opening, native_anchors, scale)
                if span:
                    result[opening.host] = make_wall(opening.host, *span, 0.65, "tianzheng_door_anchor")
        return result

    @staticmethod
    def _door_host_stub(
        record: TianzhengWall, opening: TianzhengOpening, anchors: list[Wall], scale: float,
    ) -> tuple[Vec2, Vec2] | None:
        """Use the surviving host endpoint and the opening to bound a missing wall fragment."""
        relative = opening.center - record.start
        along = relative.dot(opening.direction)
        near_jamb = (abs(along) - opening.width / 2) * scale
        if abs(relative.det(opening.direction)) * scale > 0.05 or not 0.04 <= near_jamb <= 0.4:
            return None
        anchor = Point(*(record.start * scale))
        if not any(
            abs(opening.direction.dot(Vec2(wall.direction))) <= 0.25 and _near_wall_span(anchor, wall, 0.10)
            for wall in anchors
        ):
            return None
        # Stop at the far jamb. A longer extent requires independent drawing evidence.
        direction = opening.direction * (1 if along > 0 else -1)
        return record.start, record.start + direction * (abs(along) + opening.width / 2)

    @staticmethod
    def _axis_gaps(axis: Wall, walls: list[Wall]) -> list[tuple[float, float]]:
        """Return uncovered distances along an axis, discounting parallel wall offsets."""
        overlaps = []
        ux, uy = axis.direction
        length = axis.length
        for wall in walls:
            vx, vy = wall.direction
            if abs(ux * vx + uy * vy) < 0.995:
                continue
            start_t, start_distance, _ = _project_to_line(wall.start, axis)
            end_t, end_distance, _ = _project_to_line(wall.end, axis)
            tolerance = min(0.12, wall.thickness / 2 + 0.02)
            if max(start_distance, end_distance) > tolerance:
                continue
            lo, hi = sorted((start_t * length, end_t * length))
            if hi > 0 and lo < length:
                overlaps.append((max(0.0, lo), min(length, hi)))

        gaps = []
        cursor = 0.0
        for lo, hi in sorted(overlaps):
            if lo > cursor:
                gaps.append((cursor, lo))
            cursor = max(cursor, hi)
        if cursor < length:
            gaps.append((cursor, length))
        return gaps

    def _recover_wall_axis_spans(
        self, wall_axes: list[Segment], walls: list[Wall], native_walls: list[Wall], scale: float,
    ) -> list[Wall]:
        """Recover continuous wall axes corroborated by readable Tianzheng wall bodies."""
        anchors = [wall for wall in native_walls if wall.confidence == 1.0]
        if len(anchors) < 3:
            return []
        axes = [
            Wall(Point(line.start.x * scale, line.start.y * scale), Point(line.end.x * scale, line.end.y * scale),
                 self.wall_thickness, self.wall_height, 0.65, False, layer=line.layer, method="dote_axis")
            for line in wall_axes if line.length * scale >= 0.12
        ]
        evidence = []
        for axis in axes:
            covered = axis.length - sum(hi - lo for lo, hi in self._axis_gaps(axis, anchors))
            evidence.append(covered)
        if sum(length >= MIN_WALL_SEGMENT for length in evidence) < 3:
            return []
        if sum(evidence) < 0.4 * sum(axis.length for axis in axes):
            return []

        # Use the longest spans first so that partial duplicates do not fragment a wall.
        recovered: list[Wall] = []
        coverage = list(walls)
        for axis in sorted(axes, key=lambda wall: wall.length, reverse=True):
            ux, uy = axis.direction
            for lo, hi in self._axis_gaps(axis, coverage):
                if hi - lo < 0.12:
                    continue
                start = Point(axis.start.x + ux * lo, axis.start.y + uy * lo)
                end = Point(axis.start.x + ux * hi, axis.start.y + uy * hi)
                if not any(
                    _near_wall_span(point, wall, 0.15) for point in (start, end) for wall in native_walls
                ):
                    continue
                recovered.append(replace(axis, start=start, end=end))
                coverage.append(recovered[-1])
        return recovered

    @staticmethod
    def _tianzheng_openings(
        records: list[TianzhengOpening], walls: dict[str, Wall], scale: float, extended_walls: list[Wall],
    ) -> list[dict]:
        result = []
        for record in records:
            center = record.center * scale
            width = record.width * scale
            direction = record.direction
            wall = walls.get(record.host)
            match = None
            if wall:
                t, distance, point = _project_to_line(Point(*center), wall)
                if (0 <= t <= 1 and distance <= wall.thickness / 2 + 0.1
                        and abs(direction.dot(Vec2(wall.direction))) >= 0.985):
                    center = Vec2(point.x, point.y)
                    direction = Vec2(wall.direction)
                else:
                    wall = None
            if not wall and record.kind == "door":
                candidates = []
                for candidate in extended_walls:
                    t, distance, point = _project_to_line(Point(*center), candidate)
                    reach = t * candidate.length
                    if (width / 2 - 0.02 <= reach <= candidate.length - width / 2 + 0.02
                            and distance <= candidate.thickness / 2 + 0.06
                            and abs(direction.dot(Vec2(candidate.direction))) >= 0.995):
                        candidates.append((distance, candidate, point))
                candidates.sort(key=lambda item: item[0])
                if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 0.06):
                    _, match, projection = candidates[0]
                    center = Vec2(projection.x, projection.y)
                    direction = Vec2(match.direction)
            start, end = center - direction * (width / 2), center + direction * (width / 2)
            result.append({
                "kind": record.kind, "x1": start.x, "y1": start.y, "x2": end.x, "y2": end.y,
                "width": width, "height": record.height * scale, "sill": record.sill * scale,
                "source": "tianzheng", "host": record.host if wall else None,
                "doorMotion": record.door_motion,
                "sourceHandle": record.source_handle,
                "_matched_wall": match,
            })
        return result

    @staticmethod
    def _compatible_preview(document, raw_segments, labels, fixtures, wall_boxes, openings, stairs, scale: float) -> str | None:
        fixtures = [line for line in fixtures if line.length >= 0.005]
        if len(raw_segments) + len(labels) + len(fixtures) + 4 * len(wall_boxes) + len(openings) + 30 * len(stairs) > 20000:
            return None
        preview = ezdxf.new()
        preview.units = int(document.header.get("$INSUNITS", 0) or 0)
        layout = preview.modelspace()

        def add_line(start, end, layer, color=None):
            if layer not in preview.layers:
                original = document.layers.get(layer) if layer in document.layers else None
                preview.layers.new(layer, dxfattribs={"color": color or (original.color if original else 7)})
            layout.add_line(start, end, dxfattribs={"layer": layer})

        for line in raw_segments:
            add_line((line.start.x, line.start.y), (line.end.x, line.end.y), line.layer)
        for line in fixtures:
            add_line((line.start.x / scale, line.start.y / scale), (line.end.x / scale, line.end.y / scale), "FURNITURE")
        for point, value in labels:
            layout.add_text(value, dxfattribs={
                "insert": (point.x / scale, point.y / scale), "height": 0.15 / scale,
            })
        for box in wall_boxes:
            position, dimensions = box["position"], box["dimensions"]
            if abs(position["y"] - dimensions["height"] / 2) > 0.001 or dimensions["height"] < 1.1:
                continue
            angle = -box["rotationY"]
            center = Vec2(position["x"], -position["z"]) / scale
            along = Vec2(math.cos(angle), math.sin(angle)) * (dimensions["width"] / (2 * scale))
            across = Vec2(-math.sin(angle), math.cos(angle)) * (dimensions["depth"] / (2 * scale))
            corners = [center - along - across, center + along - across, center + along + across, center - along + across]
            for start, end in zip(corners, corners[1:] + corners[:1]):
                add_line(start, end, "WALL", 7)
        for opening in openings:
            add_line((opening["x1"] / scale, opening["y1"] / scale),
                     (opening["x2"] / scale, opening["y2"] / scale), opening["kind"].upper(), 4)
        for stair in stairs:
            if stair.get("source") != "tianzheng":
                continue
            pos = stair["position"]
            dim = stair["dimensions"]
            yaw = -stair["rotationY"]
            ux, uy = math.cos(yaw), math.sin(yaw)
            vx, vy = -uy, ux
            cx, cy = pos["x"] / scale, -pos["z"] / scale
            hw, hd = dim["width"] / (2 * scale), dim["depth"] / (2 * scale)
            landing = stair["landingDepth"] / scale
            tread = stair["treadDepth"] / scale
            steps = max(2, int(stair["stepsFirst"]))
            well = stair["wellGap"] / scale
            to_pt = lambda lx, ly: (cx + ux * lx + vx * ly, cy + uy * lx + vy * ly)
            corners = [to_pt(-hw, -hd), to_pt(hw, -hd), to_pt(hw, hd), to_pt(-hw, hd)]
            for s, e in zip(corners, corners[1:] + corners[:1]):
                add_line(s, e, "STAIR", 2)
            # Landing divider line + step tread lines + central stairwell gap
            landing_y = hd - landing
            add_line(to_pt(-hw, landing_y), to_pt(hw, landing_y), "STAIR", 2)
            if stair["flights"] >= 2:
                add_line(to_pt(-well / 2, -hd), to_pt(-well / 2, landing_y), "STAIR", 2)
                add_line(to_pt(well / 2, -hd), to_pt(well / 2, landing_y), "STAIR", 2)
            for idx in range(1, steps - 1):
                y_step = landing_y - idx * tread
                if y_step <= -hd:
                    break
                if stair["flights"] >= 2:
                    add_line(to_pt(-hw, y_step), to_pt(-well / 2, y_step), "STAIR", 2)
                    add_line(to_pt(well / 2, y_step), to_pt(hw, y_step), "STAIR", 2)
                else:
                    add_line(to_pt(-hw, y_step), to_pt(hw, y_step), "STAIR", 2)
        output = StringIO()
        preview.write(output)
        return output.getvalue()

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
        *,
        force_layer: str | None = None,
        curve_tolerance: float | None = None,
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
            layer = force_layer or getattr(entity.dxf, "layer", inherited_layer) or inherited_layer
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
                    tolerance = 0.05 if curve_tolerance is None else curve_tolerance / scale
                    points = [Point(point.x * scale, point.y * scale) for point in entity.flattening(tolerance)]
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

    @staticmethod
    def _simplify_closed_ring(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """Drop consecutive duplicates and collinear mid-points on a closed ring."""
        deduped: list[tuple[float, float]] = []
        for point in points:
            if not deduped or math.hypot(point[0] - deduped[-1][0], point[1] - deduped[-1][1]) > 1e-6:
                deduped.append(point)
        if len(deduped) > 1 and math.hypot(deduped[0][0] - deduped[-1][0], deduped[0][1] - deduped[-1][1]) <= 1e-6:
            deduped.pop()
        if len(deduped) < 4:
            return deduped
        cleaned: list[tuple[float, float]] = []
        count = len(deduped)
        for index in range(count):
            prev_pt = deduped[(index - 1) % count]
            curr_pt = deduped[index]
            next_pt = deduped[(index + 1) % count]
            v1x, v1y = curr_pt[0] - prev_pt[0], curr_pt[1] - prev_pt[1]
            v2x, v2y = next_pt[0] - curr_pt[0], next_pt[1] - curr_pt[1]
            len1, len2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
            if len1 > 1e-6 and len2 > 1e-6:
                cross = abs(v1x * v2y - v1y * v2x) / (len1 * len2)
                if cross < 1e-3 and (v1x * v2x + v1y * v2y) > 0:
                    continue
            cleaned.append(curr_pt)
        return cleaned

    def _wall_outlines(self, layout, scale: float, native_walls: list[Wall]) -> list[Wall]:
        """Use an explicit wall's closed, rectangular section before pairing loose lines."""
        result: list[Wall] = []
        for entity in layout.query("LWPOLYLINE HATCH"):
            layer = entity.dxf.layer
            if not WALL_LAYER.search(layer):
                continue
            if entity.dxftype() == "LWPOLYLINE" and entity.closed:
                coordinates = entity.get_points("xyb")
                elevation = entity.dxf.elevation
            elif (entity.dxftype() == "HATCH" and len(entity.paths) == 1
                  and isinstance(entity.paths[0], PolylinePath) and entity.paths[0].is_closed):
                coordinates = entity.paths[0].vertices
                elevation = entity.dxf.elevation.z
            else:
                continue
            if len(coordinates) > 12 or any(bulge or not (math.isfinite(x) and math.isfinite(y)) for x, y, bulge in coordinates):
                continue
            ocs = entity.ocs()
            points = self._simplify_closed_ring(
                [tuple(Vec2(ocs.to_wcs((x, y, elevation))) * scale) for x, y, _ in coordinates]
            )
            if len(points) != 4:
                continue
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area < 0.02:
                continue
            rectangle = list(polygon.minimum_rotated_rectangle.exterior.coords)[:-1]
            edges = [Segment(Point(*a), Point(*b), layer, entity.dxftype()) for a, b in zip(rectangle, rectangle[1:] + rectangle[:1])]
            index = max(range(4), key=lambda item: edges[item].length)
            length, thickness = edges[index].length, edges[(index + 1) % 4].length
            if not (0.07 <= thickness <= 0.55 and length >= max(0.45, 3 * thickness)):
                continue
            if polygon.area < length * thickness * 0.98:
                continue
            geometry = _pair_geometry(edges[index], edges[(index + 2) % 4])
            if geometry is None:
                continue
            start, end = geometry[:2]
            method = "closed_hatch" if entity.dxftype() == "HATCH" else "closed_outline"
            wall = Wall(start, end, thickness, self.wall_height, 0.95, True, layer, entity.dxf.handle, method)
            gaps = self._axis_gaps(wall, native_walls + result)
            if sum(hi - lo for lo, hi in gaps) >= 0.2 * wall.length:
                result.append(wall)
        return result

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
                    Wall(start, end, distance, self.wall_height, min(0.99, 0.72 + overlap_ratio * 0.27),
                         True, first.layer, method="paired_faces")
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
                    walls.append(Wall(segment.start, segment.end, self.wall_thickness, self.wall_height,
                                      0.45, False, segment.layer, method="line_inference"))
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
                    replace(
                        wall_a,
                        start=Point(wall_a.start.x + start_t * (wall_a.end.x - wall_a.start.x), wall_a.start.y + start_t * (wall_a.end.y - wall_a.start.y)),
                        end=Point(wall_a.start.x + end_t * (wall_a.end.x - wall_a.start.x), wall_a.start.y + end_t * (wall_a.end.y - wall_a.start.y)),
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
                    # Only treat the point as a junction when it is actually near this wall's span,
                    # not when it merely projects onto the infinite line far beyond an end.
                    reach = tolerance / max(length_a, 1e-6)
                    if t_raw < -reach or t_raw > 1 + reach:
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
                replace(
                    wall,
                    start=Point(wall.start.x - ux * ext_start, wall.start.y - uy * ext_start),
                    end=Point(wall.end.x + ux * ext_end, wall.end.y + uy * ext_end),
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
            open_end = end_point
            rotation = 0.0
            if nearest is not None:
                wall = walls[nearest[0]]
                _, distance_start, _ = _project_to_line(start_point, wall)
                _, distance_end, _ = _project_to_line(end_point, wall)
                if distance_start <= distance_end:
                    closed_end, open_end = start_point, end_point
                else:
                    closed_end, open_end = end_point, start_point
                rotation = math.atan2(closed_end.y - center.y, closed_end.x - center.x)
            width = math.hypot(closed_end.x - center.x, closed_end.y - center.y)
            if width < radius * 0.5:
                width = radius
                closed_end = Point(center.x + math.cos(rotation) * radius, center.y + math.sin(rotation) * radius)
            ux, uy = (closed_end.x - center.x) / max(width, 1e-9), (closed_end.y - center.y) / max(width, 1e-9)
            ox, oy = (open_end.x - center.x), (open_end.y - center.y)
            swing_side = "right" if (ux * oy - uy * ox) >= 0 else "left"
            result.append(
                {
                    "kind": "door",
                    "x1": center.x,
                    "y1": center.y,
                    "x2": closed_end.x,
                    "y2": closed_end.y,
                    "width": width,
                    "source": "arc",
                    "doorMotion": "swing",
                    "swingSide": swing_side,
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
        """Cluster parallel glazing/sill lines into single window openings."""
        candidates = [
            segment
            for segment in windows
            if segment.entity_type not in {"ARC", "CIRCLE"}
            and WINDOW_MIN_WIDTH <= segment.length <= WINDOW_MAX_WIDTH
        ]
        ordered = sorted(candidates, key=lambda item: item.length, reverse=True)
        used: set[int] = set()
        result: list[dict] = []

        for index, anchor in enumerate(ordered):
            if index in used:
                continue
            used.add(index)
            ux, uy = anchor.direction
            nx, ny = -uy, ux
            origin = anchor.start

            def axial(pt: Point) -> float:
                return (pt.x - origin.x) * ux + (pt.y - origin.y) * uy

            def normal(pt: Point) -> float:
                return (pt.x - origin.x) * nx + (pt.y - origin.y) * ny

            a0, a1 = sorted((axial(anchor.start), axial(anchor.end)))
            normals = [normal(anchor.start), normal(anchor.end)]
            min_t, max_t = a0, a1

            for other_index in range(index + 1, len(ordered)):
                if other_index in used:
                    continue
                other = ordered[other_index]
                if _angle_difference(anchor, other) > math.radians(5):
                    continue
                n_other = (normal(other.start) + normal(other.end)) / 2
                if abs(n_other) > 0.45:
                    continue
                b0, b1 = sorted((axial(other.start), axial(other.end)))
                overlap = min(max_t, b1) - max(min_t, b0)
                if overlap >= 0.55 * min(max_t - min_t, b1 - b0):
                    used.add(other_index)
                    min_t = min(min_t, b0)
                    max_t = max(max_t, b1)
                    normals.append(n_other)

            width = max_t - min_t
            if not WINDOW_MIN_WIDTH <= width <= WINDOW_MAX_WIDTH:
                continue
            center_offset = (min(normals) + max(normals)) / 2
            start = Point(origin.x + ux * min_t + nx * center_offset, origin.y + uy * min_t + ny * center_offset)
            end = Point(origin.x + ux * max_t + nx * center_offset, origin.y + uy * max_t + ny * center_offset)
            result.append(
                {
                    "kind": "window",
                    "x1": start.x,
                    "y1": start.y,
                    "x2": end.x,
                    "y2": end.y,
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
        match = opening.get("_matched_wall")
        if match is not None:
            if wall is not match:
                return None
        elif "host" in opening and (opening["host"] is None or opening["host"] != wall.source_handle):
            return None
        start = Point(opening["x1"], opening["y1"])
        end = Point(opening["x2"], opening["y2"])
        direction = Vec2(end.x - start.x, end.y - start.y)
        if abs(direction.dot(Vec2(wall.direction))) < 0.985 * direction.magnitude:
            return None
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
                if attached[index] and not opening.get("host"):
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
                opening_height = opening.get("height", WINDOW_HEIGHT if opening["kind"] == "window" else DOOR_HEIGHT)
                sill = opening.get("sill", SILL_HEIGHT) if opening["kind"] == "window" else 0
                if opening["kind"] == "window":
                    if sill > 0:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=sill, center_y=sill / 2))
                    header_height = wall.height - (sill + opening_height)
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=sill + opening_height + header_height / 2))
                    if not attached[index]:
                        windows.append(self._window_object(opening, wall))
                else:
                    header_height = wall.height - opening_height
                    if header_height >= 0.05:
                        wall_boxes.append(self._wall_box(wall, start_t, end_t, height=header_height, center_y=opening_height + header_height / 2))
                    if not attached[index]:
                        doors.append(self._door_object(opening, wall))
                attached[index] = True
                if "host" in opening:
                    opening["attached"] = True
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
            "recognition": {
                "method": wall.method, "layer": wall.layer,
                "sourceHandle": wall.source_handle, "heightSource": wall.height_source,
            },
        }

    def _door_object(self, opening: dict, wall: Wall | None) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        height = opening.get("height", DOOR_HEIGHT)
        thickness = wall.thickness if wall is not None else self.wall_thickness
        rotation = -math.atan2(y2 - y1, x2 - x1) if math.hypot(x2 - x1, y2 - y1) > 1e-9 else 0.0
        return {
            "type": "door",
            "position": {"x": round((x1 + x2) / 2, 4), "y": round(height / 2, 4), "z": round(-(y1 + y2) / 2, 4)},
            "dimensions": {"width": round(width, 4), "height": round(height, 4), "depth": 0.05},
            "rotationY": round(rotation, 6),
            "isExit": False,
            "attached": wall is not None,
            "source": opening.get("source"),
            "sourceHandle": opening.get("sourceHandle"),
            "wallMatch": wall.method if wall is not None else None,
            "wallHandle": wall.source_handle if wall is not None else None,
            "doorMotion": opening.get("doorMotion") or "unknown",
            "swingSide": opening.get("swingSide"),
            "leaf": self._door_leaf(opening, thickness),
        }

    def _door_leaf(self, opening: dict, thickness: float) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        height = opening.get("height", DOOR_HEIGHT)
        ux, uy = (x2 - x1) / width, (y2 - y1) / width
        sign = 1.0 if opening.get("swingSide", "right") == "right" else -1.0
        closed_leaf = opening.get("source") == "tianzheng" or opening.get("doorMotion") == "sliding"
        sweep = 0 if closed_leaf else math.pi * 0.44
        cos_s, sin_s = math.cos(sweep), math.sin(sweep)
        swung_x = ux * cos_s - uy * sin_s * sign
        swung_y = ux * sin_s * sign + uy * cos_s
        leaf_length = min(width, 2.2)
        center_x = x1 + leaf_length / 2 * swung_x
        center_y = y1 + leaf_length / 2 * swung_y
        return {
            "position": {"x": round(center_x, 4), "y": round(height / 2, 4), "z": round(-center_y, 4)},
            "dimensions": {"width": round(leaf_length, 4), "height": round(height, 4), "depth": DOOR_LEAF_THICKNESS},
            "rotationY": round(-math.atan2(swung_y, swung_x), 6),
        }

    def _window_object(self, opening: dict, wall: Wall | None) -> dict:
        x1, y1, x2, y2 = opening["x1"], opening["y1"], opening["x2"], opening["y2"]
        width = opening["width"]
        height = opening.get("height", WINDOW_HEIGHT)
        sill = opening.get("sill", SILL_HEIGHT)
        thickness = wall.thickness if wall is not None else self.wall_thickness
        rotation = -math.atan2(y2 - y1, x2 - x1) if math.hypot(x2 - x1, y2 - y1) > 1e-9 else 0.0
        return {
            "type": "window",
            "position": {"x": round((x1 + x2) / 2, 4), "y": round(sill + height / 2, 4), "z": round(-(y1 + y2) / 2, 4)},
            "dimensions": {"width": round(width, 4), "height": round(height, 4), "depth": round(max(0.03, thickness * 0.2), 4)},
            "rotationY": round(rotation, 6),
            "sillHeight": round(sill, 4),
            "attached": wall is not None,
            "source": opening.get("source"),
            "sourceHandle": opening.get("sourceHandle"),
            "wallMatch": wall.method if wall is not None else None,
            "wallHandle": wall.source_handle if wall is not None else None,
            "pieces": ["sill", "header", "glass", "frame"],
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

    # ----------------------------------------------------------------- stairs

    def _tianzheng_stairs(self, records: list[TianzhengStair], scale: float) -> list[dict]:
        stairs: list[dict] = []
        for record in records:
            width = record.width * scale
            landing = record.landing_depth * scale
            tread = record.tread_depth * scale
            riser = record.riser_height * scale
            flight_width = record.flight_width * scale
            well_gap = record.well_gap * scale
            steps_first = max(2, record.steps_first)
            steps_second = max(2, record.steps_second) if record.flights >= 2 else 0
            run_steps = max(steps_first, steps_second) - 1
            depth = landing + run_steps * tread
            if not (0.8 <= width <= 10.0 and 1.2 <= depth <= 15.0):
                continue
            total_risers = steps_first + steps_second
            height = total_risers * riser if riser > 0 else self.wall_height
            if not 1.8 <= height <= 8.0:
                height = self.wall_height
            local_center = Vec2(width / 2, -depth / 2).rotate(record.rotation)
            world_center = record.origin * scale + local_center
            stairs.append(
                {
                    "type": "stair",
                    "position": {"x": round(world_center.x, 4), "y": round(height / 2, 4), "z": round(-world_center.y, 4)},
                    "dimensions": {"width": round(width, 4), "height": round(height, 4), "depth": round(depth, 4)},
                    "rotationY": round(-record.rotation, 6),
                    "flights": record.flights,
                    "stepsFirst": steps_first,
                    "stepsSecond": steps_second,
                    "landingDepth": round(landing, 4),
                    "treadDepth": round(tread, 4),
                    "riserHeight": round(riser if riser > 0 else height / max(1, total_risers), 4),
                    "flightWidth": round(flight_width, 4),
                    "wellGap": round(well_gap, 4),
                    "directionFlag": record.direction_flag,
                    "usableForFireEscape": True,
                    "source": "tianzheng",
                    "sourceHandle": record.source_handle,
                }
            )
        return stairs

    def _detect_stairs(self, segments: list[Segment], existing: list[dict] | None = None) -> list[dict]:
        """Fallback clustering for regular CAD STAIR layers (parallel tread segments)."""
        usable = [segment for segment in segments if 0.5 <= segment.length <= 4.5 and segment.entity_type not in {"ARC", "CIRCLE"}]
        if len(usable) < 4:
            return []

        def segment_distance(a: Segment, b: Segment) -> float:
            return LineString([(a.start.x, a.start.y), (a.end.x, a.end.y)]).distance(
                LineString([(b.start.x, b.start.y), (b.end.x, b.end.y)])
            )

        clusters: list[list[Segment]] = []
        visited = [False] * len(usable)
        for index in range(len(usable)):
            if visited[index]:
                continue
            visited[index] = True
            queue = [index]
            group: list[Segment] = []
            while queue:
                current = queue.pop()
                group.append(usable[current])
                for other_index in range(len(usable)):
                    if not visited[other_index] and segment_distance(usable[current], usable[other_index]) <= 0.55:
                        visited[other_index] = True
                        queue.append(other_index)
            clusters.append(group)

        stairs: list[dict] = []
        for group in clusters:
            if len(group) < 4:
                continue
            xs = [coord for seg in group for coord in (seg.start.x, seg.end.x)]
            ys = [coord for seg in group for coord in (seg.start.y, seg.end.y)]
            width = max(xs) - min(xs)
            depth = max(ys) - min(ys)
            if not (0.8 <= width <= 8.0 and 1.2 <= depth <= 12.0):
                continue
            cx, cz = (min(xs) + max(xs)) / 2, -(min(ys) + max(ys)) / 2
            if any(
                math.hypot(item["position"]["x"] - cx, item["position"]["z"] - cz) <= max(item["dimensions"]["width"], item["dimensions"]["depth"]) * 0.65
                for item in (existing or [])
            ):
                continue
            flights = 2 if width >= 1.8 else 1
            stairs.append(
                {
                    "type": "stair",
                    "position": {"x": round((min(xs) + max(xs)) / 2, 4), "y": round(self.wall_height / 2, 4), "z": round(-(min(ys) + max(ys)) / 2, 4)},
                    "dimensions": {"width": round(width, 4), "height": round(self.wall_height, 4), "depth": round(depth, 4)},
                    "rotationY": 0.0,
                    "flights": flights,
                    "stepsFirst": 9,
                    "stepsSecond": 9 if flights == 2 else 0,
                    "landingDepth": round(min(1.2, depth * 0.32), 4),
                    "treadDepth": round((depth * 0.68) / 8, 4),
                    "riserHeight": round(self.wall_height / (18 if flights == 2 else 9), 4),
                    "flightWidth": round(width / flights, 4),
                    "wellGap": 0.06 if flights == 2 else 0.0,
                    "directionFlag": 1,
                    "usableForFireEscape": True,
                    "source": "layer",
                    "sourceHandle": None,
                }
            )
        return stairs

    # -------------------------------------------------------------- elevators

    def _detect_elevators(self, segments: list[Segment], doors: list[dict] | None = None) -> list[dict]:
        """Cluster elevator shaft symbols (EVTR/ELEV layers + X-cross cabins) into 3D/2D elevator boxes."""
        usable = [segment for segment in segments if 0.12 <= segment.length <= 6.0]
        if not usable:
            return []

        def segment_distance(a: Segment, b: Segment) -> float:
            return LineString([(a.start.x, a.start.y), (a.end.x, a.end.y)]).distance(
                LineString([(b.start.x, b.start.y), (b.end.x, b.end.y)])
            )

        clusters: list[list[Segment]] = []
        visited = [False] * len(usable)
        for index in range(len(usable)):
            if visited[index]:
                continue
            visited[index] = True
            queue = [index]
            group: list[Segment] = []
            while queue:
                current = queue.pop()
                group.append(usable[current])
                for other_index in range(len(usable)):
                    if not visited[other_index] and segment_distance(usable[current], usable[other_index]) <= 0.45:
                        visited[other_index] = True
                        queue.append(other_index)
            clusters.append(group)

        elevators: list[dict] = []
        for group in clusters:
            if len(group) < 3:
                continue
            cross_segments: list[Segment] = []
            for i, seg_a in enumerate(group):
                line_a = LineString([(seg_a.start.x, seg_a.start.y), (seg_a.end.x, seg_a.end.y)])
                for seg_b in group[i + 1:]:
                    if _angle_difference(seg_a, seg_b) < math.radians(20):
                        continue
                    line_b = LineString([(seg_b.start.x, seg_b.start.y), (seg_b.end.x, seg_b.end.y)])
                    if line_a.crosses(line_b):
                        cross_segments.extend([seg_a, seg_b])
            cabin_segments = cross_segments or group
            xs = [coord for seg in cabin_segments for coord in (seg.start.x, seg.end.x)]
            ys = [coord for seg in cabin_segments for coord in (seg.start.y, seg.end.y)]
            width = max(xs) - min(xs)
            depth = max(ys) - min(ys)
            if not (0.6 <= width <= 5.0 and 0.6 <= depth <= 5.0):
                continue

            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

            # Detect counterweight bar outside the cabin X-box so local -Z faces the elevator door.
            counterweight_segments = [
                seg for seg in group
                if seg not in cross_segments
                and not (
                    min(xs) - 0.05 <= (seg.start.x + seg.end.x) / 2 <= max(xs) + 0.05
                    and min(ys) - 0.05 <= (seg.start.y + seg.end.y) / 2 <= max(ys) + 0.05
                )
            ]
            # Default: door faces north (+Y in DXF == -Z in Three.js), counterweight at south (-Y).
            rotation = 0.0
            has_counterweight = bool(counterweight_segments)
            front_vec: tuple[float, float] | None = None
            if counterweight_segments:
                cw_x = sum((s.start.x + s.end.x) / 2 for s in counterweight_segments) / len(counterweight_segments)
                cw_y = sum((s.start.y + s.end.y) / 2 for s in counterweight_segments) / len(counterweight_segments)
                front_vec = (cx - cw_x, cy - cw_y)
            elif doors:
                nearest_door = min(
                    doors,
                    key=lambda d: math.hypot(d["position"]["x"] - cx, -d["position"]["z"] - cy),
                )
                dx = nearest_door["position"]["x"] - cx
                dy = -nearest_door["position"]["z"] - cy
                if math.hypot(dx, dy) <= max(width, depth) * 1.4:
                    front_vec = (dx, dy)

            if front_vec is not None:
                fx, fy = front_vec
                if abs(fx) > abs(fy):
                    # Door faces +X or -X: swap width/depth so local X remains the door wall.
                    width, depth = depth, width
                    rotation = -math.pi / 2 if fx > 0 else math.pi / 2
                elif fy < 0:
                    # Door faces -Y in DXF (+Z in Three.js).
                    rotation = math.pi

            cabin_height = min(self.wall_height, 2.75)
            elevators.append(
                {
                    "type": "elevator",
                    "position": {
                        "x": round(cx, 4),
                        "y": round(cabin_height / 2, 4),
                        "z": round(-cy, 4),
                    },
                    "dimensions": {
                        "width": round(width, 4),
                        "height": round(cabin_height, 4),
                        "depth": round(depth, 4),
                    },
                    "rotationY": round(rotation, 6),
                    "hasCrossSymbol": bool(cross_segments),
                    "hasCounterweight": has_counterweight,
                    "usableForFireEscape": False,
                    "layer": group[0].layer,
                }
            )
        return elevators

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
    def _within_bounds(segment: Segment, bounds: dict, margin: float) -> bool:
        mx = (segment.start.x + segment.end.x) / 2
        mz = -(segment.start.y + segment.end.y) / 2
        return (
            bounds["minX"] - margin <= mx <= bounds["maxX"] + margin
            and bounds["minZ"] - margin <= mz <= bounds["maxZ"] + margin
        )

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
