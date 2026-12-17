"""Grid routing for the demo. Times are absolute simulation seconds, distances in metres."""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

Cell = tuple[int, int]  # x, z; arrays use [z, x]
STEPS = tuple((dx, dz, math.hypot(dx, dz))
              for dx in (-1, 0, 1) for dz in (-1, 0, 1) if dx or dz)


@dataclass(frozen=True)
class Goal:
    name: str
    delay: float = 0.
    available_at: float = 0.
    preference: float = 0.  # ranking penalty in seconds, never added to physical arrival


@dataclass(frozen=True)
class Route:
    cells: tuple[Cell, ...]
    target: str
    finish: float


def neighbors(mask, x, z):
    height, width = mask.shape
    for dx, dz, scale in STEPS:
        a, b = x + dx, z + dz
        if not (0 <= a < width and 0 <= b < height and mask[b, a]):
            continue
        if dx and dz and not (mask[z, a] and mask[b, x]):
            continue
        yield a, b, scale


def shortest_distances(mask, goals, cell_size):
    """Multi-source Dijkstra. No smoke, waiting time or preference bias."""
    dist = np.full(mask.shape, np.inf)
    heap = []
    for x, z in goals:
        if mask[z, x]:
            dist[z, x] = 0.
            heapq.heappush(heap, (0., x, z))
    while heap:
        cost, x, z = heapq.heappop(heap)
        if cost > dist[z, x]:
            continue
        for a, b, scale in neighbors(mask, x, z):
            new = cost + scale * cell_size
            if new < dist[b, a]:
                dist[b, a] = new
                heapq.heappush(heap, (new, a, b))
    return dist


def plan_route(start: Cell, goals: dict[Cell, list[Goal]], distance, deadlines,
               seconds_per_metre, cell_size, speed, now, reaction=0.) -> Route | None:
    """Earliest feasible A* with nonnegative terminal costs and a distance lower bound."""
    x, z = start
    departure = max(now, reaction)
    if not math.isfinite(distance[z, x]) or departure >= deadlines[z, x]:
        return None
    reachable = np.isfinite(distance) & (deadlines > departure)
    heap = [(departure + distance[z, x] / speed, departure, x, z)]
    earliest = {start: departure}
    parent = {}
    best = math.inf
    result = None
    while heap:
        bound, t, x, z = heapq.heappop(heap)
        if bound >= best:
            break
        if t > earliest[x, z]:
            continue
        for goal in goals.get((x, z), ()):
            finish = max(t, goal.available_at) + goal.delay
            if finish < deadlines[z, x] and finish + goal.preference < best:
                best = finish + goal.preference
                result = (x, z), goal.name, finish
        for a, b, scale in neighbors(reachable, x, z):
            arrival = t + cell_size * scale * max(seconds_per_metre[z, x], seconds_per_metre[b, a])
            if arrival >= earliest.get((a, b), math.inf):
                continue
            if arrival >= min(deadlines[z, x], deadlines[b, a]):
                continue
            if a != x and b != z and arrival >= min(deadlines[z, a], deadlines[b, x]):
                continue
            estimate = arrival + distance[b, a] / speed
            if estimate >= best:
                continue
            earliest[a, b] = arrival
            parent[a, b] = (x, z)
            heapq.heappush(heap, (estimate, arrival, a, b))
    if result is None:
        return None
    cell, name, finish = result
    path = [cell]
    while cell != start:
        cell = parent[cell]
        path.append(cell)
    return Route(tuple(reversed(path)), name, finish)


def forecast(distance, preset, horizon):
    """Invert the simulator's t² radius model up to the end of this run."""
    def crossing(kind, level, base, gain, minimum, fraction):
        lo = np.zeros_like(distance, dtype=float)
        hi = np.full_like(lo, horizon + 1.)
        for _ in range(18):
            mid = (lo + hi) / 2
            heat = np.minimum(preset['max_hrr_kw'], preset['alpha'] * (mid + 1.5)**2)
            radius = base + preset[kind + '_speed'] * mid + gain * np.sqrt(heat)
            reached = radius - level * np.maximum(minimum, radius * fraction) >= distance
            hi = np.where(reached, mid, hi)
            lo = np.where(reached, lo, mid)
        return np.where(hi > horizon, np.inf, lo)

    smoke = crossing('smoke', .90, .85, .032, 1.6, .55)
    fire = crossing('fire', .45, .45, .014, .75, .45)
    ignition = crossing('fire', .25, .45, .014, .75, .45)
    return np.minimum(smoke, fire), np.minimum(smoke, ignition)


def routing_snapshot(env, predicted, door_times, fire, smoke, now):
    deadline = predicted.copy()
    deadline[(fire >= .45) | (smoke >= .90) | ~env.passable_mask] = now
    goals = {}
    for door in env.doors.values():
        if door.door_id in env.closed_ids or not door.cells:
            continue
        closes = min(door_times[z, x] for x, z in door.cells)
        for x, z in door.cells:
            deadline[z, x] = min(deadline[z, x], closes)
        if not door.is_exit:
            continue
        capacity = max(2, round(door.capacity_per_sec * 1.5))
        available = now
        if len(door.recent_pass_times) >= capacity:
            available = door.recent_pass_times[0] + 1.75
        goal = Goal(door.door_id, available_at=available)
        for x, z in door.portal_cells:
            deadline[z, x] = min(deadline[z, x], closes)
            if deadline[z, x] > now:
                goals.setdefault((x, z), []).append(goal)
    if env.allow_stair_fallback:
        for z, x in zip(*np.where(env.stair_mask & (deadline > now))):
            goals.setdefault((x, z), []).append(Goal('ST1'))
    for win in env.windows.values():
        if win.usable_for_escape and not win.blocked_by_hazard:
            for x, z in win.cells:
                if deadline[z, x] > now:
                    goals.setdefault((x, z), []).append(Goal(win.window_id, delay=2.5, preference=15.))
    return deadline, goals
