from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import heapq
import math
import random
import time
from typing import Any

import numpy as np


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
    blocked_by_hazard: bool = False
    capacity_per_sec: float = 1.4
    cells: list[tuple[int, int]] = field(default_factory=list)
    passed_count: int = 0
    recent_pass_times: deque[float] = field(default_factory=deque)


@dataclass
class WindowPortal:
    window_id: str
    x: float
    z: float
    width: float
    usable_for_escape: bool
    blocked_by_hazard: bool = False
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
    exposure: float = 0.0
    evacuated_at: float | None = None
    exit_id: str | None = None
    vx: float = 0.0
    vz: float = 0.0


class PlanSimulationEnvironment:
    """Discretizes a 2D PlanData snapshot into a physics-aware grid for evacuation simulation."""

    def __init__(
        self,
        plan: dict[str, Any],
        *,
        furniture: list[dict[str, Any]] | None = None,
        blocked_door_ids: set[str] | None = None,
        escapable_window_ids: set[str] | None = None,
    ) -> None:
        self.plan = plan
        self.furniture = furniture or []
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
        self.cell_size = max(0.24, max(span_x, span_z) / 220.0)
        self.nx = max(12, int(math.ceil(span_x / self.cell_size)) + 1)
        self.ny = max(12, int(math.ceil(span_z / self.cell_size)) + 1)

        self.wall_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.elevator_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.stair_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.furniture_mask = np.zeros((self.ny, self.nx), dtype=bool)
        self.room_grid = np.full((self.ny, self.nx), -1, dtype=np.int32)
        self.interior_mask = np.zeros((self.ny, self.nx), dtype=bool)

        self.rooms_by_id: dict[int, dict[str, Any]] = {}
        self.doors: dict[str, DoorPortal] = {}
        self.windows: dict[str, WindowPortal] = {}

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

        # 2. Walls (prefer per-edge wall polygons in "walls" so enclosed rooms never fill solid)
        wall_items = [w for w in (self.plan.get("walls") or []) if w.get("polygon")]
        if wall_items:
            for wall in wall_items:
                self._rasterize_polygon(self.wall_mask, list(wall["polygon"]), True)
        else:
            wall_polys = list(self.plan.get("wallPolygons") or [])
            if wall_polys:
                for poly in wall_polys:
                    self._rasterize_polygon(self.wall_mask, list(poly or []), True)
            else:
                for edge in (self.plan.get("graph") or {}).get("edges") or []:
                    s = edge.get("start") or {}
                    e = edge.get("end") or {}
                    sx, sz = _safe_float(s.get("x")), _safe_float(s.get("z"))
                    ex, ez = _safe_float(e.get("x")), _safe_float(e.get("z"))
                    length = math.hypot(ex - sx, ez - sz)
                    if length > 0.05:
                        rot = -math.atan2(ez - sz, ex - sx)
                        for gx, gz in self._rasterize_box((sx + ex) / 2, (sz + ez) / 2, length, _safe_float(edge.get("thickness"), 0.24), rot):
                            self.wall_mask[gz, gx] = True

        # 2b. Windows form part of the solid exterior wall envelope during flood-fill
        # so outdoor space cannot leak inside through window openings in the wall graph.
        for win in self.plan.get("windows") or []:
            cells = self._rasterize_box(
                _safe_float(win.get("x")),
                _safe_float(win.get("z")),
                max(0.6, _safe_float(win.get("width"), 1.2) + 0.35),
                max(0.45, self.cell_size * 2.0),
                _safe_float(win.get("rotationY"), 0.0),
            )
            for gx, gz in cells:
                self.wall_mask[gz, gx] = True

        # 3. Elevators (hard forbidden) & Stairs (usable fire escape targets)
        for elev in self.plan.get("elevators") or []:
            cells = self._rasterize_box(
                _safe_float(elev.get("x")),
                _safe_float(elev.get("z")),
                _safe_float(elev.get("width"), 1.6),
                _safe_float(elev.get("depth"), 1.6),
                _safe_float(elev.get("rotationY"), 0.0),
            )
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
            width = max(0.65, _safe_float(door.get("width"), 0.9))
            cells = self._rasterize_box(
                _safe_float(door.get("x")),
                _safe_float(door.get("z")),
                max(0.55, width * 0.88),
                max(0.7, self.cell_size * 2.8),
                _safe_float(door.get("rotationY"), 0.0),
            )
            for gx, gz in cells:
                door_seal_mask[gz, gx] = True
            if not blocked_by_user:
                for gx, gz in cells:
                    if not self.elevator_mask[gz, gx]:
                        self.wall_mask[gz, gx] = False

            portal = DoorPortal(
                door_id=did,
                role=role,
                x=_safe_float(door.get("x")),
                z=_safe_float(door.get("z")),
                width=width,
                is_exit=is_exit and role != "elevator_door",
                blocked_by_user=blocked_by_user,
                capacity_per_sec=max(1.0, width * 1.45),
                cells=cells,
            )
            self.doors[did] = portal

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

        self.passable_mask = ~self.wall_mask & ~self.elevator_mask & ~self.exterior_mask

        # Guarantee at least one fallback exit sink if user hasn't marked any exits yet
        if not any(d.is_exit and not d.blocked_by_user for d in self.doors.values()):
            for stair in self.plan.get("stairs") or []:
                sx, sz = _safe_float(stair.get("x")), _safe_float(stair.get("z"))
                gx, gz = self.world_to_grid(sx, sz)
                self.wall_mask[gz, gx] = False
                self.exterior_mask[gz, gx] = False
                self.passable_mask[gz, gx] = True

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

    def can_move_segment(self, x0: float, z0: float, x1: float, z1: float) -> bool:
        """Verifies no thin-wall tunneling occurs along a single step segment."""
        for frac in (0.25, 0.5, 0.75, 1.0):
            gx, gz = self.world_to_grid(x0 + (x1 - x0) * frac, z0 + (z1 - z0) * frac)
            if not self.passable_mask[gz, gx]:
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
                    if self.passable_mask[nz, nx]:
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
    baseline_pot = _compute_potential_field(baseline_env, zero_field, zero_field)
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
        min_sep = 0.42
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
            for sep in (min_sep, 0.28, 0.0):
                if room_placed >= count:
                    break
                for idx in candidate_indices:
                    if room_placed >= count:
                        break
                    gx, gz = int(xs[idx]), int(ys[idx])
                    wx = env.min_x + gx * env.cell_size + rng.uniform(-0.08, 0.08)
                    wz = env.min_z + gz * env.cell_size + rng.uniform(-0.08, 0.08)
                    if fire_origin and math.hypot(wx - fx, wz - fz) < 0.85:
                        continue
                    if sep > 0 and any(math.hypot(wx - px, wz - pz) < sep for px, pz in placed_coords):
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

    # Mode 1 fallback if drawing has no enclosed rooms
    if total_people > 0 and not agents:
        ys, xs = np.where(env.passable_mask & reachable_spawn_mask & ~env.stair_mask & ~elev_pad)
        indices = list(range(len(xs)))
        rng.shuffle(indices)
        fx, fz = fire_origin if fire_origin else (float("inf"), float("inf"))
        for idx in indices[:total_people]:
            gx, gz = int(xs[idx]), int(ys[idx])
            wx, wz = env.grid_to_world(gx, gz)
            if fire_origin and math.hypot(wx - fx, wz - fz) < 0.85:
                continue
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
                    room_id=None,
                )
            )

    # Mode 3: append manual mouse-placed occupants on top
    for idx, manual in enumerate(manual_occupants or [], start=1):
        raw_x = _safe_float(manual.get("x"))
        raw_z = _safe_float(manual.get("z"))
        snapped = env.snap_to_passable(raw_x, raw_z)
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


