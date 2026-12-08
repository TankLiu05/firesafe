"""Recover geometry from the Tianzheng DXF records supported by FireSafe."""

import binascii
from base64 import b64decode
from dataclasses import dataclass
from math import isfinite, radians, tau

from ezdxf.entities import Insert
from ezdxf.lldxf.const import BLK_XREF, BLK_XREF_OVERLAY, DXFValueError
from ezdxf.math import Vec2


@dataclass(frozen=True)
class TianzhengWall:
    start: Vec2
    end: Vec2
    left: float
    right: float
    height: float | None = None

    def centerline(self) -> tuple[Vec2, Vec2]:
        direction = (self.end - self.start).normalize()
        offset = Vec2(-direction.y, direction.x) * ((self.left - self.right) / 2)
        return self.start + offset, self.end + offset


@dataclass(frozen=True)
class TianzhengOpening:
    kind: str
    center: Vec2
    direction: Vec2
    host: str
    width: float
    height: float
    sill: float
    door_motion: str | None = None
    source_handle: str | None = None


@dataclass(frozen=True)
class TianzhengStair:
    origin: Vec2
    width: float
    landing_depth: float
    tread_depth: float
    riser_height: float
    flight_width: float
    well_gap: float
    steps_first: int
    steps_second: int
    flights: int
    rotation: float
    direction_flag: int
    source_handle: str | None = None


def _tags(entity, subclass: str) -> dict:
    return {tag.code: tag.value for tag in entity.xtags.get_subclass(subclass)}


def read_wall(entity) -> TianzhengWall:
    # The observed wall format stores two endpoints, two curvature values and
    # the two side offsets as comma-separated numbers in UTF-16LE Base64.
    tags = _tags(entity, "TDbWall")
    encoded = tags[300]
    if len(encoded) > 1024:
        raise ValueError("Oversized TDbWall geometry")
    x1, x2, y1, y2, curve1, curve2, left, right = map(
        float, b64decode(encoded, validate=True).decode("utf-16le").split(",")
    )
    if not all(isfinite(n) and abs(n) <= 1e12 for n in (x1, x2, y1, y2, left, right)):
        raise ValueError("Invalid TDbWall coordinates")
    if curve1 != 0 or curve2 != 0 or min(left, right) < 0 or left + right <= 0:
        raise ValueError("Unsupported TDbWall shape")
    height = tags.get(39)
    return TianzhengWall(Vec2(x1, y1), Vec2(x2, y2), left, right, height)


def _block_segments(block) -> list[tuple[Vec2, Vec2]]:
    """Collect straight segments from LINE and LWPOLYLINE entities inside a door block."""
    segments: list[tuple[Vec2, Vec2]] = []
    for item in block:
        kind = item.dxftype()
        if kind == "LINE":
            segments.append((Vec2(item.dxf.start), Vec2(item.dxf.end)))
        elif kind == "LWPOLYLINE":
            points = [Vec2(x, y) for x, y in item.get_points("xy")]
            for index in range(1, len(points)):
                segments.append((points[index - 1], points[index]))
            if item.is_closed and len(points) > 2:
                segments.append((points[-1], points[0]))
    return segments


def _door_motion(entity, tags: dict) -> str:
    block_name = str(tags.get(1, ""))
    name = f"{block_name} {tags.get(2, '')}".lower()
    if any(token in name for token in ("推拉门", "滑动门", "slidingdoor", "sliding_door", "sliding door")):
        return "sliding"
    block = entity.doc.blocks.get(block_name) if entity.doc and block_name else None
    if block is None or len(block) > 256:
        return "unknown"
    if any(item.dxftype() == "ARC" for item in block):
        return "swing"

    # The local X axis is along the opening in these Tianzheng blocks.
    # Check both a rail + in-line arrow and staggered multi-panel sliding leaves.
    lines = _block_segments(block)
    horizontal = [(a, b) for a, b in lines if abs(a.y - b.y) < 1e-6 and abs(a.x - b.x) > 1e-6]
    span = max((abs(a.x - b.x) for a, b in horizontal), default=0)
    if span <= 1e-6:
        return "unknown"
    tolerance = span * 0.005
    for tail, tip in horizontal + [(b, a) for a, b in horizontal]:
        if not 0.15 * span <= abs(tail.x - tip.x) <= 0.7 * span:
            continue
        sign = 1 if tail.x > tip.x else -1
        for a, b in lines:
            if a.distance(tip) > tolerance and b.distance(tip) > tolerance:
                continue
            corner = b if a.distance(tip) <= tolerance else a
            back = (corner.x - tip.x) * sign
            rise = abs(corner.y - tip.y)
            if not (0.03 * span <= back <= 0.2 * span and 0.02 * span <= rise <= 0.2 * span):
                continue
            base = Vec2(corner.x, tip.y)
            if any(
                (left.distance(corner) <= tolerance and right.distance(base) <= tolerance)
                or (right.distance(corner) <= tolerance and left.distance(base) <= tolerance)
                for left, right in lines
            ):
                return "sliding"

    # Dual-leaf sliding doors drawn as two staggered horizontal panels alongside a full-span track.
    has_track = any(abs(a.x - b.x) >= 0.85 * span for a, b in horizontal)
    leaves = [
        ((a.x + b.x) / 2, a.y)
        for a, b in horizontal
        if 0.25 * span <= abs(a.x - b.x) <= 0.68 * span
    ]
    if has_track and len(leaves) >= 2:
        has_staggered_leaves = any(
            abs(cx_a - cx_b) >= 0.25 * span and abs(y_a - y_b) >= 0.02 * span
            for index, (cx_a, y_a) in enumerate(leaves)
            for cx_b, y_b in leaves[index + 1:]
        )
        if has_staggered_leaves:
            return "sliding"
    return "unknown"


