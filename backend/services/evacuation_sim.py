from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import heapq
import math
import random
import time
from typing import Any

import numpy as np
import shapely as geo
from shapely.affinity import rotate

from .evacuation_routing import Route, forecast, plan_route, routing_snapshot, shortest_distances

BODY_RADIUS = 0.22
SPACING = 2 * BODY_RADIUS + 0.001  # Leave room for coordinate rounding.
CLEARANCE = BODY_RADIUS + 0.03  # Body radius and margin, in metres.


def _box(x: float, z: float, width: float, depth: float, yaw: float):
    rect = geo.box(x - width / 2, z - depth / 2, x + width / 2, z + depth / 2)
    return rotate(rect, -yaw, origin=(x, z), use_radians=True)



INTENSITY_PRESETS: dict[str, dict[str, float | str]] = {
    "较小": {
        "key": "slow",
        "label": "阴燃慢速成长 (t² 慢速)",
        "alpha": 0.0045,
        "max_hrr_kw": 2600.0,
        "fire_speed": 0.06,
        "smoke_speed": 0.22,
    },
    "中等": {
        "key": "medium",
        "label": "标准住宅火势成长 (t² 中速)",
        "alpha": 0.015,
        "max_hrr_kw": 5200.0,
        "fire_speed": 0.11,
        "smoke_speed": 0.36,
    },
    "猛烈": {
        "key": "fast",
        "label": "快速轰燃扩展 (t² 快速)",
        "alpha": 0.042,
        "max_hrr_kw": 8500.0,
        "fire_speed": 0.18,
        "smoke_speed": 0.56,
    },
}

ROOM_DENSITY_WEIGHTS: list[tuple[tuple[str, ...], float]] = [
    (("客厅", "起居", "餐厅", "大厅", "走廊", "走道", "门厅", "会议", "教室", "办公"), 1.5),
    (("卧室", "主卧", "次卧", "书房", "宿舍", "活动"), 1.0),
    (("厨房",), 0.75),
    (("卫生间", "卫", "厕", "浴", "储藏", "阳台", "衣帽", "楼梯", "电梯"), 0.22),
]