def _compute_hazard_geodesic(env: PlanSimulationEnvironment, fire_gx: int, fire_gz: int) -> np.ndarray:
    """Computes wall-respecting geodesic distance from fire origin (walls allow minimal delayed bleed)."""
    dist = np.full((env.ny, env.nx), np.inf, dtype=np.float32)
    dist[fire_gz, fire_gx] = 0.0
    heap: list[tuple[float, int, int]] = [(0.0, fire_gx, fire_gz)]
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
            if env.elevator_mask[nz, nx]:
                continue
            # Solid walls block rapid spread heavily; open rooms/doors allow free flow
            step_cost = (cs * step_scale) * (12.0 if env.wall_mask[nz, nx] else 1.0)
            nd = cur_d + step_cost
            if nd < dist[nz, nx]:
                dist[nz, nx] = nd
                heapq.heappush(heap, (nd, nx, nz))
    return dist


def _compute_potential_field(
    env: PlanSimulationEnvironment,
    fire_field: np.ndarray,
    smoke_field: np.ndarray,
    *,
    ignore_smoke_fallback: bool = False,
) -> np.ndarray:
    """Multi-source Dijkstra potential field from all active exits (primary doors + breakable windows)."""
    dist = np.full((env.ny, env.nx), np.inf, dtype=np.float32)
    heap: list[tuple[float, int, int]] = []

    has_active_sink = False
    for door in env.doors.values():
        if not door.is_exit or door.blocked_by_user or door.blocked_by_hazard:
            continue
        # Load balancing bias keeps huge crowds splitting between available exits
        load_bias = min(4.0, len(door.recent_pass_times) * 0.45)
        for gx, gz in door.cells:
            if env.passable_mask[gz, gx] and fire_field[gz, gx] < 0.55:
                if load_bias < dist[gz, gx]:
                    dist[gz, gx] = load_bias
                    heapq.heappush(heap, (load_bias, gx, gz))
                    has_active_sink = True

    # Secondary emergency sinks: breakable windows carry an extra penalty so normal doors win whenever safe
    for win in env.windows.values():
        if not win.usable_for_escape or win.blocked_by_hazard:
            continue
        window_penalty = 20.0
        for gx, gz in win.cells:
            if env.passable_mask[gz, gx] and fire_field[gz, gx] < 0.55:
                if window_penalty < dist[gz, gx]:
                    dist[gz, gx] = window_penalty
                    heapq.heappush(heap, (window_penalty, gx, gz))
                    has_active_sink = True

    # Fallback: usable stair polygon entries if building lacks tagged exit doors
    if not has_active_sink and np.any(env.stair_mask):
        ys, xs = np.where(env.stair_mask & ~env.wall_mask)
        for gx, gz in zip(xs.tolist(), ys.tolist()):
            dist[gz, gx] = 0.0
            heapq.heappush(heap, (0.0, gx, gz))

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
            if not env.passable_mask[nz, nx]:
                continue
            if dx != 0 and dz != 0:
                if not (env.passable_mask[gz, nx] and env.passable_mask[nz, gx]):
                    continue
            fire_val = float(fire_field[nz, nx])
            if not ignore_smoke_fallback and fire_val >= 0.45:
                continue
            smoke_val = float(smoke_field[nz, nx])
            hazard_cost = (fire_val * 40.0 if ignore_smoke_fallback else fire_val * 24.0 + smoke_val * 11.0)
            nd = cur_d + (cs * step_scale) * (1.0 + hazard_cost)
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
    occupants_override: list[dict[str, Any]] | None = None,
    manual_occupants: list[dict[str, Any]] | None = None,
    blocked_door_ids: list[str] | None = None,
    escapable_window_ids: list[str] | None = None,
    max_seconds: float = 150.0,
) -> dict[str, Any]:
    """Runs a full 2D fire-growth + smoke-diffusion + multi-exit crowd evacuation simulation."""
    started = time.perf_counter()
    preset = INTENSITY_PRESETS.get(intensity, INTENSITY_PRESETS["中等"])

    blocked_set = set(blocked_door_ids or [])
    escapable_set = set(escapable_window_ids) if escapable_window_ids is not None else None

    env = PlanSimulationEnvironment(
        plan,
        furniture=furniture,
        blocked_door_ids=blocked_set,
        escapable_window_ids=escapable_set,
    )

    snapped_fire = env.snap_to_passable(fire_x, fire_z, max_radius_cells=14)
    if snapped_fire is None:
        fx, fz = fire_x, fire_z
    else:
        fx, fz = snapped_fire
    fire_gx, fire_gz = env.world_to_grid(fx, fz)
    fire_room_id, fire_room_label = env.find_room_at(fx, fz)

    if occupants_override:
        agents: list[SimAgent] = []
        for idx, item in enumerate(occupants_override, start=1):
            snapped = env.snap_to_passable(_safe_float(item.get("x")), _safe_float(item.get("z")))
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

    hazard_dist = _compute_hazard_geodesic(env, fire_gx, fire_gz)
    dt = 0.25
    frame_interval = 0.5
    steps_per_frame = max(1, int(round(frame_interval / dt)))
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
    logged_window_escape = False
    logged_flashover = False

    potential = _compute_potential_field(env, fire_field, smoke_field)
    fallback_potential = potential
    frames: list[dict[str, Any]] = []

    neighbors_8 = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
    last_replan_t = -99.0

    def record_frame(cur_t: float, hrr_kw: float, fire_r: float, smoke_r: float) -> None:
        # Downsample active hazard cells cleanly to keep JSON lightweight and fast
        f_ys, f_xs = np.where(fire_field >= 0.12)
        s_ys, s_xs = np.where((smoke_field >= 0.12) & (fire_field < 0.2))
        stride_f = 1 if len(f_xs) <= 350 else 2
        stride_s = 1 if len(s_xs) <= 450 else 2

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

        frames.append(
            {
                "t": round(cur_t, 2),
                "hrrKw": round(hrr_kw, 1),
                "fireRadiusM": round(fire_r, 2),
                "smokeRadiusM": round(smoke_r, 2),
                "fireAreaM2": fire_area,
                "smokeAreaM2": smoke_area,
                "evacuatedCount": evac_n,
                "exposedCount": exposed_n,
                "trappedCount": trapped_n,
                "blockedDoors": [d.door_id for d in env.doors.values() if d.blocked_by_hazard],
                "fireCells": fire_cells,
                "smokeCells": smoke_cells,
                "agents": [
                    [a.agent_id, round(a.x, 2), round(a.z, 2), a.state]
                    for a in agents
                ],
            }
        )

    for step in range(max_steps + 1):
        t = step * dt
        # 1. t-squared Fire Growth + Geodesic Flame & Smoke Expansion
        hrr_kw = min(max_hrr, alpha * (t + 1.5) ** 2)
        fire_r = 0.45 + fire_speed * t + 0.014 * math.sqrt(hrr_kw)
        smoke_r = 0.85 + smoke_speed * t + 0.032 * math.sqrt(hrr_kw)

        fire_field = np.clip((fire_r - hazard_dist) / max(0.75, fire_r * 0.45), 0.0, 1.0)
        smoke_field = np.clip((smoke_r - hazard_dist) / max(1.6, smoke_r * 0.55), 0.0, 1.0)
        fire_field[env.elevator_mask] = 0.0
        smoke_field[env.elevator_mask] = 0.0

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

        # 2. Check hazard blockage on doors & windows
        replan_needed = (t - last_replan_t >= 1.5)
        for door in env.doors.values():
            if door.blocked_by_user or not door.cells:
                continue
            max_fire = max(float(fire_field[gz, gx]) for gx, gz in door.cells)
            max_smoke = max(float(smoke_field[gz, gx]) for gx, gz in door.cells)
            if not door.blocked_by_hazard and (max_fire >= 0.48 or max_smoke >= 0.92):
                door.blocked_by_hazard = True
                replan_needed = True
                if door.door_id not in logged_doors:
                    logged_doors.add(door.door_id)
                    events.append(
                        {
                            "t": round(t, 1),
                            "kind": "block",
                            "title": f"{door.door_id} 被烟火封堵",
                            "detail": "高温/浓烟阻断通行，后方人员触发动态重规划分流",
                        }
                    )
            while door.recent_pass_times and t - door.recent_pass_times[0] > 1.5:
                door.recent_pass_times.popleft()

        for win in env.windows.values():
            if not win.usable_for_escape or not win.cells:
                continue
            max_fire = max(float(fire_field[gz, gx]) for gx, gz in win.cells)
            if not win.blocked_by_hazard and max_fire >= 0.55:
                win.blocked_by_hazard = True
                replan_needed = True

        if replan_needed:
            potential = _compute_potential_field(env, fire_field, smoke_field, ignore_smoke_fallback=False)
            fallback_potential = _compute_potential_field(env, fire_field, smoke_field, ignore_smoke_fallback=True)
            last_replan_t = t

        if step % steps_per_frame == 0:
            record_frame(t, hrr_kw, fire_r, smoke_r)

        active_agents = [a for a in agents if a.state not in (AGENT_STATE_EVACUATED, AGENT_STATE_TRAPPED)]
        if not active_agents and step >= 2:
            if step % steps_per_frame != 0:
                record_frame(t, hrr_kw, fire_r, smoke_r)
            break

        # 3. Advance active agents along potential gradient + social avoidance + door throughput
        for idx_a, agent in enumerate(active_agents):
            gx, gz = env.world_to_grid(agent.x, agent.z)
            density_acc[gz, gx] += 1.0

            cur_fire = float(fire_field[gz, gx])
            cur_smoke = float(smoke_field[gz, gx])
            if cur_fire >= 0.72:
                agent.exposure += dt * 1.4
            elif cur_smoke >= 0.45:
                agent.exposure += dt * 0.25

            if agent.exposure >= 3.2:
                agent.state = AGENT_STATE_TRAPPED
                continue

            if t < agent.reaction_time:
                agent.state = AGENT_STATE_WAIT
                continue

            # Entering a usable fire-escape staircase safely counts as evacuated
            if env.stair_mask[gz, gx]:
                nearest_door = min(
                    (d for d in env.doors.values() if d.is_exit),
                    key=lambda d: math.hypot(agent.x - d.x, agent.z - d.z),
                    default=None,
                )
                if nearest_door is not None:
                    nearest_door.passed_count += 1
                    agent.exit_id = nearest_door.door_id
                else:
                    agent.exit_id = "ST1"
                agent.state = AGENT_STATE_EVACUATED
                agent.evacuated_at = t
                continue

            # Check arrival at active exit door
            evacuated_now = False
            for door in env.doors.values():
                if not door.is_exit or door.blocked_by_user or door.blocked_by_hazard:
                    continue
                if math.hypot(agent.x - door.x, agent.z - door.z) <= max(0.55, door.width * 0.65):
                    # Door throughput queue slot check
                    if len(door.recent_pass_times) < max(2, int(round(door.capacity_per_sec * 1.5))):
                        door.recent_pass_times.append(t)
                        door.passed_count += 1
                        agent.state = AGENT_STATE_EVACUATED
                        agent.evacuated_at = t
                        agent.exit_id = door.door_id
                        evacuated_now = True
                    else:
                        agent.vx *= 0.3
                        agent.vz *= 0.3
                    break
            if evacuated_now:
                continue

            # Check breakable window emergency evacuation (only when routing toward a window sink or already breaking)
            field = potential if math.isfinite(float(potential[gz, gx])) else fallback_potential
            cur_val = float(field[gz, gx])
            breaking_now = False
            for win in env.windows.values():
                if not win.usable_for_escape or win.blocked_by_hazard:
                    continue
                if (gx, gz) in win.cell_set or math.hypot(agent.x - win.x, agent.z - win.z) <= max(0.92, win.width * 0.62):
                    if agent.break_progress > 0 or (math.isfinite(cur_val) and cur_val >= 14.0):
                        agent.state = AGENT_STATE_BREAKING_WINDOW
                        agent.break_progress += dt
                        if agent.break_progress >= 2.5:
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
                            evacuated_now = True
                        else:
                            # Stay right at the window while breaking it — never walk away or to another exit
                            breaking_now = True
                        break
            if evacuated_now or breaking_now:
                continue

            if not math.isfinite(cur_val):
                agent.state = AGENT_STATE_EXPOSED if cur_smoke >= 0.35 else AGENT_STATE_WAIT
                continue

            best_dx, best_dz = 0.0, 0.0
            best_drop = 0.0
            for dx_c, dz_c in neighbors_8:
                nx_c, nz_c = gx + dx_c, gz + dz_c
                if not (0 <= nx_c < env.nx and 0 <= nz_c < env.ny):
                    continue
                n_val = float(field[nz_c, nx_c])
                if not math.isfinite(n_val):
                    continue
                step_dist = math.hypot(dx_c, dz_c)
                drop = (cur_val - n_val) / step_dist
                if drop > best_drop:
                    best_drop = drop
                    best_dx, best_dz = dx_c / step_dist, dz_c / step_dist

            # Personal separation push to avoid stacking on the same pixel
            rep_x, rep_z = 0.0, 0.0
            for idx_b, other in enumerate(active_agents):
                if idx_b == idx_a:
                    continue
                ox = agent.x - other.x
                oz = agent.z - other.z
                d2 = ox * ox + oz * oz
                if 1e-4 < d2 < 0.25:  # within 0.5m
                    d = math.sqrt(d2)
                    push = (0.5 - d) / 0.5
                    rep_x += (ox / d) * push * 0.55
                    rep_z += (oz / d) * push * 0.55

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
                if env.can_move_segment(agent.x, agent.z, next_x, next_z):
                    agent.x, agent.z = next_x, next_z
                else:
                    # Slide cleanly along single axis without tunneling through thin walls
                    if env.can_move_segment(agent.x, agent.z, next_x, agent.z):
                        agent.x = next_x
                    elif env.can_move_segment(agent.x, agent.z, agent.x, next_z):
                        agent.z = next_z

            agent.state = AGENT_STATE_EXPOSED if cur_smoke >= 0.35 else AGENT_STATE_MOVING

    # Flow vectors sampled every ~1.2m from initial clean potential field for "流线模式"
    clean_potential = _compute_potential_field(
        env,
        np.zeros_like(fire_field),
        np.zeros_like(smoke_field),
    )
    flow_vectors: list[list[float]] = []
    stride_v = max(4, int(round(1.2 / env.cell_size)))
    for gz in range(2, env.ny - 2, stride_v):
        for gx in range(2, env.nx - 2, stride_v):
            if not env.passable_mask[gz, gx]:
                continue
            val = float(clean_potential[gz, gx])
            if not math.isfinite(val):
                continue
            vx, vz = 0.0, 0.0
            best_drop = 0.0
            for dx_c, dz_c in neighbors_8:
                nval = float(clean_potential[gz + dz_c, gx + dx_c])
                if not math.isfinite(nval):
                    continue
                drop = (val - nval) / math.hypot(dx_c, dz_c)
                if drop > best_drop:
                    best_drop = drop
                    vx, vz = dx_c / math.hypot(dx_c, dz_c), dz_c / math.hypot(dx_c, dz_c)
            if abs(vx) + abs(vz) > 0.1:
                wx, wz = env.grid_to_world(gx, gz)
                flow_vectors.append([round(wx, 2), round(wz, 2), round(vx, 2), round(vz, 2)])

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
        {"id": d.door_id, "kind": d.role, "count": d.passed_count, "blocked": d.blocked_by_hazard or d.blocked_by_user}
        for d in sorted(env.doors.values(), key=lambda item: item.passed_count, reverse=True)
        if d.is_exit or d.passed_count > 0
    ] + [
        {"id": w.window_id, "kind": "breakable_window", "count": w.passed_count, "blocked": w.blocked_by_hazard}
        for w in sorted(env.windows.values(), key=lambda item: item.passed_count, reverse=True)
        if w.usable_for_escape
    ]

    evac_rate = round((len(evacuated_list) / total_n) * 100.0, 1) if total_n else 100.0
    score = max(35.0, min(99.0, evac_rate - len(trapped_list) * 6.0 - max(0.0, duration_s - 60.0) * 0.12))

    compute_ms = int(round((time.perf_counter() - started) * 1000))
    return {
        "schema": "firesafe-sim-2d@1",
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
        "frames": frames,
        "flowVectors": flow_vectors,
        "densityHotspots": density_hotspots,
        "exitBreakdown": exit_breakdown,
        "events": sorted(events, key=lambda item: item["t"]),
    }