def read_opening(entity) -> TianzhengOpening:
    tags = _tags(entity, "TDbOpening")
    # Door records in some drawings are also placed on the WINDOW layer.
    symbol = f"{tags.get(1, '')} {tags.get(2, '')}".lower()
    if "dorlib" in symbol or "door" in symbol:
        kind = "door"
    elif "winlib" in symbol or "win3d" in symbol:
        kind = "window"
    else:
        raise ValueError("Unknown Tianzheng opening symbol")
    center = tags[10]
    normal = Vec2(tags[11]) - Vec2(center)
    width, height, sill = float(tags[40]), float(tags[41]), float(center[2])
    if not all(isfinite(n) and abs(n) <= 1e12 for n in (*center, *normal, width, height)):
        raise ValueError("Invalid TDbOpening coordinates")
    if normal.magnitude <= 1e-9 or min(width, height) <= 0 or sill < 0:
        raise ValueError("Invalid TDbOpening dimensions")
    return TianzhengOpening(
        kind, Vec2(center), Vec2(-normal.y, normal.x).normalize(), tags[330],
        width, height, sill if kind == "window" else 0,
        _door_motion(entity, tags) if kind == "door" else None,
        entity.dxf.handle,
    )


def read_insert(entity, document) -> Insert:
    tags = _tags(entity, "AcDbBlockReference")
    name = tags[2]
    if name not in document.blocks:
        raise ValueError("Missing Tianzheng block definition")
    if document.blocks[name].block.dxf.flags & (BLK_XREF | BLK_XREF_OVERLAY):
        raise ValueError("External Tianzheng block definition")
    attributes = {
        "name": name, "insert": tags[10],
        "xscale": tags.get(41, 1), "yscale": tags.get(42, 1), "zscale": tags.get(43, 1),
        "rotation": tags.get(50, 0), "extrusion": tags.get(210, (0, 0, 1)),
        "layer": "FURNITURE",
    }
    return Insert.new(dxfattribs=attributes, doc=document)


def read_rect_stair(entity) -> TianzhengStair:
    tags = _tags(entity, "TDbRectStair")
    origin_raw = tags[10]
    width = float(tags[41])
    landing_depth = float(tags[42])
    tread_depth = float(tags[43])
    riser_height = float(tags.get(40, 0.0) or 0.0)
    flight_width = float(tags.get(44, width / 2) or width / 2)
    well_gap = float(tags.get(46, 0.0) or 0.0)
    steps_first = int(tags.get(71, 0) or 0)
    steps_second = int(tags.get(72, 0) or 0)
    flights = int(tags.get(74, 2) or 2)
    raw_angle = float(tags.get(50, 0.0) or 0.0)
    rotation = radians(raw_angle) if abs(raw_angle) > tau else raw_angle
    direction_flag = int(tags.get(70, 1) or 1)
    if not all(isfinite(n) and abs(n) <= 1e12 for n in (*origin_raw, width, landing_depth, tread_depth, riser_height, flight_width)):
        raise ValueError("Invalid TDbRectStair coordinates")
    if width <= 0 or landing_depth < 0 or tread_depth <= 0 or max(steps_first, steps_second) < 2:
        raise ValueError("Invalid TDbRectStair dimensions")
    return TianzhengStair(
        Vec2(origin_raw), width, landing_depth, tread_depth, riser_height,
        flight_width, max(0.0, well_gap), steps_first, steps_second, max(1, min(flights, 2)),
        rotation, direction_flag, entity.dxf.handle,
    )


def read_objects(document):
    walls, openings, inserts, stairs, skipped = {}, [], [], [], {}
    for entity in document.modelspace():
        kind = entity.dxftype()
        if not kind.startswith("TCH_"):
            continue
        try:
            if kind == "TCH_WALL":
                walls[entity.dxf.handle] = read_wall(entity)
            elif kind == "TCH_OPENING":
                openings.append(read_opening(entity))
            elif kind == "TCH_BLOCK_INSERT":
                inserts.append(read_insert(entity, document))
            elif kind == "TCH_RECTSTAIR":
                stairs.append(read_rect_stair(entity))
            else:
                skipped[kind] = skipped.get(kind, 0) + 1
        except (AttributeError, KeyError, TypeError, ValueError, DXFValueError, binascii.Error):
            skipped[kind] = skipped.get(kind, 0) + 1
    return walls, openings, inserts, stairs, skipped
