"""Wall graph + 2D plan payload builder.

Turns the flat semantic model (wall boxes, doors, windows, rooms) into:

* a planar wall graph: snapped nodes + edges (walls share node ids, so the
  topology is continuous by construction) + opening gaps;
* a render-oriented 2D plan: wall footprints, door/window pre-marks, room
  polygons and basic connectivity diagnostics.

Doors/exits here are *machine pre-marks* (source="auto"); a later human review
layer will add/remove/adjust them.
"""

from __future__ import annotations

import math
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import split, unary_union
from shapely.strtree import STRtree


PLAN_SCHEMA = "firesafe-plan@1"


def _round(value: float) -> float:
    return round(float(value), 4)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _wall_centerline(box: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return (start, end) of a semantic wall box centerline in plan (x, z) coords."""
    width = float(box["dimensions"]["width"])
    rotation = float(box["rotationY"])
    cx = float(box["position"]["x"])
    cz = float(box["position"]["z"])
    ux, uz = math.cos(rotation), -math.sin(rotation)
    half = width / 2.0
    return (cx - ux * half, cz - uz * half), (cx + ux * half, cz + uz * half)


def _is_outer(position: dict, bounds: dict, margin: float) -> bool:
    return min(
        abs(float(position["x"]) - bounds["minX"]),
        abs(float(position["x"]) - bounds["maxX"]),
        abs(float(position["z"]) - bounds["minZ"]),
        abs(float(position["z"]) - bounds["maxZ"]),
    ) <= margin


class _DisjointSet:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        self.parent.setdefault(item, item)
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != root:
            self.parent[item], item = root, self.parent[item]
        return root

    def union(self, left: str, right: str) -> None:
        root_left, root_right = self.find(left), self.find(right)
        if root_left != root_right:
            self.parent[root_right] = root_left


def _snap_endpoints(
    centerlines: list[tuple[tuple[float, float], tuple[float, float]]],
    tolerance: float,
) -> list[tuple[str, str]]:
    """Cluster endpoints within tolerance and return node ids per centerline."""
    cell = max(tolerance, 1e-4)
    grid: dict[tuple[int, int], list[str]] = defaultdict(list)
    clusters = _DisjointSet()
    members: dict[str, list[tuple[float, float]]] = defaultdict(list)

    index = 0
    for start, end in centerlines:
        for point in (start, end):
            key = f"P{index}"
            index += 1
            members[key].append(point)
            cell_key = (int(math.floor(point[0] / cell)), int(math.floor(point[1] / cell)))
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for other in grid.get((cell_key[0] + dx, cell_key[1] + dz), []):
                        other_point = members[other][0]
                        if math.hypot(point[0] - other_point[0], point[1] - other_point[1]) <= tolerance:
                            clusters.union(other, key)
            grid[cell_key].append(key)

    representatives: dict[str, tuple[float, float]] = {}
    for root_id in {clusters.find(key) for key in members}:
        points = [point for key, values in members.items() if clusters.find(key) == root_id for point in values]
        representatives[root_id] = (
            _round(sum(point[0] for point in points) / len(points)),
            _round(sum(point[1] for point in points) / len(points)),
        )

    node_ids: dict[str, str] = {}
    for root_id in representatives:
        node_ids[root_id] = f"N{len(node_ids) + 1}"

    lines_nodes: list[tuple[str, str]] = []
    index = 0
    for _start, _end in centerlines:
        start_key = clusters.find(f"P{index}")
        end_key = clusters.find(f"P{index + 1}")
        index += 2
        lines_nodes.append((node_ids[start_key], node_ids[end_key]))
    return lines_nodes


def _edge_angle(angle_a: float, angle_b: float) -> float:
    delta = abs(angle_a - angle_b) % (2 * math.pi)
    return min(delta, 2 * math.pi - delta)


def _snap_nodes_to_edges(
    edges: list[dict],
    node_points: dict[str, tuple[float, float]],
    tolerance: float,
) -> tuple[list[dict], dict[str, tuple[float, float]]]:
    """Split an edge when a free wall endpoint lies on its interior (T junction)."""
    changed = True
    guard = 0
    while changed and guard < 200:
        changed = False
        guard += 1
        degree: dict[str, int] = defaultdict(int)
        for edge in edges:
            degree[edge["from"]] += 1
            degree[edge["to"]] += 1
        for node_id, point in list(node_points.items()):
            if degree.get(node_id, 0) > 1:
                continue
            probe = Point(point)
            best: tuple[float, int, float, LineString] | None = None
            for edge_index, edge in enumerate(edges):
                if edge["from"] == node_id or edge["to"] == node_id:
                    continue
                line = LineString([
                    (edge["start"]["x"], edge["start"]["z"]),
                    (edge["end"]["x"], edge["end"]["z"]),
                ])
                if line.length <= 1e-9:
                    continue
                distance = line.distance(probe)
                if distance > tolerance:
                    continue
                t = line.project(probe) / line.length
                if not 0.02 < t < 0.98:
                    continue
                candidate = (distance, edge_index, t, line)
                if best is None or candidate[0] < best[0]:
                    best = candidate
            if best is None:
                continue
            _distance, edge_index, t, line = best
            edge = edges[edge_index]
            projected = line.interpolate(t * line.length)
            node_points[node_id] = (_round(projected.x), _round(projected.y))
            first = dict(edge)
            first["id"] = f"{edge['id']}a"
            first["to"] = node_id
            first["end"] = {"x": node_points[node_id][0], "z": node_points[node_id][1]}
            second = dict(edge)
            second["id"] = f"{edge['id']}b"
            second["from"] = node_id
            second["start"] = {"x": node_points[node_id][0], "z": node_points[node_id][1]}
            edges[edge_index:edge_index + 1] = [first, second]
            changed = True
            break
    return edges, node_points


def build_plan(semantic: dict) -> dict:
    walls = semantic.get("walls") or []
    doors = semantic.get("doors") or []
    windows = semantic.get("windows") or []
    elevators = semantic.get("elevators") or []
    stairs = semantic.get("stairs") or []
    rooms = semantic.get("rooms") or []
    bounds = semantic.get("bounds") or {}
    warnings: list[str] = []

    if not walls or not bounds:
        return {
            "schema": PLAN_SCHEMA,
            "unit": "meter",
            "bounds": bounds,
            "walls": [],
            "wallPolygons": [],
            "doors": [],
            "windows": [],
            "elevators": [],
            "stairs": [],
            "rooms": [],
            "graph": {"nodes": [], "edges": [], "openings": [], "stats": {"components": 0}},
            "warnings": ["没有可用的墙体数据，无法生成平面图"],
        }

    thicknesses = sorted(float(wall["dimensions"]["depth"]) for wall in walls)
    median_thickness = thicknesses[len(thicknesses) // 2] if thicknesses else 0.2
    tolerance = _clamp(median_thickness * 1.2, 0.08, 0.25)

    centerlines = [_wall_centerline(wall) for wall in walls]
    nodes_by_line = _snap_endpoints(centerlines, tolerance)

    edges: list[dict] = []
    for index, (wall, (start, end)) in enumerate(zip(walls, centerlines)):
        node_a, node_b = nodes_by_line[index]
        if node_a == node_b:
            continue
        thickness = float(wall["dimensions"]["depth"])
        edges.append(
            {
                "id": f"W{len(edges) + 1}",
                "from": node_a,
                "to": node_b,
                "thickness": _round(thickness),
                "height": _round(float(wall["dimensions"]["height"])),
                "confidence": _round(float(wall.get("confidence", 0.6))),
                "paired": bool(wall.get("paired", False)),
                "isOuter": _is_outer(wall["position"], bounds, max(median_thickness, 0.5)),
                "method": (wall.get("recognition") or {}).get("method", "wall_layer"),
                "source": "auto",
                "start": {"x": _round(start[0]), "z": _round(start[1])},
                "end": {"x": _round(end[0]), "z": _round(end[1])},
            }
        )

    # Rebuild node coordinates from edge endpoints (shared node == shared point).
    node_points: dict[str, tuple[float, float]] = {}
    for edge in edges:
        node_points.setdefault(edge["from"], (edge["start"]["x"], edge["start"]["z"]))
        node_points.setdefault(edge["to"], (edge["end"]["x"], edge["end"]["z"]))

    degree: dict[str, int] = defaultdict(int)
    for edge in edges:
        degree[edge["from"]] += 1
        degree[edge["to"]] += 1

    # Drop isolated duplicates (edge where both endpoints ended on the same seat).
    edges = [edge for edge in edges if edge["from"] != edge["to"]]

    # Merge collinear edges splitting one wall run (keeps node count tidy).
    merged = True
    while merged:
        merged = False
        adjacency: dict[str, list[int]] = defaultdict(list)
        for edge_index, edge in enumerate(edges):
            adjacency[edge["from"]].append(edge_index)
            adjacency[edge["to"]].append(edge_index)
        for node_id, edge_indexes in adjacency.items():
            if len(edge_indexes) != 2:
                continue
            first, second = edge_indexes
            edge_a, edge_b = edges[first], edges[second]
            if abs(edge_a["thickness"] - edge_b["thickness"]) > 0.02:
                continue
            if abs(edge_a["height"] - edge_b["height"]) > 0.05:
                continue
            other_a = edge_a["to"] if edge_a["from"] == node_id else edge_a["from"]
            other_b = edge_b["to"] if edge_b["from"] == node_id else edge_b["from"]
            if other_a == other_b:
                continue
            point = node_points[node_id]
            far_a = node_points[other_a]
            far_b = node_points[other_b]
            if _edge_angle(
                math.atan2(point[1] - far_a[1], point[0] - far_a[0]),
                math.atan2(far_b[1] - point[1], far_b[0] - point[0]),
            ) > math.radians(2):
                continue
            new_edge = dict(edge_a)
            new_edge["from"] = other_a
            new_edge["to"] = other_b
            new_edge["start"] = {"x": far_a[0], "z": far_a[1]}
            new_edge["end"] = {"x": far_b[0], "z": far_b[1]}
            new_edge["height"] = _round((edge_a["height"] + edge_b["height"]) / 2)
            new_edge["confidence"] = min(edge_a["confidence"], edge_b["confidence"])
            new_edge["isOuter"] = edge_a["isOuter"] or edge_b["isOuter"]
            new_edge["id"] = edge_a["id"]
            edges = [
                edge for index, edge in enumerate(edges)
                if index not in (first, second)
            ] + [new_edge]
            merged = True
            break

    # Recompute nodes / degrees after merging.
    degree = defaultdict(int)
    node_points = {}
    for edge in edges:
        degree[edge["from"]] += 1
        degree[edge["to"]] += 1
        node_points.setdefault(edge["from"], (edge["start"]["x"], edge["start"]["z"]))
        node_points.setdefault(edge["to"], (edge["end"]["x"], edge["end"]["z"]))

    edges, node_points = _snap_nodes_to_edges(edges, node_points, tolerance)

    degree = defaultdict(int)
    for edge in edges:
        degree[edge["from"]] += 1
        degree[edge["to"]] += 1

    node_list = []
    for node_id, point in node_points.items():
        count = degree[node_id]
        kind = {1: "endpoint", 2: "corner", 3: "tee", 4: "cross"}.get(count, "junction")
        node_list.append({"id": node_id, "x": point[0], "z": point[1], "degree": count, "kind": kind})

    # Wall footprints (per edge) + merged polygons for clean 2D drawing.
    wall_elements: list[dict] = []
    footprint_shapes = []
    for edge in edges:
        line = LineString([
            (edge["start"]["x"], edge["start"]["z"]),
            (edge["end"]["x"], edge["end"]["z"]),
        ])
        footprint = line.buffer(max(edge["thickness"], 0.02) / 2.0, cap_style=2)
        footprint_shapes.append(footprint)
        wall_elements.append(
            {
                "id": edge["id"],
                "edgeId": edge["id"],
                "polygon": [{"x": _round(x), "z": _round(z)} for x, z in footprint.exterior.coords[:-1]],
                "thickness": edge["thickness"],
                "height": edge["height"],
                "isOuter": edge["isOuter"],
                "confidence": edge["confidence"],
                "method": edge.get("method", "wall_layer"),
                "source": "auto",
            }
        )
    try:
        merged_shape = unary_union(footprint_shapes)
        pending = [merged_shape] if isinstance(merged_shape, Polygon) else list(merged_shape.geoms)
        hole_free_polygons: list[Polygon] = []
        guard = 0
        while pending and guard < 512:
            guard += 1
            poly = pending.pop(0)
            if not isinstance(poly, Polygon) or poly.is_empty:
                continue
            if not poly.interiors:
                hole_free_polygons.append(poly)
                continue
            minx, minz, maxx, maxz = poly.bounds
            hole_cx, hole_cz = Polygon(poly.interiors[0]).centroid.coords[0]
            # Split across the hole centroid so every resulting polygon has no unrepresented interior holes.
            cutter = LineString([(minx - 1.0, hole_cz), (maxx + 1.0, hole_cz)])
            pieces = [g for g in split(poly, cutter).geoms if isinstance(g, Polygon)]
            if len(pieces) <= 1:
                cutter = LineString([(hole_cx, minz - 1.0), (hole_cx, maxz + 1.0)])
                pieces = [g for g in split(poly, cutter).geoms if isinstance(g, Polygon)]
            if len(pieces) > 1:
                pending.extend(pieces)
            else:
                hole_free_polygons.append(poly)

        wall_polygons = [
            [{"x": _round(x), "z": _round(z)} for x, z in polygon.exterior.coords[:-1]]
            for polygon in hole_free_polygons
        ]
    except Exception as exc:  # pragma: no cover - defensive
        warnings.append(f"墙体轮廓合并失败：{exc}")
        wall_polygons = []

    # Treat nearby wall ends as opening candidates only when their walls run
    # away from the gap and the path between the jambs is clear.
    incident: dict[str, list[int]] = defaultdict(list)
    for edge_index, edge in enumerate(edges):
        incident[edge["from"]].append(edge_index)
        incident[edge["to"]].append(edge_index)

    openings: list[dict] = []
    wall_interiors = [shape.buffer(-0.01) for shape in footprint_shapes]
    footprint_index = STRtree(wall_interiors)
    node_ids_sorted = sorted(node_points)
    for first_index, first_id in enumerate(node_ids_sorted):
        first_point = node_points[first_id]
        for second_id in node_ids_sorted[first_index + 1:]:
            second_point = node_points[second_id]
            gap = math.hypot(second_point[0] - first_point[0], second_point[1] - first_point[1])
            if not 0.3 <= gap <= 3.0:
                continue
            direction = (
                (second_point[0] - first_point[0]) / gap,
                (second_point[1] - first_point[1]) / gap,
            )
            if not (
                _faces(first_id, direction, gap, incident, edges, node_points)
                and _faces(second_id, (-direction[0], -direction[1]), gap, incident, edges, node_points)
            ):
                continue
            midpoint = (
                (first_point[0] + second_point[0]) / 2.0,
                (first_point[1] + second_point[1]) / 2.0,
            )
            gap_line = LineString([first_point, second_point])
            trim = min(0.12, gap * 0.15)
            interior = LineString([gap_line.interpolate(trim), gap_line.interpolate(gap - trim)])
            if any(
                wall_interiors[index].intersection(interior).length > 0.02
                for index in footprint_index.query(interior, predicate="intersects")
            ):
                continue
            if any(_opening_along_gap(window, gap_line, direction) for window in windows):
                continue
            matching_doors = [index for index, door in enumerate(doors, start=1) if _opening_along_gap(door, gap_line, direction)]
            openings.append(
                {
                    "id": f"OP{len(openings) + 1}",
                    "from": first_id,
                    "to": second_id,
                    "width": _round(gap),
                    "midpoint": {"x": _round(midpoint[0]), "z": _round(midpoint[1])},
                    "source": "auto",
                    "kind": "door" if len(matching_doors) == 1 else "gap",
                    "doorId": f"D{matching_doors[0]}" if len(matching_doors) == 1 else None,
                }
            )

    # Machine door pre-marks (no human edits yet).
    door_elements = [
        {
            "id": f"D{index + 1}",
            "x": _round(float(door["position"]["x"])),
            "z": _round(float(door["position"]["z"])),
            "width": _round(float(door["dimensions"]["width"])),
            "height": _round(float(door["dimensions"]["height"])),
            "rotationY": _round(float(door["rotationY"])),
            "isExit": bool(door.get("isExit", False)),
            "source": "auto",
            "detector": door.get("source", "unknown"),
            "doorMotion": door.get("doorMotion") or "unknown",
            "sourceHandle": door.get("sourceHandle"),
            "wallHandle": door.get("wallHandle"),
            "wallMatch": door.get("wallMatch"),
            "status": "auto",
        }
        for index, door in enumerate(doors)
    ]
    span_reach = max(
        20.0,
        float(bounds.get("maxX", 10.0)) - float(bounds.get("minX", 0.0)),
        float(bounds.get("maxZ", 10.0)) - float(bounds.get("minZ", 0.0)),
    ) + 2.0

    def _window_escape_meta(window: dict) -> tuple[bool, bool, str | None]:
        wx = float(window["position"]["x"])
        wz = float(window["position"]["z"])
        rot = float(window["rotationY"])
        nx, nz = math.sin(rot), math.cos(rot)
        width = float(window["dimensions"]["width"])
        sill = float(window.get("sillHeight", 0.9))

        # Cast rays outward along both normals; an exterior facade window has unobstructed view on >=1 side
        def _side_clear(sign: float) -> bool:
            ray = LineString([
                (wx + sign * nx * 0.45, wz + sign * nz * 0.45),
                (wx + sign * nx * span_reach, wz + sign * nz * span_reach),
            ])
            return not any(
                wall_interiors[idx].intersects(ray)
                for idx in footprint_index.query(ray, predicate="intersects")
            )

        is_exterior = _side_clear(1.0) or _side_clear(-1.0)
        if not is_exterior:
            return False, False, "室内隔断/采光窗，无法直通室外"
        if width < 1.1:
            return True, False, f"净宽不足 1.10m（当前 {width:.2f}m）"
        if sill > 1.25:
            return True, False, f"窗台过高（{sill:.2f}m > 1.25m）"
        return True, True, None

    window_elements = []
    for index, window in enumerate(windows):
        is_ext, eligible, reason = _window_escape_meta(window)
        window_elements.append(
            {
                "id": f"WIN{index + 1}",
                "x": _round(float(window["position"]["x"])),
                "z": _round(float(window["position"]["z"])),
                "width": _round(float(window["dimensions"]["width"])),
                "height": _round(float(window["dimensions"]["height"])),
                "sillHeight": _round(float(window.get("sillHeight", 0.9))),
                "rotationY": _round(float(window["rotationY"])),
                "isExterior": is_ext,
                "escapeEligible": eligible,
                "ineligibleReason": reason,
                "usableForEscape": False,
                "sourceHandle": window.get("sourceHandle"),
                "wallHandle": window.get("wallHandle"),
                "wallMatch": window.get("wallMatch"),
                "source": "auto",
                "status": "auto",
            }
        )

    elevator_elements = [
        {
            "id": f"EL{index + 1}",
            "x": _round(float(elevator["position"]["x"])),
            "z": _round(float(elevator["position"]["z"])),
            "width": _round(float(elevator["dimensions"]["width"])),
            "depth": _round(float(elevator["dimensions"]["depth"])),
            "height": _round(float(elevator["dimensions"]["height"])),
            "rotationY": _round(float(elevator["rotationY"])),
            "hasCrossSymbol": bool(elevator.get("hasCrossSymbol", True)),
            "hasCounterweight": bool(elevator.get("hasCounterweight", False)),
            "usableForFireEscape": False,
            "source": "auto",
            "status": "auto",
        }
        for index, elevator in enumerate(elevators)
    ]
    stair_elements = [
        {
            "id": f"ST{index + 1}",
            "x": _round(float(stair["position"]["x"])),
            "z": _round(float(stair["position"]["z"])),
            "width": _round(float(stair["dimensions"]["width"])),
            "depth": _round(float(stair["dimensions"]["depth"])),
            "height": _round(float(stair["dimensions"]["height"])),
            "rotationY": _round(float(stair["rotationY"])),
            "flights": int(stair.get("flights", 2)),
            "stepsFirst": int(stair.get("stepsFirst", 9)),
            "stepsSecond": int(stair.get("stepsSecond", 9)),
            "landingDepth": _round(float(stair.get("landingDepth", 1.2))),
            "treadDepth": _round(float(stair.get("treadDepth", 0.27))),
            "wellGap": _round(float(stair.get("wellGap", 0.06))),
            "usableForFireEscape": True,
            "source": stair.get("source", "auto"),
            "status": "auto",
        }
        for index, stair in enumerate(stairs)
    ]
    # Connectivity diagnostics: openings count as passable links between wall ends.
    opening_nodes = {node for opening in openings for node in (opening["from"], opening["to"])}
    components = _count_components(edges, openings)
    if components > 1:
        warnings.append(f"墙体图存在 {components} 个连通分量，可能有未吸附的断点")
    dangling = [
        edge["id"]
        for edge in edges
        if degree[edge["from"]] == 1
        and degree[edge["to"]] == 1
        and edge["from"] not in opening_nodes
        and edge["to"] not in opening_nodes
    ]
    if dangling:
        warnings.append(f"存在 {len(dangling)} 段悬空墙段（两端都未连接，可能是噪声或断点）")

    room_elements = [
        {
            "id": room.get("id"),
            "label": room.get("label", "房间"),
            "area": room.get("area", 0),
            "polygon": room.get("polygon", []),
            "centroid": room.get("centroid", {}),
            "doorIds": [],
        }
        for room in rooms
    ]
    _classify_doors_and_rooms(
        door_elements,
        room_elements,
        stair_elements,
        elevator_elements,
        footprint_shapes,
        wall_interiors,
        footprint_index,
    )
    role_counts = defaultdict(int)
    for door in door_elements:
        role_counts[door["doorRole"]] += 1

    return {
        "schema": PLAN_SCHEMA,
        "unit": "meter",
        "bounds": bounds,
        "tolerance": _round(tolerance),
        "walls": wall_elements,
        "wallPolygons": wall_polygons,
        "doors": door_elements,
        "windows": window_elements,
        "elevators": elevator_elements,
        "stairs": stair_elements,
        "rooms": room_elements,
        "graph": {
            "nodes": node_list,
            "edges": edges,
            "openings": openings,
            "stats": {
                "wallCount": len(edges),
                "nodeCount": len(node_list),
                "openingCount": len(openings),
                "components": components,
                "stairExitCount": role_counts["stair_exit"],
                "roomDoorCount": role_counts["room_door"],
                "buildingExitCount": role_counts["building_exit"],
                "elevatorDoorCount": role_counts["elevator_door"],
                "passageDoorCount": role_counts["passage"],
                "reviewedDoorCount": 0,
            },
        },
        "warnings": warnings,
    }


def _box_polygon(x: float, z: float, width: float, depth: float, rotation_y: float) -> Polygon:
    ux, uz = math.cos(rotation_y), -math.sin(rotation_y)
    nx, nz = math.sin(rotation_y), math.cos(rotation_y)
    hw, hd = width / 2.0, depth / 2.0
    return Polygon([
        (x - ux * hw - nx * hd, z - uz * hw - nz * hd),
        (x + ux * hw - nx * hd, z + uz * hw - nz * hd),
        (x + ux * hw + nx * hd, z + uz * hw + nz * hd),
        (x - ux * hw + nx * hd, z - uz * hw + nz * hd),
    ])


def _filled_envelope(shapes: list) -> Polygon | None:
    if not shapes:
        return None
    try:
        # Bridge door/window gaps up to ~2.8 m so the outer building perimeter closes cleanly.
        merged = unary_union([shape.buffer(1.4) for shape in shapes]).buffer(-1.4)
    except Exception:
        return None
    polys = [merged] if isinstance(merged, Polygon) else [g for g in getattr(merged, "geoms", []) if isinstance(g, Polygon)]
    filled = [Polygon(p.exterior.coords) for p in polys if p.is_valid and len(p.exterior.coords) >= 4]
    if not filled:
        return None
    return unary_union(filled)


def _line_clear_of_walls(a: Point, b: Point, wall_interiors: list, footprint_index: STRtree) -> bool:
    sight = LineString([(a.x, a.y), (b.x, b.y)])
    if sight.length <= 1e-6:
        return True
    for index in footprint_index.query(sight, predicate="intersects"):
        if wall_interiors[index].intersection(sight).length > 0.04:
            return False
    return True


def _classify_doors_and_rooms(
    doors: list[dict],
    rooms: list[dict],
    stairs: list[dict],
    elevators: list[dict],
    footprint_shapes: list,
    wall_interiors: list,
    footprint_index: STRtree,
) -> None:
    """Classify each door (stair_exit / room_door / building_exit / elevator_door / passage) and link rooms."""
    room_shapes: list[tuple[dict, Polygon]] = []
    for room in rooms:
        coords = [(float(pt["x"]), float(pt["z"])) for pt in room.get("polygon") or []]
        if len(coords) >= 3:
            poly = Polygon(coords)
            if poly.is_valid and not poly.is_empty:
                room_shapes.append((room, poly))

    stair_shapes: list[tuple[dict, Polygon, Point]] = []
    for stair in stairs:
        poly = _box_polygon(stair["x"], stair["z"], stair["width"], stair["depth"], stair["rotationY"])
        # Entrance side of a staircase is local +Z (where flights begin).
        nx, nz = math.sin(stair["rotationY"]), math.cos(stair["rotationY"])
        entrance = Point(stair["x"] + nx * (stair["depth"] * 0.45), stair["z"] + nz * (stair["depth"] * 0.45))
        stair_shapes.append((stair, poly, entrance))

    elevator_shapes: list[tuple[dict, Polygon, tuple[float, float]]] = []
    for elevator in elevators:
        poly = _box_polygon(elevator["x"], elevator["z"], elevator["width"], elevator["depth"], elevator["rotationY"])
        ux, uz = math.cos(elevator["rotationY"]), -math.sin(elevator["rotationY"])
        elevator_shapes.append((elevator, poly, (ux, uz)))

    envelope = _filled_envelope([*footprint_shapes, *(poly for _, poly in room_shapes), *(poly for _, poly, _ in stair_shapes)])
    stair_room_ids = {
        room["id"]
        for room, poly in room_shapes
        if "楼梯" in str(room.get("label", "")) or "stair" in str(room.get("label", "")).lower()
        or (float(room.get("area") or 0) <= 25.0 and any(poly.buffer(0.25).contains(Point(st["x"], st["z"])) for st in stairs))
    }

    for door in doors:
        dx, dz = float(door["x"]), float(door["z"])
        rot = float(door["rotationY"])
        ux, uz = math.cos(rot), -math.sin(rot)
        nx, nz = math.sin(rot), math.cos(rot)
        door_pt = Point(dx, dz)
        probe_a = Point(dx + nx * 0.45, dz + nz * 0.45)
        probe_b = Point(dx - nx * 0.45, dz - nz * 0.45)

        connected: list[dict] = []
        for room, poly in room_shapes:
            padded = poly.buffer(0.2)
            if padded.contains(probe_a) or padded.contains(probe_b):
                connected.append(room)
        connected.sort(key=lambda item: float(item.get("area") or 1e9))
        connected_ids = [room["id"] for room in connected if room.get("id") is not None]
        primary_room_id = connected_ids[0] if connected_ids else None
        for room in connected:
            room.setdefault("doorIds", []).append(door["id"])

        role = "passage"
        stair_id = None
        elevator_id = None
        is_exit = bool(door.get("isExit", False))

        # 1) Elevator doors (must NOT be treated as fire exits).
        for el, el_poly, (el_ux, el_uz) in elevator_shapes:
            if door_pt.distance(el_poly) <= 0.75 and abs(ux * el_ux + uz * el_uz) >= 0.85:
                role = "elevator_door"
                elevator_id = el["id"]
                is_exit = False
                break

        # 2) Stairwell exits (direct stair enclosure doors or clear-line-of-sight stair vestibule doors).
        if role == "passage" and stair_shapes:
            for st, st_poly, st_entrance in stair_shapes:
                padded_stair = st_poly.buffer(0.55)
                if padded_stair.contains(probe_a) or padded_stair.contains(probe_b):
                    role = "stair_exit"
                    stair_id = st["id"]
                    is_exit = True
                    break
                if any(rid in stair_room_ids for rid in connected_ids):
                    role = "stair_exit"
                    stair_id = st["id"]
                    is_exit = True
                    break
                if door_pt.distance(st_poly) <= 1.45 and (
                    _line_clear_of_walls(probe_a, st_entrance, wall_interiors, footprint_index)
                    or _line_clear_of_walls(probe_b, st_entrance, wall_interiors, footprint_index)
                ):
                    role = "stair_exit"
                    stair_id = st["id"]
                    is_exit = True
                    break

        # 3) Exterior building exits.
        if role == "passage" and envelope is not None:
            env_pad = envelope.buffer(0.25)
            in_a, in_b = env_pad.contains(probe_a), env_pad.contains(probe_b)
            if in_a != in_b:
                role = "building_exit"
                is_exit = True

        # 4) Room doors (connected to a closed room polygon, or interior partition door inside envelope).
        if role == "passage" and (connected_ids or (envelope is not None and envelope.buffer(0.25).contains(door_pt))):
            role = "room_door"

        door["doorRole"] = role
        door["autoRole"] = role
        door["connectedRoomIds"] = connected_ids
        door["primaryRoomId"] = primary_room_id
        door["stairId"] = stair_id
        door["elevatorId"] = elevator_id
        door["isExit"] = is_exit


def _faces(
    node_id: str,
    direction: tuple[float, float],
    gap: float,
    incident: dict[str, list[int]],
    edges: list[dict],
    node_points: dict[str, tuple[float, float]],
) -> bool:
    """True when a wall ends facing the gap on the same alignment."""
    point = node_points[node_id]
    for edge_index in incident.get(node_id, []):
        edge = edges[edge_index]
        other_id = edge["to"] if edge["from"] == node_id else edge["from"]
        other = node_points[other_id]
        length = math.hypot(other[0] - point[0], other[1] - point[1])
        if length <= 1e-6:
            continue
        ux, uz = (other[0] - point[0]) / length, (other[1] - point[1]) / length
        dot = ux * direction[0] + uz * direction[1]
        offset = abs(ux * direction[1] - uz * direction[0]) * gap
        if dot <= -0.99 and offset <= 0.12:
            return True
    return False


def _opening_along_gap(opening: dict, gap_line: LineString, direction: tuple[float, float]) -> bool:
    position = opening["position"]
    width = float(opening["dimensions"]["width"])
    angle = float(opening["rotationY"])
    alignment = abs(math.cos(angle) * direction[0] + math.sin(angle) * direction[1])
    return (
        alignment >= 0.99
        and abs(gap_line.length - width) <= max(0.2, width * 0.2)
        and gap_line.interpolate(0.5, normalized=True).distance(Point(position["x"], position["z"])) <= 0.18
    )


def _count_components(edges: list[dict], openings: list[dict] | None = None) -> int:
    if not edges:
        return 0
    groups = _DisjointSet()
    for edge in edges:
        groups.union(edge["from"], edge["to"])
    for opening in openings or []:
        groups.union(opening["from"], opening["to"])
    return len({groups.find(edge["from"]) for edge in edges})