AGENT_STATE_WAIT = 0
AGENT_STATE_MOVING = 1
AGENT_STATE_EXPOSED = 2
AGENT_STATE_EVACUATED = 3
AGENT_STATE_TRAPPED = 4
AGENT_STATE_BREAKING_WINDOW = 5


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _point_in_polygon(x: float, z: float, polygon: list[dict[str, Any]]) -> bool:
    inside = False
    n = len(polygon)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi = _safe_float(polygon[i].get("x"))
        zi = _safe_float(polygon[i].get("z"))
        xj = _safe_float(polygon[j].get("x"))
        zj = _safe_float(polygon[j].get("z"))
        if ((zi > z) != (zj > z)) and (x < (xj - xi) * (z - zi) / ((zj - zi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _room_weight(label: str) -> float:
    for keywords, weight in ROOM_DENSITY_WEIGHTS:
        if any(word in label for word in keywords):
            return weight
    return 1.0


@dataclass
class DoorPortal:
    door_id: str
    role: str
    x: float
    z: float
    width: float
    is_exit: bool
    blocked_by_user: bool
    yaw: float = 0.0
    portal_cells: set[tuple[int, int]] = field(default_factory=set)
    door_material: str = "wood"
    fire_rating_seconds: float = 14.0
    blocked_by_hazard: bool = False
    burning: bool = False
    burned_through: bool = False
    burn_elapsed: float = 0.0
    capacity_per_sec: float = 1.4
    cells: list[tuple[int, int]] = field(default_factory=list)
    passed_count: int = 0
    recent_pass_times: deque[float] = field(default_factory=deque)


@dataclass
class CombustibleZone:
    zone_id: str
    tag: str
    label: str
    x: float
    z: float
    width: float
    depth: float
    is_obstacle: bool
    fire_boost: float
    smoke_boost: float
    cells: list[tuple[int, int]] = field(default_factory=list)
    ignited: bool = False
    ignited_at: float | None = None


@dataclass
class WindowPortal:
    window_id: str
    x: float
    z: float
    width: float
    usable_for_escape: bool
    blocked_by_hazard: bool = False
    broken: bool = False
    cells: list[tuple[int, int]] = field(default_factory=list)
    cell_set: set[tuple[int, int]] = field(default_factory=set)
    passed_count: int = 0


@dataclass
class SimAgent:
    agent_id: str
    x: float
    z: float
    profile: str
    source: str
    speed: float
    reaction_time: float
    room_id: int | None
    state: int = AGENT_STATE_WAIT
    break_progress: float = 0.0
    breaking_id: str | None = None
    exposure: float = 0.0
    fed: float = 0.0
    rerouted: bool = False
    evacuated_at: float | None = None
    exit_id: str | None = None
    last_progress: float = 0
    best_cost: float = math.inf
    vx: float = 0.0
    vz: float = 0.0


class CrowdStep:
    """Index starting positions. Earlier walkers reserve their whole linear movement."""
    # Two maximum steps (0.345 m each) plus the required body separation.
    bucket_size = 1.2

    def __init__(self, agents: list[SimAgent]):
        self.buckets: dict[tuple[int, int], list[tuple[SimAgent, float, float]]] = {}
        for a in agents:
            if a.state != AGENT_STATE_EVACUATED:
                self.buckets.setdefault(self.key(a), []).append((a, a.x, a.z))

    def key(self, a: SimAgent) -> tuple[int, int]:
        return math.floor(a.x / self.bucket_size), math.floor(a.z / self.bucket_size)

    def neighbors(self, a: SimAgent):
        col, row = self.key(a)
        for i in range(col - 1, col + 2):
            for j in range(row - 1, row + 2):
                for other, x, z in self.buckets.get((i, j), ()):
                    if other is not a and math.hypot(a.x - x, a.z - z) <= self.bucket_size:
                        yield a.x - x, a.z - z, other.x - x, other.z - z


def _keeps_distance(neighbors, dx: float, dz: float, spacing: float) -> bool:
    # Minimum separation over the entire interpolated step, including overtaking.
    for x, z, ox, oz in neighbors:
        vx, vz = dx - ox, dz - oz
        approach = x * vx + z * vz
        if approach >= 0:
            continue
        t = min(1.0, -approach / (vx * vx + vz * vz))
        if (x + t * vx) ** 2 + (z + t * vz) ** 2 < spacing ** 2:
            return False
    return True


class PlanSimulationEnvironment:
    """Discretizes a 2D PlanData snapshot into a physics-aware grid for evacuation simulation."""

    def __init__(
        self,
        plan: dict[str, Any],
        *,
        furniture: list[dict[str, Any]] | None = None,
        combustibles: list[dict[str, Any]] | None = None,
        blocked_door_ids: set[str] | None = None,
        escapable_window_ids: set[str] | None = None,
    ) -> None:
        self.plan = plan
        self.furniture = furniture or []
        self.combustibles_input = (
            list(combustibles) if combustibles is not None else list(plan.get("combustibles") or [])
        )
        self.blocked_door_ids = blocked_door_ids or set()
        self.escapable_window_ids = escapable_window_ids

        bounds = plan.get("bounds") or {"minX": 0.0, "maxX": 12.0, "minZ": 0.0, "maxZ": 10.0}
        pad = 1.2
        self.min_x = _safe_float(bounds.get("minX"), 0.0) - pad
        self.max_x = _safe_float(bounds.get("maxX"), 12.0) + pad
        self.min_z = _safe_float(bounds.get("minZ"), 0.0) - pad
        self.max_z = _safe_float(bounds.get("maxZ"), 10.0) + pad

        span_x = max(2.0, self.max_x - self.min_x)
        span_z = max(2.0, self.max_z - self.min_z)
        self.cell_size = max(0.15, max(span_x, span_z) / 320.0)
        self.nx = max(12, int(math.ceil(span_x / self.cell_size)) + 1)
        self.ny = max(12, int(math.ceil(span_z / self.cell_size)) + 1)

        self.wall_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.elevator_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.stair_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.furniture_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.combustible_obstacle_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.fire_boost_grid = np.ones((self.ny, self.nx), dtype=np.float32)
        self.smoke_boost_grid = np.ones((self.ny, self.nx), dtype=np.float32)
        self.room_grid = np.full((self.ny, self.nx), -1, dtype=np.int32)
        self.interior_mask = np.zeros((self.ny, self.nx), dtype=bool)

        self.rooms_by_id: dict[int, dict[str, Any]] = {}
        self.doors: dict[str, DoorPortal] = {}
        self.windows: dict[str, WindowPortal] = {}
        self.combustibles: dict[str, CombustibleZone] = {}

        self._build_grid()

    def world_to_grid(self, x: float, z: float) -> tuple[int, int]:
        gx = int(round((x - self.min_x) / self.cell_size))
        gz = int(round((z - self.min_z) / self.cell_size))
        gx = max(0, min(self.nx - 1, gx))
        gz = max(0, min(self.ny - 1, gz))
        return gx, gz

    def grid_to_world(self, gx: int, gz: int) -> tuple[float, float]:
        return self.min_x + gx * self.cell_size, self.min_z + gz * self.cell_size

    def _rasterize_polygon(self, mask: np.ndarray, polygon: list[dict[str, Any]], value: Any = True) -> None:
        if len(polygon) < 3:
            return
        xs = [_safe_float(p.get("x")) for p in polygon]
        zs = [_safe_float(p.get("z")) for p in polygon]
        gx0 = max(0, int(math.floor((min(xs) - self.min_x) / self.cell_size)))
        gx1 = min(self.nx - 1, int(math.ceil((max(xs) - self.min_x) / self.cell_size)))
        gz0 = max(0, int(math.floor((min(zs) - self.min_z) / self.cell_size)))
        gz1 = min(self.ny - 1, int(math.ceil((max(zs) - self.min_z) / self.cell_size)))
        for gz in range(gz0, gz1 + 1):
            wz = self.min_z + gz * self.cell_size
            for gx in range(gx0, gx1 + 1):
                wx = self.min_x + gx * self.cell_size
                if _point_in_polygon(wx, wz, polygon):
                    mask[gz, gx] = value

    def _rasterize_box(
        self,
        cx: float,
        cz: float,
        width: float,
        depth: float,
        rotation_y: float,
    ) -> list[tuple[int, int]]:
        ux = math.cos(rotation_y)
        uz = -math.sin(rotation_y)
        nx_v = math.sin(rotation_y)
        nz_v = math.cos(rotation_y)
        hw = max(0.15, width / 2.0)
        hd = max(0.15, depth / 2.0)
        reach = math.hypot(hw, hd) + self.cell_size
        gx0 = max(0, int(math.floor((cx - reach - self.min_x) / self.cell_size)))
        gx1 = min(self.nx - 1, int(math.ceil((cx + reach - self.min_x) / self.cell_size)))
        gz0 = max(0, int(math.floor((cz - reach - self.min_z) / self.cell_size)))
        gz1 = min(self.ny - 1, int(math.ceil((cz + reach - self.min_z) / self.cell_size)))

        cells: list[tuple[int, int]] = []
        for gz in range(gz0, gz1 + 1):
            wz = self.min_z + gz * self.cell_size
            dz = wz - cz
            for gx in range(gx0, gx1 + 1):
                wx = self.min_x + gx * self.cell_size
                dx = wx - cx
                local_u = abs(dx * ux + dz * uz)
                local_n = abs(dx * nx_v + dz * nz_v)
                if local_u <= hw and local_n <= hd:
                    cells.append((gx, gz))
        return cells

    def _build_grid(self) -> None:
        # 1. Rooms give interior walkable polygons & semantic labels
        for idx, room in enumerate(self.plan.get("rooms") or [], start=1):
            rid = int(room.get("id") if room.get("id") is not None else idx)
            self.rooms_by_id[rid] = room
            poly = list(room.get("polygon") or [])
            self._rasterize_polygon(self.room_grid, poly, rid)
            self._rasterize_polygon(self.interior_mask, poly, True)

        walls, solids, openings = [], [], []
        self.door_shapes = {}
        self.closed_ids: set[str] = set()
        self.grid_x = self.min_x + np.arange(self.nx)[None, :] * self.cell_size
        self.grid_z = self.min_z + np.arange(self.ny)[:, None] * self.cell_size

        # Reconstruct missing footprints per wall. Edited/disabled walls take
        # precedence over the original graph, which may still contain old edges.
        edges = {edge["id"]: edge for edge in (self.plan.get("graph") or {}).get("edges") or []
                 if edge.get("id")}
        raw_walls = self.plan.get("walls") or []
        disabled = False
        for wall in raw_walls:
            edge = edges.pop(wall.get("edgeId") or wall.get("id"), None)
            if wall.get("disabled") or wall.get("status") == "disabled":
                disabled = True
                continue
            polygon = wall.get("polygon") or []
            if len(polygon) >= 3:
                footprint = geo.Polygon([(pt["x"], pt["z"]) for pt in polygon]).buffer(0)
                if not footprint.is_empty:
                    walls.append(footprint)
                    continue
            axis = wall if wall.get("start") and wall.get("end") else edge
            if axis:
                edges[wall.get("id")] = {**axis, "thickness": wall.get("thickness", axis.get("thickness", 0.24))}

        if not walls and not disabled:
            for poly in self.plan.get("wallPolygons") or []:
                if poly and len(poly) >= 3:
                    walls.append(geo.Polygon([(pt["x"], pt["z"]) for pt in poly]).buffer(0))
        for edge in edges.values():
            if edge.get("disabled") or edge.get("status") == "disabled":
                continue
            start, end = edge.get("start"), edge.get("end")
            if not start or not end:
                continue
            axis = geo.LineString([(start["x"], start["z"]), (end["x"], end["z"])])
            if axis.length > 0.05:
                thickness = max(0.02, _safe_float(edge.get("thickness"), 0.24))
                walls.append(axis.buffer(thickness / 2, cap_style="flat"))

        wall_geometry = geo.union_all(walls)
        self.wall_mask |= self._geometry_mask(wall_geometry.buffer(self.cell_size / 2))

        # 2b. Windows form part of the solid exterior wall envelope during flood-fill
        # so outdoor space cannot leak inside through window openings in the wall graph.
        for win in self.plan.get("windows") or []:
            box_args = (
                _safe_float(win.get("x")),
                _safe_float(win.get("z")),
                max(0.6, _safe_float(win.get("width"), 1.2) + 0.35),
                max(0.45, self.cell_size * 2.0),
                _safe_float(win.get("rotationY"), 0.0),
            )
            solids.append(_box(*box_args))
            cells = self._rasterize_box(*box_args)
            for gx, gz in cells:
                self.wall_mask[gz, gx] = True

        # 3. Elevators (hard forbidden) & Stairs (usable fire escape targets)
        for elev in self.plan.get("elevators") or []:
            box_args = (
                _safe_float(elev.get("x")),
                _safe_float(elev.get("z")),
                _safe_float(elev.get("width"), 1.6),
                _safe_float(elev.get("depth"), 1.6),
                _safe_float(elev.get("rotationY"), 0.0),
            )
            solids.append(_box(*box_args))
            cells = self._rasterize_box(*box_args)
            for gx, gz in cells:
                self.elevator_mask[gz, gx] = True
                self.wall_mask[gz, gx] = True

        for stair in self.plan.get("stairs") or []:
            cells = self._rasterize_box(
                _safe_float(stair.get("x")),
                _safe_float(stair.get("z")),
                _safe_float(stair.get("width"), 2.2),
                _safe_float(stair.get("depth"), 3.6),
                _safe_float(stair.get("rotationY"), 0.0),
            )
            for gx, gz in cells:
                self.stair_mask[gz, gx] = True

        # 4. Furniture avoidance mask (spawn avoidance only, keep passage open)
        for item in self.furniture:
            pos = item.get("position") or {}
            dims = item.get("dimensions") or {}
            cells = self._rasterize_box(
                _safe_float(pos.get("x")),
                _safe_float(pos.get("z")),
                min(3.5, _safe_float(dims.get("width"), 0.6)),
                min(3.5, _safe_float(dims.get("depth"), 0.6)),
                _safe_float(item.get("rotationY"), 0.0),
            )
            for gx, gz in cells:
                self.furniture_mask[gz, gx] = True

        # 5. Doors carve through walls unless elevator_door or user-blocked.
        # Record a door_seal_mask BEFORE carving so exterior flood-fill stops cleanly at exterior doors.
        door_seal_mask = np.zeros((self.ny, self.nx), dtype=bool)
        for idx, door in enumerate(self.plan.get("doors") or [], start=1):
            did = str(door.get("id") or f"D{idx}")
            role = str(door.get("doorRole") or ("building_exit" if door.get("isExit") else "room_door"))
            is_disabled = bool(door.get("disabled", False)) or door.get("status") == "disabled"
            is_exit = False if is_disabled else bool(door.get("isExit", role in ("stair_exit", "building_exit")))
            blocked_by_user = did in self.blocked_door_ids or role == "elevator_door" or is_disabled
            width = max(0.01, _safe_float(door.get("width"), 0.9))
            x, z = _safe_float(door.get("x")), _safe_float(door.get("z"))
            yaw = _safe_float(door.get("rotationY"))
            aperture = _box(x, z, width, 0.6, yaw)
            self.door_shapes[did] = aperture
            if not blocked_by_user:
                openings.append(aperture)
            cells = self._rasterize_box(
                _safe_float(door.get("x")),
                _safe_float(door.get("z")),
                width,
                0.6,
                _safe_float(door.get("rotationY"), 0.0),
            )
            for gx, gz in cells:
                door_seal_mask[gz, gx] = True
            if not blocked_by_user:
                for gx, gz in cells:
                    if not self.elevator_mask[gz, gx]:
                        self.wall_mask[gz, gx] = False

            door_material = str(door.get("doorMaterial") or ("fire_door" if role in ("stair_exit", "building_exit") else "wood"))
            if door_material not in ("wood", "fire_door"):
                door_material = "wood"
            default_rating = 50.0 if door_material == "fire_door" else 14.0
            fire_rating = _safe_float(door.get("fireRatingSeconds"), default_rating)
            if fire_rating < 1.0:
                fire_rating = default_rating

            portal = DoorPortal(
                door_id=did,
                role=role,
                x=_safe_float(door.get("x")),
                z=_safe_float(door.get("z")),
                width=width,
                is_exit=is_exit and role != "elevator_door",
                blocked_by_user=blocked_by_user,
                door_material=door_material,
                fire_rating_seconds=fire_rating,
                capacity_per_sec=max(1.0, width * 1.45),
                cells=cells,
            )
            portal.yaw = yaw
            portal.portal_cells = set(self._rasterize_box(x, z, width, max(0.24, self.cell_size), yaw))
            self.doors[did] = portal

        # Seal existing CAD gaps after all openings, independent of input order.
        for door in self.doors.values():
            if door.blocked_by_user:
                for gx, gz in door.cells:
                    self.wall_mask[gz, gx] = True
        self.allow_stair_fallback = not any(
            d.role in ("building_exit", "stair_exit") or d.is_exit for d in self.doors.values()
        )

        # Flood-fill from outer grid boundary to isolate outdoor space outside the building perimeter
        seal = self.wall_mask | self.elevator_mask | door_seal_mask
        self.exterior_mask = np.zeros((self.ny, self.nx), dtype=bool)
        ext_queue: deque[tuple[int, int]] = deque()
        for gx in range(self.nx):
            for gz in (0, self.ny - 1):
                if not seal[gz, gx] and not self.exterior_mask[gz, gx]:
                    self.exterior_mask[gz, gx] = True
                    ext_queue.append((gx, gz))
        for gz in range(self.ny):
            for gx in (0, self.nx - 1):
                if not seal[gz, gx] and not self.exterior_mask[gz, gx]:
                    self.exterior_mask[gz, gx] = True
                    ext_queue.append((gx, gz))
        while ext_queue:
            cx, cz = ext_queue.popleft()
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx_e, nz_e = cx + dx, cz + dz
                if 0 <= nx_e < self.nx and 0 <= nz_e < self.ny:
                    if not self.exterior_mask[nz_e, nx_e] and not seal[nz_e, nx_e]:
                        self.exterior_mask[nz_e, nx_e] = True
                        ext_queue.append((nx_e, nz_e))

        # Interior stair shafts and recognized room interiors are never marked exterior
        if np.any(self.stair_mask):
            self.exterior_mask[self.stair_mask] = False
        if np.any(self.interior_mask):
            self.exterior_mask[self.interior_mask] = False

        # 5b. User-annotated furniture / combustible zones (boost fuel spread & act as walkable obstacles except near doors)
        door_cell_set = {cell for d in self.doors.values() for cell in d.cells}
        for idx, zitem in enumerate(self.combustibles_input, start=1):
            zid = str(zitem.get("id") or f"C{idx}")
            tag = str(zitem.get("tag") or "sofa_bed")
            label = str(zitem.get("label") or tag)
            zx = _safe_float(zitem.get("x"))
            zz = _safe_float(zitem.get("z"))
            zw = max(0.25, _safe_float(zitem.get("width"), 1.0))
            zd = max(0.25, _safe_float(zitem.get("depth"), 1.0))
            is_obs = bool(zitem.get("isObstacle", tag != "non_combustible"))
            f_boost = max(0.2, min(3.0, _safe_float(zitem.get("fireBoost"), 1.45)))
            s_boost = max(0.2, min(3.0, _safe_float(zitem.get("smokeBoost"), 1.35)))
            cells = self._rasterize_box(zx, zz, zw, zd, 0.0)
            if is_obs:
                solids.append(_box(zx, zz, zw, zd, 0))
            kept_cells: list[tuple[int, int]] = []
            for gx, gz in cells:
                if self.wall_mask[gz, gx] or self.elevator_mask[gz, gx] or self.exterior_mask[gz, gx]:
                    continue
                kept_cells.append((gx, gz))
                self.fire_boost_grid[gz, gx] = f_boost
                self.smoke_boost_grid[gz, gx] = s_boost
                self.furniture_mask[gz, gx] = True
                if is_obs and not self.stair_mask[gz, gx] and (gx, gz) not in door_cell_set:
                    self.combustible_obstacle_mask[gz, gx] = True
            self.combustibles[zid] = CombustibleZone(
                zone_id=zid,
                tag=tag,
                label=label,
                x=zx,
                z=zz,
                width=zw,
                depth=zd,
                is_obstacle=is_obs,
                fire_boost=f_boost,
                smoke_boost=s_boost,
                cells=kept_cells,
            )

        self.fluid_passable_mask = ~self.wall_mask & ~self.elevator_mask & ~self.exterior_mask
        self.passable_mask = self.fluid_passable_mask & ~self.combustible_obstacle_mask

        # Only cut the wall layer, never a window or elevator shaft.
        solids.append(wall_geometry.difference(geo.union_all(openings)))
        self.barrier = geo.union_all(solids).buffer(CLEARANCE)
        self.passable_mask &= ~self._geometry_mask(self.barrier)
        self.sync_closed_doors()

        # 6. Windows stay SOLID in wall_mask (people NEVER step outside the wall);
        # escapable windows bind to nearby INTERIOR passable cells as emergency sinks.
        for idx, win in enumerate(self.plan.get("windows") or [], start=1):
            wid = str(win.get("id") or f"W{idx}")
            if self.escapable_window_ids is not None:
                escapable = wid in self.escapable_window_ids
            else:
                escapable = bool(win.get("usableForEscape", False))
            width = max(0.6, _safe_float(win.get("width"), 1.2))
            wx = _safe_float(win.get("x"))
            wz = _safe_float(win.get("z"))
            wgx, wgz = self.world_to_grid(wx, wz)
            approach_cells: list[tuple[int, int]] = []
            search_r = max(4, int(math.ceil(max(1.0, width * 0.6) / self.cell_size)))
            fallback_cells: list[tuple[float, int, int]] = []
            for dz in range(-search_r, search_r + 1):
                nz_w = wgz + dz
                if not (0 <= nz_w < self.ny):
                    continue
                for dx in range(-search_r, search_r + 1):
                    nx_w = wgx + dx
                    if not (0 <= nx_w < self.nx):
                        continue
                    if self.passable_mask[nz_w, nx_w]:
                        cx_w, cz_w = self.grid_to_world(nx_w, nz_w)
                        dist_w = math.hypot(cx_w - wx, cz_w - wz)
                        fallback_cells.append((dist_w, nx_w, nz_w))
                        if dist_w <= max(0.88, width * 0.55):
                            approach_cells.append((nx_w, nz_w))
            if not approach_cells and fallback_cells:
                fallback_cells.sort(key=lambda item: item[0])
                approach_cells = [(nx_w, nz_w) for _, nx_w, nz_w in fallback_cells[:3]]
            self.windows[wid] = WindowPortal(
                window_id=wid,
                x=wx,
                z=wz,
                width=width,
                usable_for_escape=escapable,
                cells=approach_cells,
                cell_set=set(approach_cells),
            )

    def _geometry_mask(self, shape) -> np.ndarray:
        geo.prepare(shape)
        return geo.intersects_xy(shape, self.grid_x, self.grid_z)

    def sync_closed_doors(self) -> bool:
        """Closures persist for this run. Burn-through only affects smoke and fire."""
        closed = {d.door_id for d in self.doors.values()
                  if d.blocked_by_user or d.blocked_by_hazard or d.burning}
        added = closed - self.closed_ids
        if not added:
            return False
        self.closed_ids = closed
        seal = geo.union_all([self.door_shapes[k] for k in added]).buffer(CLEARANCE)
        self.passable_mask &= ~self._geometry_mask(seal)
        self.barrier = self.barrier.union(seal)
        geo.prepare(self.barrier)
        return True

    def can_move_segment(self, x0: float, z0: float, x1: float, z1: float, *, allowed=None) -> bool:
        """Sweep a disk against CAD polygons and visit all grid cells along the segment."""
        gx, gz = self.world_to_grid(x0, z0)
        ex, ez = self.world_to_grid(x1, z1)
        mask = self.passable_mask if allowed is None else allowed
        if not mask[gz, gx] or not mask[ez, ex]:
            return False
        if geo.intersects(self.barrier, geo.LineString([(x0, z0), (x1, z1)])):
            return False
        dx, dz = x1 - x0, z1 - z0
        sx, sz = (1 if dx > 0 else -1), (1 if dz > 0 else -1)
        cs = self.cell_size
        while (gx, gz) != (ex, ez):
            tx = (self.min_x + (gx + 0.5 * sx) * cs - x0) / dx if gx != ex else math.inf
            tz = (self.min_z + (gz + 0.5 * sz) * cs - z0) / dz if gz != ez else math.inf
            if abs(tx - tz) < 1e-9:
                if not mask[gz, gx + sx] or not mask[gz + sz, gx]:
                    return False
                gx += sx
                gz += sz
            elif tx < tz:
                gx += sx
            else:
                gz += sz
            if not mask[gz, gx]:
                return False
        return True

    def find_room_at(self, x: float, z: float) -> tuple[int | None, str | None]:
        gx, gz = self.world_to_grid(x, z)
        rid = int(self.room_grid[gz, gx])
        if rid >= 0 and rid in self.rooms_by_id:
            return rid, str(self.rooms_by_id[rid].get("label") or f"房间 {rid}")
        return None, None

    def snap_to_passable(self, x: float, z: float, *, max_radius_cells: int = 8) -> tuple[float, float] | None:
        gx, gz = self.world_to_grid(x, z)
        if self.passable_mask[gz, gx]:
            return self.grid_to_world(gx, gz) if geo.intersects_xy(self.barrier, x, z) else (x, z)
        for radius in range(1, max_radius_cells + 1):
            best: tuple[float, float, float] | None = None
            for dz in range(-radius, radius + 1):
                nz = gz + dz
                if not (0 <= nz < self.ny):
                    continue
                for dx in range(-radius, radius + 1):
                    nx = gx + dx
                    if not (0 <= nx < self.nx):
                        continue
                    if self.passable_mask[nz, nx]:
                        wx, wz = self.grid_to_world(nx, nz)
                        d = math.hypot(wx - x, wz - z)
                        if best is None or d < best[2]:
                            best = (wx, wz, d)
            if best is not None:
                return best[0], best[1]
        return None

    def spawn_position(self, x: float, z: float, agents: list[SimAgent]) -> tuple[float, float] | None:
        """Resolve duplicate manual placements locally, without crossing a partition."""
        origin = self.snap_to_passable(x, z)
        if origin is None:
            return None
        gx, gz = self.world_to_grid(*origin)
        radius = math.ceil(2 / self.cell_size)
        nearby = [a for a in agents if math.hypot(a.x - origin[0], a.z - origin[1]) < 2.5]

        def free(px: float, pz: float) -> bool:
            return all(math.hypot(px - a.x, pz - a.z) >= SPACING for a in nearby)

        if free(*origin):
            return origin
        choices = []
        for row in range(max(0, gz - radius), min(self.ny, gz + radius + 1)):
            for col in range(max(0, gx - radius), min(self.nx, gx + radius + 1)):
                if self.passable_mask[row, col]:
                    point = self.grid_to_world(col, row)
                    choices.append((math.dist(origin, point), point))
        for distance, point in sorted(choices):
            if distance <= 2 and free(*point) and self.can_move_segment(*origin, *point):
                return point
        return None

    def snap_to_fluid(self, x: float, z: float, *, max_radius_cells: int = 14) -> tuple[float, float] | None:
        gx, gz = self.world_to_grid(x, z)
        if self.fluid_passable_mask[gz, gx]:
            return x, z
        for radius in range(1, max_radius_cells + 1):
            best: tuple[float, float, float] | None = None
            for dz in range(-radius, radius + 1):
                nz = gz + dz
                if not (0 <= nz < self.ny):
                    continue
                for dx in range(-radius, radius + 1):
                    nx = gx + dx
                    if not (0 <= nx < self.nx):
                        continue
                    if self.fluid_passable_mask[nz, nx]:
                        wx, wz = self.grid_to_world(nx, nz)
                        d = math.hypot(wx - x, wz - z)
                        if best is None or d < best[2]:
                            best = (wx, wz, d)
            if best is not None:
                return best[0], best[1]
        return None


def recommend_people_count(plan: dict[str, Any]) -> int:
    total_area = sum(max(0.0, _safe_float(r.get("area"))) for r in (plan.get("rooms") or []))
    if total_area <= 0:
        return 18
    # Reasonable exercise load (~1 person per 4.5 sqm, clamped for crisp demo clarity)
    return max(10, min(80, int(round(total_area / 4.2))))


def generate_occupants(
    env: PlanSimulationEnvironment,
    *,
    total_people: int = 24,
    seed: int = 42,
    slow_ratio: float = 0.18,
    fire_origin: tuple[float, float] | None = None,
    manual_occupants: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Combines Mode 1 (weighted room-area spawn) with Mode 3 (mouse-clicked manual occupants)."""
    rng = random.Random(seed)
    agents: list[SimAgent] = []
    room_counts: dict[int, int] = {rid: 0 for rid in env.rooms_by_id}

    # Mode 1: weighted allocation across recognized rooms
    # Exclude structural dead voids (pipe shafts / elevator rim) using baseline reachability
    zero_field = np.zeros((env.ny, env.nx), dtype=np.float32)
    baseline_env = (
        env
        if not env.blocked_door_ids
        else PlanSimulationEnvironment(env.plan, furniture=env.furniture)
    )
    never = np.full_like(zero_field, np.inf)
    _, sinks = routing_snapshot(baseline_env, never, never, zero_field, zero_field, 0.)
    baseline_pot = shortest_distances(baseline_env.passable_mask, sinks, baseline_env.cell_size)
    reachable_spawn_mask = np.isfinite(baseline_pot)

    # Dilate elevator_mask by 1 cell so agents never spawn in narrow elevator-shaft gaps
    elev_pad = env.elevator_mask.copy()
    elev_ys, elev_xs = np.where(env.elevator_mask)
    for gx_e, gz_e in zip(elev_xs.tolist(), elev_ys.tolist()):
        for dx_e in (-1, 0, 1):
            for dz_e in (-1, 0, 1):
                nx_e, nz_e = gx_e + dx_e, gz_e + dz_e
                if 0 <= nx_e < env.nx and 0 <= nz_e < env.ny:
                    elev_pad[nz_e, nx_e] = True

    if total_people > 0 and env.rooms_by_id:
        rooms = list(env.rooms_by_id.items())
        weighted_scores: list[tuple[int, float]] = []
        for rid, room in rooms:
            area = max(1.5, _safe_float(room.get("area"), 4.0))
            label = str(room.get("label") or f"房间 {rid}")
            weighted_scores.append((rid, area * _room_weight(label)))

        score_sum = sum(score for _, score in weighted_scores) or 1.0
        raw_quotas = [(rid, total_people * score / score_sum) for rid, score in weighted_scores]
        allocations = {rid: int(math.floor(q)) for rid, q in raw_quotas}
        remainder = total_people - sum(allocations.values())
        for rid, q in sorted(raw_quotas, key=lambda item: item[1] - math.floor(item[1]), reverse=True):
            if remainder <= 0:
                break
            allocations[rid] += 1
            remainder -= 1

        placed_coords: list[tuple[float, float]] = []
        min_sep = SPACING
        fx, fz = fire_origin if fire_origin else (float("inf"), float("inf"))

        for rid, count in allocations.items():
            if count <= 0:
                continue
            ys, xs = np.where(
                (env.room_grid == rid)
                & env.passable_mask
                & reachable_spawn_mask
                & ~env.stair_mask
                & ~elev_pad
            )
            if len(xs) == 0:
                continue

            # Prefer non-furniture interior cells first
            clean_indices = [
                idx for idx in range(len(xs)) if not env.furniture_mask[int(ys[idx]), int(xs[idx])]
            ]
            candidate_indices = clean_indices if len(clean_indices) >= max(count, 4) else list(range(len(xs)))
            rng.shuffle(candidate_indices)

            room_placed = 0
            for idx in candidate_indices:
                if room_placed >= count:
                    break
                gx, gz = int(xs[idx]), int(ys[idx])
                wx = env.min_x + gx * env.cell_size
                wz = env.min_z + gz * env.cell_size
                if fire_origin and math.hypot(wx - fx, wz - fz) < 0.85:
                    continue
                if any(math.hypot(wx - px, wz - pz) < min_sep for px, pz in placed_coords):
                    continue
                placed_coords.append((wx, wz))
                room_placed += 1
                room_counts[rid] = room_counts.get(rid, 0) + 1
                is_slow = rng.random() < slow_ratio
                profile = "slow" if is_slow else "adult"
                speed = rng.uniform(0.84, 0.98) if is_slow else rng.uniform(1.26, 1.48)
                fire_dist = math.hypot(wx - fx, wz - fz) if fire_origin else 8.0
                reaction = max(1.0, min(5.5, 1.1 + fire_dist * 0.24 + rng.uniform(0.0, 1.2)))
                agents.append(
                    SimAgent(
                        agent_id=f"P{len(agents) + 1}",
                        x=round(wx, 3),
                        z=round(wz, 3),
                        profile=profile,
                        source="auto",
                        speed=round(speed, 2),
                        reaction_time=round(reaction, 2),
                        room_id=rid,
                    )
                )
    # Reallocate unfilled quotas without stacking agents in small rooms.
    if len(agents) < total_people:
        ys, xs = np.where(env.passable_mask & reachable_spawn_mask & ~env.stair_mask & ~elev_pad)
        indices = list(range(len(xs)))
        rng.shuffle(indices)
        fx, fz = fire_origin if fire_origin else (float("inf"), float("inf"))
        for idx in indices:
            if len(agents) >= total_people:
                break
            gx, gz = int(xs[idx]), int(ys[idx])
            wx, wz = env.grid_to_world(gx, gz)
            if fire_origin and math.hypot(wx - fx, wz - fz) < 0.85:
                continue
            if any(math.hypot(wx - a.x, wz - a.z) < SPACING for a in agents):
                continue
            rid, _ = env.find_room_at(wx, wz)
            if rid is not None:
                room_counts[rid] = room_counts.get(rid, 0) + 1
            is_slow = rng.random() < slow_ratio
            agents.append(
                SimAgent(
                    agent_id=f"P{len(agents) + 1}",
                    x=round(wx, 3),
                    z=round(wz, 3),
                    profile="slow" if is_slow else "adult",
                    source="auto",
                    speed=round(rng.uniform(0.85, 0.98) if is_slow else rng.uniform(1.28, 1.46), 2),
                    reaction_time=round(rng.uniform(1.2, 4.2), 2),
                    room_id=rid,
                )
            )

    # Mode 3: append manual mouse-placed occupants on top
    for idx, manual in enumerate(manual_occupants or [], start=1):
        raw_x = _safe_float(manual.get("x"))
        raw_z = _safe_float(manual.get("z"))
        snapped = env.spawn_position(raw_x, raw_z, agents)
        if snapped is None:
            continue
        sx, sz = snapped
        profile = str(manual.get("profile") or "adult")
        if profile not in ("adult", "slow"):
            profile = "adult"
        rid, _ = env.find_room_at(sx, sz)
        if rid is not None:
            room_counts[rid] = room_counts.get(rid, 0) + 1
        speed = 0.92 if profile == "slow" else 1.38
        agents.append(
            SimAgent(
                agent_id=str(manual.get("id") or f"M{idx}"),
                x=round(sx, 3),
                z=round(sz, 3),
                profile=profile,
                source="manual",
                speed=speed,
                reaction_time=1.2,
                room_id=rid,
            )
        )

    breakdown = [
        {
            "room_id": rid,
            "label": str(room.get("label") or f"房间 {rid}"),
            "area": round(_safe_float(room.get("area"), 0.0), 2),
            "count": room_counts.get(rid, 0),
        }
        for rid, room in sorted(env.rooms_by_id.items())
    ]

    return {
        "occupants": [
            {
                "id": a.agent_id,
                "x": a.x,
                "z": a.z,
                "profile": a.profile,
                "source": a.source,
                "room_id": a.room_id,
            }
            for a in agents
        ],
        "room_breakdown": breakdown,
        "recommended_total": recommend_people_count(env.plan),
    }


def _compute_hazard_geodesic(
    env: PlanSimulationEnvironment,
    fire_gx: int,
    fire_gz: int,
    *,
    fire_open_mask: np.ndarray | None = None,
    seed_cells: list[tuple[int, int, float]] | None = None,
) -> np.ndarray:
    """Computes strict wall-respecting geodesic distance from fire sources across open corridors & fuel zones."""
    open_mask = env.fluid_passable_mask if fire_open_mask is None else fire_open_mask
    dist = np.full((env.ny, env.nx), np.inf, dtype=np.float64)
    heap: list[tuple[float, int, int]] = []
    if seed_cells:
        for sgx, sgz, base_d in seed_cells:
            if 0 <= sgx < env.nx and 0 <= sgz < env.ny and open_mask[sgz, sgx]:
                if base_d < dist[sgz, sgx]:
                    dist[sgz, sgx] = base_d
                    heapq.heappush(heap, (base_d, sgx, sgz))
    else:
        dist[fire_gz, fire_gx] = 0.0
        heap.append((0.0, fire_gx, fire_gz))

    neighbors = (
        (1, 0, 1.0),
        (-1, 0, 1.0),
        (0, 1, 1.0),
        (0, -1, 1.0),
        (1, 1, 1.414),
        (1, -1, 1.414),
        (-1, 1, 1.414),
        (-1, -1, 1.414),
    )
    cs = env.cell_size
    while heap:
        cur_d, gx, gz = heapq.heappop(heap)
        if cur_d > dist[gz, gx]:
            continue
        for dx, dz, step_scale in neighbors:
            nx, nz = gx + dx, gz + dz
            if not (0 <= nx < env.nx and 0 <= nz < env.ny):
                continue
            if not open_mask[nz, nx]:
                continue
            # Prevent smoke/flame bleeding diagonally through solid wall corners
            if dx != 0 and dz != 0:
                if not (open_mask[gz, nx] and open_mask[nz, gx]):
                    continue
            local_boost = max(0.35, float(env.fire_boost_grid[nz, nx]))
            step_cost = (cs * step_scale) / local_boost
            nd = cur_d + step_cost
            if nd < dist[nz, nx]:
                dist[nz, nx] = nd
                heapq.heappush(heap, (nd, nx, nz))
    return dist


def run_evacuation_simulation(
    plan: dict[str, Any],
    *,
    fire_x: float,
    fire_z: float,
    intensity: str = "中等",
    total_people: int = 24,
    seed: int = 42,
    slow_ratio: float = 0.18,
    furniture: list[dict[str, Any]] | None = None,
    combustibles: list[dict[str, Any]] | None = None,
    occupants_override: list[dict[str, Any]] | None = None,
    manual_occupants: list[dict[str, Any]] | None = None,
    blocked_door_ids: list[str] | None = None,
    escapable_window_ids: list[str] | None = None,
    max_seconds: float = 150.0,
) -> dict[str, Any]:
    """Runs a full 2D wall-blocking fire-growth + door-burnthrough + combustible + multi-exit evacuation simulation."""
    started = time.perf_counter()
    preset = INTENSITY_PRESETS.get(intensity, INTENSITY_PRESETS["中等"])

    blocked_set = set(blocked_door_ids or [])
    escapable_set = set(escapable_window_ids) if escapable_window_ids is not None else None

    env = PlanSimulationEnvironment(
        plan,
        furniture=furniture,
        combustibles=combustibles,
        blocked_door_ids=blocked_set,
        escapable_window_ids=escapable_set,
    )

    snapped_fire = env.snap_to_fluid(fire_x, fire_z, max_radius_cells=14)
    if snapped_fire is None:
        fx, fz = fire_x, fire_z
    else:
        fx, fz = snapped_fire
    fire_gx, fire_gz = env.world_to_grid(fx, fz)
    fire_room_id, fire_room_label = env.find_room_at(fx, fz)

    if occupants_override:
        agents: list[SimAgent] = []
        for idx, item in enumerate(occupants_override, start=1):
            snapped = env.spawn_position(_safe_float(item.get("x")), _safe_float(item.get("z")), agents)
            if snapped is None:
                continue
            sx, sz = snapped
            profile = str(item.get("profile") or "adult")
            if profile not in ("adult", "slow"):
                profile = "adult"
            rid, _ = env.find_room_at(sx, sz)
            fire_dist = math.hypot(sx - fx, sz - fz)
            agents.append(
                SimAgent(
                    agent_id=str(item.get("id") or f"P{idx}"),
                    x=round(sx, 3),
                    z=round(sz, 3),
                    profile=profile,
                    source=str(item.get("source") or "auto"),
                    speed=0.92 if profile == "slow" else 1.38,
                    reaction_time=max(1.0, min(5.2, 1.0 + fire_dist * 0.22)),
                    room_id=rid,
                )
            )
    else:
        spawned = generate_occupants(
            env,
            total_people=total_people,
            seed=seed,
            slow_ratio=slow_ratio,
            fire_origin=(fx, fz),
            manual_occupants=manual_occupants,
        )
        agents = []
        for item in spawned["occupants"]:
            profile = item["profile"]
            fire_dist = math.hypot(item["x"] - fx, item["z"] - fz)
            agents.append(
                SimAgent(
                    agent_id=item["id"],
                    x=item["x"],
                    z=item["z"],
                    profile=profile,
                    source=item["source"],
                    speed=0.92 if profile == "slow" else 1.38,
                    reaction_time=max(1.0, min(5.2, 1.0 + fire_dist * 0.22)),
                    room_id=item["room_id"],
                )
            )

    fire_open_mask = env.fluid_passable_mask.copy()
    hazard_dist = _compute_hazard_geodesic(env, fire_gx, fire_gz, fire_open_mask=fire_open_mask)
    dt = 0.25
    max_steps = int(math.ceil(max_seconds / dt))

    alpha = float(preset["alpha"])
    max_hrr = float(preset["max_hrr_kw"])
    fire_speed = float(preset["fire_speed"])
    smoke_speed = float(preset["smoke_speed"])

    fire_field = np.zeros((env.ny, env.nx), dtype=np.float32)
    smoke_field = np.zeros((env.ny, env.nx), dtype=np.float32)
    density_acc = np.zeros((env.ny, env.nx), dtype=np.float32)

    events: list[dict[str, Any]] = [
        {
            "t": 0.0,
            "kind": "alarm",
            "title": "起火点触发火警",
            "detail": f"{fire_room_label or '建筑内部'} ({fx:.1f}m, {fz:.1f}m) 监测到异常热源，启动 {intensity} 成长模型",
        }
    ]
    logged_doors: set[str] = set()
    logged_burning_doors: set[str] = set()
    logged_burned_through: set[str] = set()
    logged_reroute_count = 0
    logged_window_escape = False
    logged_flashover = False

    predicted, door_times = forecast(hazard_dist, preset, max_seconds)
    deadlines, goals = routing_snapshot(env, predicted, door_times, fire_field, smoke_field, 0.)
    clean_potential = shortest_distances(env.passable_mask, goals, env.cell_size)
    potential = clean_potential
    routes = {}
    frames: list[dict[str, Any]] = []

    neighbors_8 = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
    last_replan_t = -99.0
    topology_changed_since_frame = True

    def sample_flow_vectors(pot: np.ndarray, stride_m: float = 1.4) -> list[list[float]]:
        vecs: list[list[float]] = []
        stride_v = max(4, int(round(stride_m / env.cell_size)))
        for gz_v in range(2, env.ny - 2, stride_v):
            for gx_v in range(2, env.nx - 2, stride_v):
                if not env.passable_mask[gz_v, gx_v]:
                    continue
                val_v = float(pot[gz_v, gx_v])
                if not math.isfinite(val_v):
                    continue
                vx_v, vz_v = 0.0, 0.0
                best_drop_v = 0.0
                for dx_c, dz_c in neighbors_8:
                    if dx_c and dz_c and not (env.passable_mask[gz_v, gx_v + dx_c]
                                              and env.passable_mask[gz_v + dz_c, gx_v]):
                        continue
                    nval_v = float(pot[gz_v + dz_c, gx_v + dx_c])
                    if not math.isfinite(nval_v):
                        continue
                    step_d = math.hypot(dx_c, dz_c)
                    drop_v = (val_v - nval_v) / step_d
                    if drop_v > best_drop_v:
                        best_drop_v = drop_v
                        vx_v, vz_v = dx_c / step_d, dz_c / step_d
                if abs(vx_v) + abs(vz_v) > 0.1:
                    wx_v, wz_v = env.grid_to_world(gx_v, gz_v)
                    vecs.append([round(wx_v, 2), round(wz_v, 2), round(vx_v, 2), round(vz_v, 2)])
        return vecs

    def record_frame(cur_t: float, hrr_kw: float, fire_r: float, smoke_r: float, include_flow: bool = False) -> None:
        f_ys, f_xs = np.where(fire_field >= 0.12)
        s_ys, s_xs = np.where((smoke_field >= 0.12) & (fire_field < 0.2))
        stride_f = max(1, math.ceil(len(f_xs) / 350))
        stride_s = max(1, math.ceil(len(s_xs) / 450))

        fire_cells = [
            [
                round(env.min_x + int(gx) * env.cell_size, 2),
                round(env.min_z + int(gz) * env.cell_size, 2),
                round(float(fire_field[gz, gx]), 2),
            ]
            for gx, gz in zip(f_xs[::stride_f].tolist(), f_ys[::stride_f].tolist())
        ]
        smoke_cells = [
            [
                round(env.min_x + int(gx) * env.cell_size, 2),
                round(env.min_z + int(gz) * env.cell_size, 2),
                round(float(smoke_field[gz, gx]), 2),
            ]
            for gx, gz in zip(s_xs[::stride_s].tolist(), s_ys[::stride_s].tolist())
        ]

        evac_n = sum(1 for a in agents if a.state == AGENT_STATE_EVACUATED)
        exposed_n = sum(1 for a in agents if a.state in (AGENT_STATE_EXPOSED, AGENT_STATE_BREAKING_WINDOW))
        trapped_n = sum(1 for a in agents if a.state == AGENT_STATE_TRAPPED)
        fire_area = round(float(np.sum(fire_field >= 0.35)) * (env.cell_size ** 2), 1)
        smoke_area = round(float(np.sum(smoke_field >= 0.25)) * (env.cell_size ** 2), 1)

        frame_dict: dict[str, Any] = {
            "t": round(cur_t, 2),
            "hrrKw": round(hrr_kw, 1),
            "fireRadiusM": round(fire_r, 2),
            "smokeRadiusM": round(smoke_r, 2),
            "fireAreaM2": fire_area,
            "smokeAreaM2": smoke_area,
            "evacuatedCount": evac_n,
            "exposedCount": exposed_n,
            "trappedCount": trapped_n,
            "blockedDoors": sorted(env.closed_ids),
            "burningDoors": [
                {
                    "id": d.door_id,
                    "material": d.door_material,
                    "progress": round(min(1.0, d.burn_elapsed / max(1.0, d.fire_rating_seconds)), 2),
                    "burnedThrough": d.burned_through,
                }
                for d in env.doors.values()
                if d.burning or d.burned_through
            ],
            "ignitedZones": [z.zone_id for z in env.combustibles.values() if z.ignited],
            "fireCells": fire_cells,
            "smokeCells": smoke_cells,
            "agents": [
                [
                    a.agent_id,
                    round(a.x, 4),
                    round(a.z, 4),
                    a.state,
                    min(100, int(round(a.fed * 100))),
                    min(100, int(round((a.break_progress / 2.5) * 100))),
                ]
                for a in agents
            ],
        }
        if include_flow:
            frame_dict["flowVectors"] = sample_flow_vectors(potential)
        frames.append(frame_dict)

    flow_vectors = sample_flow_vectors(clean_potential, stride_m=1.2)
    for step in range(max_steps + 1):
        t = step * dt
        # 1. t-squared Fire Growth + Strict Wall-Respecting Geodesic Expansion + Combustible Ignition Boost
        hrr_kw = min(max_hrr, alpha * (t + 1.5) ** 2)
        fire_r = 0.45 + fire_speed * t + 0.014 * math.sqrt(hrr_kw)
        smoke_r = 0.85 + smoke_speed * t + 0.032 * math.sqrt(hrr_kw)

        fire_field = np.clip((fire_r - hazard_dist) / max(0.75, fire_r * 0.45), 0.0, 1.0)
        smoke_field = np.clip((smoke_r - hazard_dist) / max(1.6, smoke_r * 0.55), 0.0, 1.0)

        # Combustible furniture zone ignition & local flame/smoke amplification
        for zone in env.combustibles.values():
            if not zone.cells or zone.tag == "non_combustible":
                continue
            if not zone.ignited:
                max_z_fire = max(float(fire_field[gz, gx]) for gx, gz in zone.cells)
                if max_z_fire >= 0.22:
                    zone.ignited = True
                    zone.ignited_at = t
                    events.append(
                        {
                            "t": round(t, 1),
                            "kind": "combustible",
                            "title": f"{zone.label} 引燃",
                            "detail": f"可燃区 {zone.zone_id} 受热着火，局部火势与浓烟强度放大 ({zone.fire_boost:.1f}x)",
                        }
                    )
            if zone.ignited:
                for gx, gz in zone.cells:
                    fire_field[gz, gx] = min(1.0, fire_field[gz, gx] * max(1.18, zone.fire_boost * 0.82) + 0.14)
                    smoke_field[gz, gx] = min(1.0, smoke_field[gz, gx] * max(1.15, zone.smoke_boost * 0.8) + 0.14)

        # Breakable window smoke venting once broken
        for win in env.windows.values():
            if not win.broken:
                continue
            r_cells = int(math.ceil(2.4 / env.cell_size))
            wgx, wgz = env.world_to_grid(win.x, win.z)
            gx0 = max(0, wgx - r_cells)
            gx1 = min(env.nx - 1, wgx + r_cells)
            gz0 = max(0, wgz - r_cells)
            gz1 = min(env.ny - 1, wgz + r_cells)
            smoke_field[gz0 : gz1 + 1, gx0 : gx1 + 1] *= 0.78

        fire_field[~fire_open_mask] = 0.0
        smoke_field[~fire_open_mask] = 0.0

        if not logged_flashover and hrr_kw >= 2000.0:
            logged_flashover = True
            events.append(
                {
                    "t": round(t, 1),
                    "kind": "fire",
                    "title": "火势进入充分发展期",
                    "detail": f"热释放速率突破 {int(hrr_kw)} kW，高温核心区持续扩大并向门洞压迫",
                }
            )

        # 2. Door ignition, burn-through & hazard blockage
        replan_needed = (t - last_replan_t >= 1.5)
        burn_through_seeds: list[tuple[int, int, float]] = []
        for door in env.doors.values():
            if not door.cells or door.role == "elevator_door":
                continue

            # Measure fire directly on door cells (if open) OR immediate adjacent fluid cells (if closed)
            max_fire = 0.0
            max_smoke = 0.0
            for gx, gz in door.cells:
                if fire_open_mask[gz, gx]:
                    max_fire = max(max_fire, float(fire_field[gz, gx]))
                    max_smoke = max(max_smoke, float(smoke_field[gz, gx]))
                else:
                    for adx, adz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx_d, nz_d = gx + adx, gz + adz
                        if 0 <= nx_d < env.nx and 0 <= nz_d < env.ny and fire_open_mask[nz_d, nx_d]:
                            max_fire = max(max_fire, float(fire_field[nz_d, nx_d]))
                            max_smoke = max(max_smoke, float(smoke_field[nz_d, nx_d]))

            if not door.burning and max_fire >= 0.25:
                door.burning = True
                if door.door_id not in logged_burning_doors:
                    logged_burning_doors.add(door.door_id)
                    mat_label = "防火门" if door.door_material == "fire_door" else "普通木门"
                    events.append(
                        {
                            "t": round(t, 1),
                            "kind": "door_burn",
                            "title": f"{door.door_id}（{mat_label}）起火受热",
                            "detail": f"耐火极限约 {int(door.fire_rating_seconds)} 秒，燃烧期间阻断常规疏散",
                        }
                    )

            if door.burning and not door.burned_through:
                door.burn_elapsed += dt
                # Burning door radiates extra smoke/heat ONLY on the fire-exposed side until burn-through
                for gx, gz in door.cells:
                    if fire_open_mask[gz, gx] and fire_field[gz, gx] >= 0.12:
                        fire_field[gz, gx] = min(1.0, max(fire_field[gz, gx], 0.52))
                        smoke_field[gz, gx] = min(1.0, max(smoke_field[gz, gx], 0.72))
                if door.burn_elapsed >= door.fire_rating_seconds:
                    door.burned_through = True
                    door.blocked_by_hazard = True
                    topology_changed_since_frame = True
                    replan_needed = True
                    for gx, gz in door.cells:
                        if not env.elevator_mask[gz, gx] and not env.exterior_mask[gz, gx]:
                            fire_open_mask[gz, gx] = True
                            burn_through_seeds.append((gx, gz, fire_r))
                    if door.door_id not in logged_burned_through:
                        logged_burned_through.add(door.door_id)
                        events.append(
                            {
                                "t": round(t, 1),
                                "kind": "burn_through",
                                "title": f"{door.door_id} 被烧穿",
                                "detail": "门体耐火极限耗尽被火焰击穿，烟火开始向门后空间蔓延",
                            }
                        )

            if not door.blocked_by_user and not door.blocked_by_hazard and (max_fire >= 0.45 or max_smoke >= 0.90):
                door.blocked_by_hazard = True
                replan_needed = True
                topology_changed_since_frame = True
                if door.door_id not in logged_doors:
                    logged_doors.add(door.door_id)
                    events.append(
                        {
                            "t": round(t, 1),
                            "kind": "block",
                            "title": f"{door.door_id} 被烟火封堵",
                            "detail": "高温/浓烟阻断通行，附近人员感知后将触发折返重规划",
                        }
                    )

            while door.recent_pass_times and t - door.recent_pass_times[0] > 1.5:
                door.recent_pass_times.popleft()

        if burn_through_seeds:
            new_dist = _compute_hazard_geodesic(
                env,
                fire_gx,
                fire_gz,
                fire_open_mask=fire_open_mask,
                seed_cells=burn_through_seeds,
            )
            hazard_dist = np.minimum(hazard_dist, new_dist)

            predicted, door_times = forecast(hazard_dist, preset, max_seconds)

        for win in env.windows.values():
            if not win.usable_for_escape or not win.cells:
                continue
            max_fire = max(float(fire_field[gz, gx]) for gx, gz in win.cells)
            if not win.blocked_by_hazard and max_fire >= 0.55:
                win.blocked_by_hazard = True
                replan_needed = True
                topology_changed_since_frame = True

        if env.sync_closed_doors():
            replan_needed = True
            topology_changed_since_frame = True
        if replan_needed:
            deadlines, goals = routing_snapshot(env, predicted, door_times, fire_field, smoke_field, t)
            potential = shortest_distances(deadlines > t, goals, env.cell_size)
            travel = {v: 1. / (v * np.maximum(.45, 1. - .52 * smoke_field))
                      for v in {a.speed for a in agents}}
            routes.clear()
            last_replan_t = t

        # Keep every movement vertex so replay cannot cut across a wall at turns.
        record_frame(t, hrr_kw, fire_r, smoke_r, include_flow=(step == 0 or topology_changed_since_frame))
        topology_changed_since_frame = False
        active_agents = [a for a in agents if a.state not in (AGENT_STATE_EVACUATED, AGENT_STATE_TRAPPED)]
        if (not active_agents and step >= 2) or step == max_steps:
            break

        # 3. Follow a time-feasible path, retaining local collision and queue handling.
        safe_step = env.passable_mask & (deadlines > t + dt) & (fire_field < .45) & (smoke_field < .90)
        crowd = CrowdStep(agents)
        # Let the front of a queue vacate space first.
        active_agents.sort(key=lambda a: potential[env.world_to_grid(a.x, a.z)[::-1]])
        for agent in active_agents:
            gx, gz = env.world_to_grid(agent.x, agent.z)
            density_acc[gz, gx] += 1.0

            cur_fire = float(fire_field[gz, gx])
            cur_smoke = float(smoke_field[gz, gx])
            if cur_fire >= 0.72:
                agent.exposure += dt * 1.4
            elif cur_smoke >= 0.45:
                agent.exposure += dt * 0.25

            agent.fed += dt * (cur_fire * 0.22 + max(0.0, cur_smoke - 0.12) * 0.032)

            if agent.exposure >= 3.2 or agent.fed >= 1.0:
                agent.state = AGENT_STATE_TRAPPED
                continue

            if t < agent.reaction_time:
                agent.state = AGENT_STATE_WAIT
                continue

            if not safe_step[gz, gx]:
                agent.state = AGENT_STATE_EXPOSED
                agent.vx = agent.vz = 0.
                continue
            if not env.passable_mask[gz, gx]:
                agent.state = AGENT_STATE_WAIT
                agent.vx = agent.vz = 0.0
                continue
            if env.allow_stair_fallback and env.stair_mask[gz, gx]:
                agent.exit_id = "ST1"
                agent.state = AGENT_STATE_EVACUATED
                agent.evacuated_at = t
                continue

            # Check arrival at active exit door
            at_exit = False
            for door in env.doors.values():
                if not door.is_exit or door.blocked_by_user or door.blocked_by_hazard or door.burning:
                    continue
                # The leading edge reaches the opening before the centre does.
                # Validate against the jambs and line of sight, also for two opposing queues.
                dx, dz = agent.x - door.x, agent.z - door.z
                if abs(dx) + abs(dz) > door.width + 0.6:
                    continue
                u = abs(dx * math.cos(door.yaw) - dz * math.sin(door.yaw))
                v = abs(dx * math.sin(door.yaw) + dz * math.cos(door.yaw))
                if (u <= door.width / 2 - BODY_RADIUS and v <= BODY_RADIUS + 0.12
                        and not geo.intersects(env.barrier,
                                               geo.LineString([(agent.x, agent.z), (door.x, door.z)]))):
                    if len(door.recent_pass_times) < max(2, int(round(door.capacity_per_sec * 1.5))):
                        door.recent_pass_times.append(t)
                        door.passed_count += 1
                        agent.state = AGENT_STATE_EVACUATED
                        agent.evacuated_at = t
                        agent.exit_id = door.door_id
                        at_exit = True
                    else:
                        agent.vx = agent.vz = 0.0
                        agent.state = AGENT_STATE_WAIT
                        at_exit = True  # Queue until capacity is available.
                    break
            if at_exit:
                continue

            # Reuse the path while on it. Replan after deviations, closures or delays.
            key = id(agent)
            if agent.breaking_id is not None:
                window = env.windows[agent.breaking_id]
                if (not window.blocked_by_hazard and (gx, gz) in window.cell_set
                        and t + 2.5 - agent.break_progress < deadlines[gz, gx]):
                    if key not in routes:
                        routes[key] = Route(((gx, gz),), window.window_id, t + 2.5 - agent.break_progress)
                else:
                    agent.break_progress = 0.
                    agent.breaking_id = None
                    routes.pop(key, None)
            if key not in routes or (routes[key] and (gx, gz) not in routes[key].cells):
                routes[key] = plan_route((gx, gz), goals, potential, deadlines,
                                         travel[agent.speed], env.cell_size, agent.speed,
                                         t, agent.reaction_time)
            route = routes[key]
            if route is None:
                agent.state = AGENT_STATE_EXPOSED if cur_smoke >= .35 else AGENT_STATE_WAIT
                agent.vx = agent.vz = 0.
                continue

            index = route.cells.index((gx, gz))
            cur_val = (len(route.cells) - index - 1) * env.cell_size
            if not agent.rerouted and cur_val > clean_potential[gz, gx] + 1.:
                agent.rerouted = True
                if logged_reroute_count < 3:
                    logged_reroute_count += 1
                    events.append({"t": round(t, 1), "kind": "reroute",
                                   "title": f"{agent.agent_id} 调整疏散路线",
                                   "detail": f"考虑烟火和排队时间，改道前往 {route.target}"})
            breaking_now = False
            for win in env.windows.values():
                if not win.usable_for_escape or win.blocked_by_hazard:
                    continue
                if (gx, gz) in win.cell_set:
                    if route.target == win.window_id:
                        agent.state = AGENT_STATE_BREAKING_WINDOW
                        agent.breaking_id = win.window_id
                        agent.break_progress += dt
                        if agent.break_progress >= 2.5:
                            win.broken = True
                            win.passed_count += 1
                            agent.state = AGENT_STATE_EVACUATED
                            agent.evacuated_at = t
                            agent.exit_id = win.window_id
                            if not logged_window_escape:
                                logged_window_escape = True
                                events.append(
                                    {
                                        "t": round(t, 1),
                                        "kind": "window",
                                        "title": f"触发 {win.window_id} 破窗逃生",
                                        "detail": "常规通道受阻，受困人员完成破窗并经外窗直接安全撤离",
                                    }
                                )
                            at_exit = True
                        else:
                            breaking_now = True
                        break
            if at_exit or breaking_now:
                continue

            agent.break_progress = 0.
            agent.breaking_id = None
            if index + 1 < len(route.cells):
                waypoint = env.grid_to_world(*route.cells[index + 1])
            else:
                target = env.doors.get(route.target)
                if target is None:
                    continue
                waypoint = target.x, target.z
            best_dx, best_dz = waypoint[0] - agent.x, waypoint[1] - agent.z
            length = math.hypot(best_dx, best_dz)
            if length:
                best_dx, best_dz = best_dx / length, best_dz / length

            if cur_val + 0.1 < agent.best_cost:
                agent.best_cost, agent.last_progress = cur_val, t
            neighbors = list(crowd.neighbors(agent))
            rep_x, rep_z = 0.0, 0.0
            for ox, oz, _, _ in neighbors:
                d = math.hypot(ox, oz)
                if 0 < d < 0.65:
                    push = (0.65 - d) / d
                    rep_x += ox * push
                    rep_z += oz * push

            dir_x = best_dx + rep_x
            dir_z = best_dz + rep_z
            norm = math.hypot(dir_x, dir_z)
            if norm > 1e-4:
                dir_x /= norm
                dir_z /= norm
                smoke_factor = max(0.45, 1.0 - 0.52 * cur_smoke)
                eff_speed = agent.speed * smoke_factor
                agent.vx = 0.65 * (dir_x * eff_speed) + 0.35 * agent.vx
                agent.vz = 0.65 * (dir_z * eff_speed) + 0.35 * agent.vz

                next_x = agent.x + agent.vx * dt
                next_z = agent.z + agent.vz * dt
                # On contact, prefer the actual next grid centre, then slide along an axis.
                candidates = []
                # Funnel towards the centre of a visible exit instead of its nearest jamb.
                if cur_val < 5:
                    for door in env.doors.values():
                        if door.door_id != route.target or door.door_id in env.closed_ids:
                            continue
                        dx, dz = door.x - agent.x, door.z - agent.z
                        dist = math.hypot(dx, dz)
                        if 0 < dist < 1.25 and env.can_move_segment(agent.x, agent.z, door.x, door.z):
                            stride = min(1.0, eff_speed * dt / dist)
                            candidates.append((agent.x + stride * dx, agent.z + stride * dz))
                            break
                candidates.append((next_x, next_z))
                if waypoint is not None and math.dist((agent.x, agent.z), waypoint) <= eff_speed * dt:
                    candidates.append(waypoint)
                candidates.extend([(next_x, agent.z), (agent.x, next_z)])
                # Offer shorter strides and two side steps before waiting in line.
                if neighbors:
                    dx, dz = next_x - agent.x, next_z - agent.z
                    for scale in (0.5, 0.2):
                        for side in (0, 1, -1):
                            candidates.append((agent.x + scale * (dx - side * dz),
                                               agent.z + scale * (dz + side * dx)))
                    # Tight groups at a jamb may need to yield by a few centimetres.
                    for offset in (0, 1, -1, 2, -2):
                        heading = math.atan2(best_dz, best_dx) + offset * math.pi / 4
                        candidates.append((agent.x + 0.04 * math.cos(heading),
                                           agent.z + 0.04 * math.sin(heading)))
                spacing = SPACING
                if neighbors and t - agent.last_progress > 2.0:
                    # If the queue has stopped advancing, periodically let side arrivals
                    # back away from the jamb so the centre lane can move.
                    for door in env.doors.values():
                        if door.door_id != route.target or door.door_id in env.closed_ids:
                            continue
                        dx, dz = agent.x - door.x, agent.z - door.z
                        across = dx * math.cos(door.yaw) - dz * math.sin(door.yaw)
                        if math.hypot(dx, dz) < 2.0 and abs(across) > door.width / 2 - BODY_RADIUS:
                            if (t - agent.last_progress) % 3 < 1.5:
                                angle = math.atan2(dz, dx)
                                candidates = [(agent.x + length * math.cos(angle + offset),
                                               agent.z + length * math.sin(angle + offset))
                                              for length in (0.12, 0.05, 0.02)
                                              for offset in (0, 0.6, -0.6, 1.2, -1.2, 1.6, -1.6)]
                            break
                for tx, tz in candidates:
                    if math.hypot(tx - agent.x, tz - agent.z) < 1e-6:
                        continue
                    if not _keeps_distance(neighbors, tx - agent.x, tz - agent.z, spacing):
                        continue
                    if env.can_move_segment(agent.x, agent.z, tx, tz, allowed=safe_step):
                        agent.vx, agent.vz = (tx - agent.x) / dt, (tz - agent.z) / dt
                        agent.x, agent.z = tx, tz
                        break
                else:
                    agent.vx = agent.vz = 0.0
                    agent.state = AGENT_STATE_WAIT
                    continue

            agent.state = AGENT_STATE_EXPOSED if cur_smoke >= 0.35 else AGENT_STATE_MOVING

    # Crowd density hotspots for "密度热力模式"
    max_dens = float(np.max(density_acc)) if density_acc.size else 1.0
    density_hotspots: list[list[float]] = []
    if max_dens > 0:
        d_ys, d_xs = np.where(density_acc >= max(2.0, max_dens * 0.16))
        stride_d = 1 if len(d_xs) <= 320 else 2
        for gx, gz in zip(d_xs[::stride_d].tolist(), d_ys[::stride_d].tolist()):
            wx, wz = env.grid_to_world(int(gx), int(gz))
            density_hotspots.append([round(wx, 2), round(wz, 2), round(float(density_acc[gz, gx]) / max_dens, 2)])

    total_n = len(agents)
    evacuated_list = [a for a in agents if a.state == AGENT_STATE_EVACUATED]
    trapped_list = [a for a in agents if a.state == AGENT_STATE_TRAPPED]
    unreached_list = [a for a in agents if a.state not in (AGENT_STATE_EVACUATED, AGENT_STATE_TRAPPED)]

    duration_s = max((a.evacuated_at or 0.0) for a in evacuated_list) if evacuated_list else (frames[-1]["t"] if frames else 0.0)
    if evacuated_list and len(evacuated_list) == total_n:
        events.append(
            {
                "t": round(duration_s, 1),
                "kind": "done",
                "title": "全部人员安全撤离",
                "detail": f"共 {total_n} 人在 {duration_s:.1f} 秒内抵达安全出口/破窗逃生口",
            }
        )
    elif trapped_list or unreached_list:
        events.append(
            {
                "t": round(frames[-1]["t"] if frames else max_seconds, 1),
                "kind": "warn",
                "title": "存在滞留或未撤离人员",
                "detail": f"共 {len(trapped_list) + len(unreached_list)} 人未能及时撤离，建议增开应急出口或破窗点",
            }
        )

    exit_breakdown = [
        {
            "id": d.door_id,
            "kind": d.role,
            "count": d.passed_count,
            "blocked": d.door_id in env.closed_ids,
            "doorMaterial": d.door_material,
            "burnedThrough": d.burned_through,
        }
        for d in sorted(env.doors.values(), key=lambda item: item.passed_count, reverse=True)
        if d.is_exit or d.passed_count > 0 or d.burning or d.burned_through
    ] + [
        {"id": w.window_id, "kind": "breakable_window", "count": w.passed_count, "blocked": w.blocked_by_hazard}
        for w in sorted(env.windows.values(), key=lambda item: item.passed_count, reverse=True)
        if w.usable_for_escape
    ]

    evac_rate = round((len(evacuated_list) / total_n) * 100.0, 1) if total_n else 100.0
    score = max(35.0, min(99.0, evac_rate - len(trapped_list) * 6.0 - max(0.0, duration_s - 60.0) * 0.12))

    compute_ms = int(round((time.perf_counter() - started) * 1000))
    return {
        "schema": "firesafe-sim-2d@2",
        "computeMs": compute_ms,
        "fireOrigin": {"x": round(fx, 2), "z": round(fz, 2), "roomId": fire_room_id, "roomLabel": fire_room_label or "通道/未知区域"},
        "intensity": intensity,
        "intensityLabel": str(preset["label"]),
        "cellSize": round(env.cell_size, 3),
        "totalPeople": total_n,
        "evacuatedTotal": len(evacuated_list),
        "trappedTotal": len(trapped_list) + len(unreached_list),
        "evacuationRate": evac_rate,
        "durationSeconds": round(duration_s, 1),
        "score": round(score, 1),
        "peakHrrKw": round(max((f["hrrKw"] for f in frames), default=0.0), 1),
        "maxFedPct": max((int(round(a.fed * 100)) for a in agents), default=0),
        "reroutedCount": sum(1 for a in agents if a.rerouted),
        "ignitedZoneCount": sum(1 for z in env.combustibles.values() if z.ignited),
        "burnedThroughDoorCount": sum(1 for d in env.doors.values() if d.burned_through),
        "frames": frames,
        "flowVectors": flow_vectors,
        "densityHotspots": density_hotspots,
        "exitBreakdown": exit_breakdown,
        "events": sorted(events, key=lambda item: item["t"]),
    }
