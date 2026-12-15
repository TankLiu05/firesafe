import math
from copy import deepcopy
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from database import get_db
from models import (
    BuildingPlan,
    PlanCombustible,
    PlanDoor,
    PlanRoom,
    PlanVerticalFacility,
    PlanWall,
    PlanWindow,
)
from routers.buildings import _get_building_or_404
from schemas import (
    BuildingExitsResponse,
    BuildingPlanRead,
    CombustibleZoneRead,
    DoorMaterial,
    DoorReviewStatus,
    DoorRole,
    EscapableWindowRead,
    EvacuationStairRead,
    ExitTargetRead,
    ForbiddenElevatorRead,
    PlanDoorPatch,
    PlanDoorRead,
    PlanSyncRequest,
    PlanWallPatch,
    PlanWallRead,
    RoomOriginRead,
    WallGeometryRead,
    WallMaterial,
    WallReviewStatus,
)

router = APIRouter(prefix="/buildings/{building_id}", tags=["building-plans"])

VALID_DOOR_ROLES: set[str] = {
    "stair_exit",
    "room_door",
    "building_exit",
    "elevator_door",
    "passage",
}
VALID_REVIEW_STATUSES: set[str] = {"auto", "confirmed", "modified", "disabled"}
VALID_DOOR_MATERIALS: set[str] = {"wood", "fire_door"}
VALID_COMBUSTIBLE_TAGS: set[str] = {
    "sofa_bed",
    "wood_cabinet",
    "elec_rack",
    "storage_pile",
    "kitchen_hazard",
    "non_combustible",
}


VALID_WALL_MATERIALS: set[str] = {"masonry", "fire_wall", "partition"}


def _build_wall_polygon(sx: float, sz: float, ex: float, ez: float, thickness: float) -> list[dict[str, float]]:
    dx = ex - sx
    dz = ez - sz
    length = math.hypot(dx, dz) or 1e-6
    nx = (-dz / length) * (thickness / 2.0)
    nz = (dx / length) * (thickness / 2.0)
    return [
        {"x": round(sx + nx, 4), "z": round(sz + nz, 4)},
        {"x": round(ex + nx, 4), "z": round(ez + nz, 4)},
        {"x": round(ex - nx, 4), "z": round(ez - nz, 4)},
        {"x": round(sx - nx, 4), "z": round(sz - nz, 4)},
    ]


def _extract_wall_endpoints(wall: dict[str, Any], edge_map: dict[str, dict[str, Any]]) -> tuple[float, float, float, float]:
    s = wall.get("start")
    e = wall.get("end")
    if isinstance(s, dict) and isinstance(e, dict) and "x" in s and "x" in e:
        return _safe_float(s["x"]), _safe_float(s["z"]), _safe_float(e["x"]), _safe_float(e["z"])
    edge = edge_map.get(str(wall.get("edgeId") or wall.get("id") or ""))
    if edge:
        es = edge.get("start") or {}
        ee = edge.get("end") or {}
        return _safe_float(es.get("x")), _safe_float(es.get("z")), _safe_float(ee.get("x")), _safe_float(ee.get("z"))
    poly = list(wall.get("polygon") or [])
    if len(poly) >= 4:
        p0, p1, p2, p3 = poly[0], poly[1], poly[2], poly[3]
        d01 = math.hypot(_safe_float(p1.get("x")) - _safe_float(p0.get("x")), _safe_float(p1.get("z")) - _safe_float(p0.get("z")))
        d12 = math.hypot(_safe_float(p2.get("x")) - _safe_float(p1.get("x")), _safe_float(p2.get("z")) - _safe_float(p1.get("z")))
        if d01 >= d12:
            return (
                (_safe_float(p0.get("x")) + _safe_float(p3.get("x"))) / 2.0,
                (_safe_float(p0.get("z")) + _safe_float(p3.get("z"))) / 2.0,
                (_safe_float(p1.get("x")) + _safe_float(p2.get("x"))) / 2.0,
                (_safe_float(p1.get("z")) + _safe_float(p2.get("z"))) / 2.0,
            )
        return (
            (_safe_float(p0.get("x")) + _safe_float(p1.get("x"))) / 2.0,
            (_safe_float(p0.get("z")) + _safe_float(p1.get("z"))) / 2.0,
            (_safe_float(p2.get("x")) + _safe_float(p3.get("x"))) / 2.0,
            (_safe_float(p2.get("z")) + _safe_float(p3.get("z"))) / 2.0,
        )
    return 0.0, 0.0, 0.0, 0.0


def _default_door_material(door_role: str) -> DoorMaterial:
    return "fire_door" if door_role in ("stair_exit", "building_exit") else "wood"


def _default_fire_rating(material: str) -> float:
    return 50.0 if material == "fire_door" else 14.0


def _normalize_door_material(value: Any, door_role: str) -> DoorMaterial:
    text = str(value or "").strip()
    if text in VALID_DOOR_MATERIALS:
        return text  # type: ignore[return-value]
    return _default_door_material(door_role)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int | None = None) -> int | None:
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _normalize_role(value: Any, default: DoorRole = "room_door") -> DoorRole:
    text = str(value or default)
    if text in VALID_DOOR_ROLES:
        return text  # type: ignore[return-value]
    return default


def _normalize_status(value: Any, default: DoorReviewStatus = "auto") -> DoorReviewStatus:
    text = str(value or default)
    if text in VALID_REVIEW_STATUSES:
        return text  # type: ignore[return-value]
    return default


def _get_plan_or_404(db: Session, building_id: int, floor_index: int) -> BuildingPlan:
    _get_building_or_404(db, building_id)
    stmt = (
        select(BuildingPlan)
        .where(
            BuildingPlan.building_id == building_id,
            BuildingPlan.floor_index == floor_index,
        )
        .options(
            selectinload(BuildingPlan.rooms),
            selectinload(BuildingPlan.doors),
            selectinload(BuildingPlan.vertical_facilities),
            selectinload(BuildingPlan.windows),
            selectinload(BuildingPlan.combustibles),
            selectinload(BuildingPlan.walls),
        )
    )
    plan_row = db.scalars(stmt).first()
    if plan_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到建筑 #{building_id} 第 {floor_index} 层的二维平面图记录",
        )
    return plan_row


def _to_plan_read(plan_row: BuildingPlan) -> BuildingPlanRead:
    rooms = sorted(plan_row.rooms, key=lambda item: item.room_code)
    doors = sorted(plan_row.doors, key=lambda item: item.door_code)
    verticals = sorted(plan_row.vertical_facilities, key=lambda item: (item.kind, item.facility_code))
    windows = sorted(plan_row.windows, key=lambda item: item.window_code)
    combustibles = sorted(plan_row.combustibles, key=lambda item: item.zone_code)
    plan_walls = sorted(plan_row.walls, key=lambda item: item.wall_code)
    return BuildingPlanRead(
        id=plan_row.id,
        building_id=plan_row.building_id,
        floor_index=plan_row.floor_index,
        floor_name=plan_row.floor_name,
        schema_version=plan_row.schema_version,
        scale_to_meters=plan_row.scale_to_meters,
        bounds_json=plan_row.bounds_json,
        wall_count=plan_row.wall_count,
        room_count=plan_row.room_count,
        door_count=plan_row.door_count,
        exit_count=plan_row.exit_count,
        stair_count=plan_row.stair_count,
        elevator_count=plan_row.elevator_count,
        window_count=plan_row.window_count,
        escapable_window_count=plan_row.escapable_window_count,
        combustible_count=plan_row.combustible_count,
        reviewed_door_count=plan_row.reviewed_door_count,
        reviewed_wall_count=plan_row.reviewed_wall_count,
        plan=plan_row.plan_payload_json,
        rooms=rooms,
        doors=doors,
        vertical_facilities=verticals,
        windows=windows,
        combustibles=combustibles,
        walls=plan_walls,
        created_at=plan_row.created_at,
        updated_at=plan_row.updated_at,
    )


def _sync_plan_payload_stats(plan_row: BuildingPlan) -> None:
    doors = plan_row.doors
    windows = plan_row.windows
    combustibles = plan_row.combustibles
    plan_walls = plan_row.walls
    plan_row.door_count = len(doors)
    plan_row.exit_count = sum(1 for d in doors if d.is_exit)
    plan_row.reviewed_door_count = sum(1 for d in doors if d.status != "auto")
    plan_row.window_count = len(windows)
    plan_row.escapable_window_count = sum(1 for w in windows if w.usable_for_escape)
    plan_row.combustible_count = len(combustibles)
    if plan_walls:
        plan_row.wall_count = sum(1 for w in plan_walls if w.status != "disabled")
        plan_row.reviewed_wall_count = sum(1 for w in plan_walls if w.status != "auto" or w.source == "manual")

    payload = deepcopy(plan_row.plan_payload_json or {})
    graph = dict(payload.get("graph") or {})
    stats = dict(graph.get("stats") or {})
    stats["wallCount"] = plan_row.wall_count
    stats["stairExitCount"] = sum(1 for d in doors if d.door_role == "stair_exit")
    stats["roomDoorCount"] = sum(1 for d in doors if d.door_role == "room_door")
    stats["buildingExitCount"] = sum(1 for d in doors if d.door_role == "building_exit")
    stats["elevatorDoorCount"] = sum(1 for d in doors if d.door_role == "elevator_door")
    stats["passageDoorCount"] = sum(1 for d in doors if d.door_role == "passage")
    stats["reviewedDoorCount"] = plan_row.reviewed_door_count
    stats["reviewedWallCount"] = plan_row.reviewed_wall_count
    stats["escapableWindowCount"] = plan_row.escapable_window_count
    stats["combustibleCount"] = plan_row.combustible_count
    graph["stats"] = stats
    payload["graph"] = graph
    plan_row.plan_payload_json = payload


@router.put("/plan", response_model=BuildingPlanRead)
def upsert_building_plan(
    building_id: int,
    payload: PlanSyncRequest,
    db: Session = Depends(get_db),
) -> BuildingPlanRead:
    _get_building_or_404(db, building_id)

    plan_data = deepcopy(payload.plan)
    walls = list(plan_data.get("walls") or [])
    rooms = list(plan_data.get("rooms") or [])
    doors = list(plan_data.get("doors") or [])
    stairs = list(plan_data.get("stairs") or [])
    elevators = list(plan_data.get("elevators") or [])
    windows = list(plan_data.get("windows") or [])
    combustibles = list(plan_data.get("combustibles") or [])
    bounds = dict(plan_data.get("bounds") or {"minX": 0.0, "maxX": 0.0, "minZ": 0.0, "maxZ": 0.0})
    schema_version = str(plan_data.get("schema") or "firesafe-plan@1")[:64]

    stmt = (
        select(BuildingPlan)
        .where(
            BuildingPlan.building_id == building_id,
            BuildingPlan.floor_index == payload.floor_index,
        )
        .options(
            selectinload(BuildingPlan.rooms),
            selectinload(BuildingPlan.doors),
            selectinload(BuildingPlan.vertical_facilities),
            selectinload(BuildingPlan.windows),
            selectinload(BuildingPlan.combustibles),
            selectinload(BuildingPlan.walls),
        )
    )
    plan_row = db.scalars(stmt).first()
    if plan_row is None:
        plan_row = BuildingPlan(
            building_id=building_id,
            floor_index=payload.floor_index,
            floor_name=payload.floor_name,
            schema_version=schema_version,
            scale_to_meters=payload.scale_to_meters,
            bounds_json=bounds,
            plan_payload_json=plan_data,
        )
        db.add(plan_row)
    else:
        plan_row.floor_name = payload.floor_name
        plan_row.schema_version = schema_version
        plan_row.scale_to_meters = payload.scale_to_meters
        plan_row.bounds_json = bounds
        plan_row.plan_payload_json = plan_data
        plan_row.rooms.clear()
        plan_row.doors.clear()
        plan_row.vertical_facilities.clear()
        plan_row.windows.clear()
        plan_row.combustibles.clear()
        plan_row.walls.clear()
        db.flush()

    seen_room_codes: set[int] = set()
    for index, room in enumerate(rooms, start=1):
        room_code = _safe_int(room.get("id"), index)
        assert room_code is not None
        while room_code in seen_room_codes:
            room_code += 1
        seen_room_codes.add(room_code)
        centroid = room.get("centroid") or {}
        plan_row.rooms.append(
            PlanRoom(
                room_code=room_code,
                label=str(room.get("label") or f"房间 {room_code}")[:128],
                area=_safe_float(room.get("area"), 0.0),
                centroid_x=_safe_float(centroid.get("x"), 0.0),
                centroid_z=_safe_float(centroid.get("z"), 0.0),
                polygon_json=list(room.get("polygon") or []),
                door_ids_json=[str(d) for d in (room.get("doorIds") or [])],
            )
        )

    seen_door_codes: set[str] = set()
    for index, door in enumerate(doors, start=1):
        door_code = str(door.get("id") or f"D{index}")[:32]
        if door_code in seen_door_codes:
            door_code = f"{door_code}_{index}"[:32]
        seen_door_codes.add(door_code)

        door_role = _normalize_role(door.get("doorRole"), "room_door")
        auto_role = _normalize_role(door.get("autoRole"), door_role)
        status_val = _normalize_status(door.get("status"), "auto")
        door_material = _normalize_door_material(door.get("doorMaterial"), door_role)
        raw_fire_rating = _safe_float(door.get("fireRatingSeconds"), 0.0)
        fire_rating = raw_fire_rating if raw_fire_rating >= 1.0 else _default_fire_rating(door_material)
        is_disabled = bool(door.get("disabled", False)) or status_val == "disabled"
        is_exit = False if (is_disabled or door_role == "elevator_door") else bool(
            door.get("isExit", door_role in ("stair_exit", "building_exit"))
        )
        connected_rooms = [
            int(rid) for rid in (door.get("connectedRoomIds") or []) if _safe_int(rid) is not None
        ]
        review_note = door.get("reviewNote")
        plan_row.doors.append(
            PlanDoor(
                door_code=door_code,
                x=_safe_float(door.get("x"), 0.0),
                z=_safe_float(door.get("z"), 0.0),
                width=max(0.2, _safe_float(door.get("width"), 0.9)),
                height=max(1.5, _safe_float(door.get("height"), 2.1)),
                rotation_y=_safe_float(door.get("rotationY"), 0.0),
                door_role=door_role,
                auto_role=auto_role,
                is_exit=is_exit,
                usable_for_evacuation=(not is_disabled and door_role != "elevator_door"),
                door_motion=str(door.get("doorMotion") or "unknown")[:24],
                door_material=door_material,
                fire_rating_seconds=fire_rating,
                status=("disabled" if is_disabled else status_val),
                primary_room_code=_safe_int(door.get("primaryRoomId")),
                connected_room_codes_json=connected_rooms,
                stair_code=(str(door.get("stairId"))[:32] if door.get("stairId") else None),
                elevator_code=(str(door.get("elevatorId"))[:32] if door.get("elevatorId") else None),
                review_note=(str(review_note)[:255] if review_note else None),
                source_handle=(str(door.get("sourceHandle"))[:64] if door.get("sourceHandle") else None),
                wall_handle=(str(door.get("wallHandle"))[:64] if door.get("wallHandle") else None),
                wall_match=(str(door.get("wallMatch"))[:64] if door.get("wallMatch") else None),
            )
        )

    seen_vertical_codes: set[str] = set()
    for index, stair in enumerate(stairs, start=1):
        code = str(stair.get("id") or f"S{index}")[:32]
        if code in seen_vertical_codes:
            code = f"S{index}_{code}"[:32]
        seen_vertical_codes.add(code)
        attributes = {
            key: value
            for key, value in stair.items()
            if key not in {"id", "x", "z", "width", "depth", "height", "rotationY", "usableForFireEscape"}
        }
        plan_row.vertical_facilities.append(
            PlanVerticalFacility(
                facility_code=code,
                kind="stair",
                x=_safe_float(stair.get("x"), 0.0),
                z=_safe_float(stair.get("z"), 0.0),
                width=max(0.4, _safe_float(stair.get("width"), 2.4)),
                depth=max(0.4, _safe_float(stair.get("depth"), 4.2)),
                height=max(2.0, _safe_float(stair.get("height"), 3.0)),
                rotation_y=_safe_float(stair.get("rotationY"), 0.0),
                usable_for_fire_escape=bool(stair.get("usableForFireEscape", True)),
                attributes_json=attributes,
            )
        )

    for index, elevator in enumerate(elevators, start=1):
        code = str(elevator.get("id") or f"E{index}")[:32]
        if code in seen_vertical_codes:
            code = f"E{index}_{code}"[:32]
        seen_vertical_codes.add(code)
        attributes = {
            key: value
            for key, value in elevator.items()
            if key not in {"id", "x", "z", "width", "depth", "height", "rotationY", "usableForFireEscape"}
        }
        plan_row.vertical_facilities.append(
            PlanVerticalFacility(
                facility_code=code,
                kind="elevator",
                x=_safe_float(elevator.get("x"), 0.0),
                z=_safe_float(elevator.get("z"), 0.0),
                width=max(0.4, _safe_float(elevator.get("width"), 1.6)),
                depth=max(0.4, _safe_float(elevator.get("depth"), 1.6)),
                height=max(2.0, _safe_float(elevator.get("height"), 3.0)),
                rotation_y=_safe_float(elevator.get("rotationY"), 0.0),
                usable_for_fire_escape=False,
                attributes_json=attributes,
            )
        )

    seen_window_codes: set[str] = set()
    for index, win in enumerate(windows, start=1):
        code = str(win.get("id") or f"WIN{index}")[:32]
        if code in seen_window_codes:
            code = f"{code}_{index}"[:32]
        seen_window_codes.add(code)
        w_width = max(0.2, _safe_float(win.get("width"), 1.2))
        w_height = max(0.3, _safe_float(win.get("height"), 1.5))
        sill_h = max(0.0, _safe_float(win.get("sillHeight"), 0.9))
        requested_escape = bool(win.get("usableForEscape", win.get("escapable", False)))
        is_exterior = bool(win["isExterior"]) if "isExterior" in win else requested_escape
        if "escapeEligible" in win:
            escape_eligible = bool(win["escapeEligible"])
        else:
            escape_eligible = bool(is_exterior and w_width >= 1.1 and sill_h <= 1.25 and payload.floor_index <= 2)
        usable_for_escape = bool(requested_escape and escape_eligible)
        ineligible_reason = win.get("ineligibleReason")
        plan_row.windows.append(
            PlanWindow(
                window_code=code,
                x=_safe_float(win.get("x"), 0.0),
                z=_safe_float(win.get("z"), 0.0),
                width=w_width,
                height=w_height,
                sill_height=sill_h,
                rotation_y=_safe_float(win.get("rotationY"), 0.0),
                is_exterior=is_exterior,
                escape_eligible=escape_eligible,
                ineligible_reason=(str(ineligible_reason)[:160] if ineligible_reason else None),
                usable_for_escape=usable_for_escape,
                status=str(win.get("status") or ("confirmed" if usable_for_escape else "auto"))[:24],
            )
        )

    seen_zone_codes: set[str] = set()
    for index, zone in enumerate(combustibles, start=1):
        code = str(zone.get("id") or f"C{index}")[:48]
        if code in seen_zone_codes:
            code = f"{code}_{index}"[:48]
        seen_zone_codes.add(code)
        raw_tag = str(zone.get("tag") or "sofa_bed").strip()
        tag = raw_tag if raw_tag in VALID_COMBUSTIBLE_TAGS else "sofa_bed"
        plan_row.combustibles.append(
            PlanCombustible(
                zone_code=code,
                tag=tag,
                label=str(zone.get("label") or tag)[:128],
                x=_safe_float(zone.get("x"), 0.0),
                z=_safe_float(zone.get("z"), 0.0),
                width=max(0.2, _safe_float(zone.get("width"), 1.0)),
                depth=max(0.2, _safe_float(zone.get("depth"), 1.0)),
                is_obstacle=bool(zone.get("isObstacle", tag != "non_combustible")),
                fire_boost=max(0.1, _safe_float(zone.get("fireBoost"), 1.45)),
                smoke_boost=max(0.1, _safe_float(zone.get("smokeBoost"), 1.35)),
                room_code=_safe_int(zone.get("roomId")),
                source=str(zone.get("source") or "manual_box")[:24],
            )
        )

    edge_map = {
        str(edge.get("id")): edge
        for edge in list((plan_data.get("graph") or {}).get("edges") or [])
        if edge.get("id") is not None
    }
    seen_wall_codes: set[str] = set()
    for index, wall in enumerate(walls, start=1):
        wcode = str(wall.get("id") or f"W{index}")[:48]
        if wcode in seen_wall_codes:
            wcode = f"{wcode}_{index}"[:48]
        seen_wall_codes.add(wcode)
        sx, sz, ex, ez = _extract_wall_endpoints(wall, edge_map)
        thickness = max(0.05, _safe_float(wall.get("thickness"), 0.2))
        height = max(1.5, _safe_float(wall.get("height"), 3.0))
        is_disabled = bool(wall.get("disabled", False)) or wall.get("status") == "disabled"
        raw_status = str(wall.get("status") or ("disabled" if is_disabled else "auto"))
        wstatus = raw_status if raw_status in VALID_REVIEW_STATUSES else "auto"
        raw_mat = str(wall.get("wallMaterial") or "masonry")
        wmat = raw_mat if raw_mat in VALID_WALL_MATERIALS else "masonry"
        poly = list(wall.get("polygon") or []) or _build_wall_polygon(sx, sz, ex, ez, thickness)
        note = wall.get("reviewNote")
        plan_row.walls.append(
            PlanWall(
                wall_code=wcode,
                start_x=sx,
                start_z=sz,
                end_x=ex,
                end_z=ez,
                thickness=thickness,
                height=height,
                is_outer=bool(wall.get("isOuter", False)),
                wall_material=wmat,
                confidence=_safe_float(wall.get("confidence"), 1.0),
                method=str(wall.get("method") or "wall_layer")[:32],
                source=str(wall.get("source") or "auto")[:24],
                status=("disabled" if is_disabled else wstatus),
                polygon_json=poly,
                review_note=(str(note)[:255] if note else None),
            )
        )

    plan_row.wall_count = sum(1 for w in plan_row.walls if w.status != "disabled") if plan_row.walls else len(walls)
    plan_row.room_count = len(plan_row.rooms)
    plan_row.stair_count = len(stairs)
    plan_row.elevator_count = len(elevators)
    _sync_plan_payload_stats(plan_row)

    db.commit()
    db.refresh(plan_row)
    return _to_plan_read(plan_row)


@router.get("/plan", response_model=BuildingPlanRead)
def get_building_plan(
    building_id: int,
    floor_index: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> BuildingPlanRead:
    plan_row = _get_plan_or_404(db, building_id, floor_index)
    return _to_plan_read(plan_row)


@router.patch("/plan/doors/{door_code}", response_model=PlanDoorRead)
def patch_plan_door(
    building_id: int,
    door_code: str,
    payload: PlanDoorPatch,
    floor_index: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> PlanDoorRead:
    plan_row = _get_plan_or_404(db, building_id, floor_index)
    door_row = next((d for d in plan_row.doors if d.door_code == door_code), None)
    if door_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"建筑 #{building_id} 第 {floor_index} 层未找到门节点 {door_code}",
        )

    if payload.doorRole is not None:
        door_row.door_role = payload.doorRole
        door_row.usable_for_evacuation = payload.doorRole != "elevator_door"
        if payload.isExit is None:
            door_row.is_exit = payload.doorRole in ("stair_exit", "building_exit")
        if payload.doorRole == "elevator_door":
            door_row.is_exit = False
    if payload.isExit is not None and door_row.door_role != "elevator_door":
        door_row.is_exit = payload.isExit
    if payload.doorMaterial is not None:
        door_row.door_material = payload.doorMaterial
        if payload.fireRatingSeconds is None:
            door_row.fire_rating_seconds = _default_fire_rating(payload.doorMaterial)
    if payload.fireRatingSeconds is not None:
        door_row.fire_rating_seconds = float(payload.fireRatingSeconds)
    if payload.reviewNote is not None:
        cleaned_note = payload.reviewNote.strip()
        door_row.review_note = cleaned_note[:255] if cleaned_note else None

    if payload.disabled is True or payload.status == "disabled":
        door_row.status = "disabled"
        door_row.is_exit = False
        door_row.usable_for_evacuation = False
    elif payload.disabled is False:
        door_row.usable_for_evacuation = door_row.door_role != "elevator_door"
        door_row.status = payload.status or ("modified" if door_row.door_role != door_row.auto_role else "confirmed")
    elif payload.status is not None:
        door_row.status = payload.status
        door_row.usable_for_evacuation = door_row.door_role != "elevator_door"
    elif payload.doorRole is not None or payload.isExit is not None or payload.reviewNote is not None or payload.doorMaterial is not None or payload.fireRatingSeconds is not None:
        door_row.status = "modified" if door_row.door_role != door_row.auto_role else "confirmed"

    # Keep serialized JSON snapshot in sync with relational door row
    plan_payload = deepcopy(plan_row.plan_payload_json or {})
    updated_doors = []
    for item in list(plan_payload.get("doors") or []):
        if str(item.get("id")) == door_code:
            item = dict(item)
            item["doorRole"] = door_row.door_role
            item["isExit"] = door_row.is_exit
            item["doorMaterial"] = door_row.door_material
            item["fireRatingSeconds"] = door_row.fire_rating_seconds
            item["status"] = door_row.status
            item["disabled"] = door_row.status == "disabled"
            if door_row.review_note is not None:
                item["reviewNote"] = door_row.review_note
            else:
                item.pop("reviewNote", None)
        updated_doors.append(item)
    plan_payload["doors"] = updated_doors
    plan_row.plan_payload_json = plan_payload

    _sync_plan_payload_stats(plan_row)
    db.commit()
    db.refresh(door_row)
    return PlanDoorRead.model_validate(door_row)


@router.patch("/plan/walls/{wall_code}", response_model=PlanWallRead)
def patch_plan_wall(
    building_id: int,
    wall_code: str,
    payload: PlanWallPatch,
    floor_index: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> PlanWallRead:
    plan_row = _get_plan_or_404(db, building_id, floor_index)
    wall_row = next((w for w in plan_row.walls if w.wall_code == wall_code), None)
    if wall_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"建筑 #{building_id} 第 {floor_index} 层未找到墙体 {wall_code}",
        )

    if payload.isOuter is not None:
        wall_row.is_outer = payload.isOuter
    if payload.thickness is not None:
        wall_row.thickness = float(payload.thickness)
        wall_row.polygon_json = _build_wall_polygon(
            wall_row.start_x, wall_row.start_z, wall_row.end_x, wall_row.end_z, wall_row.thickness
        )
    if payload.height is not None:
        wall_row.height = float(payload.height)
    if payload.wallMaterial is not None:
        wall_row.wall_material = payload.wallMaterial
    if payload.reviewNote is not None:
        cleaned_note = payload.reviewNote.strip()
        wall_row.review_note = cleaned_note[:255] if cleaned_note else None

    if payload.disabled is True or payload.status == "disabled":
        wall_row.status = "disabled"
    elif payload.disabled is False:
        wall_row.status = payload.status or "modified"
    elif payload.status is not None:
        wall_row.status = payload.status
    elif any(
        val is not None
        for val in (payload.isOuter, payload.thickness, payload.height, payload.wallMaterial, payload.reviewNote)
    ):
        if wall_row.status == "auto":
            wall_row.status = "modified"

    plan_payload = deepcopy(plan_row.plan_payload_json or {})
    updated_walls = []
    for item in list(plan_payload.get("walls") or []):
        if str(item.get("id")) == wall_code:
            item = dict(item)
            item["isOuter"] = wall_row.is_outer
            item["thickness"] = wall_row.thickness
            item["height"] = wall_row.height
            item["wallMaterial"] = wall_row.wall_material
            item["status"] = wall_row.status
            item["disabled"] = wall_row.status == "disabled"
            item["polygon"] = wall_row.polygon_json
            if wall_row.review_note is not None:
                item["reviewNote"] = wall_row.review_note
            else:
                item.pop("reviewNote", None)
        updated_walls.append(item)
    plan_payload["walls"] = updated_walls
    plan_row.plan_payload_json = plan_payload

    _sync_plan_payload_stats(plan_row)
    db.commit()
    db.refresh(wall_row)
    return PlanWallRead.model_validate(wall_row)


@router.get("/exits", response_model=BuildingExitsResponse)
def get_building_exits(
    building_id: int,
    floor_index: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> BuildingExitsResponse:
    plan_row = _get_plan_or_404(db, building_id, floor_index)

    exit_doors = [
        ExitTargetRead(
            door_code=d.door_code,
            door_role=_normalize_role(d.door_role),
            x=d.x,
            z=d.z,
            width=d.width,
            height=d.height,
            rotation_y=d.rotation_y,
            status=_normalize_status(d.status),
            stair_code=d.stair_code,
            primary_room_code=d.primary_room_code,
            connected_room_codes=[int(rid) for rid in (d.connected_room_codes_json or [])],
            review_note=d.review_note,
        )
        for d in sorted(plan_row.doors, key=lambda item: item.door_code)
        if d.is_exit and d.usable_for_evacuation
    ]

    evacuation_stairs = [
        EvacuationStairRead(
            facility_code=v.facility_code,
            x=v.x,
            z=v.z,
            width=v.width,
            depth=v.depth,
            height=v.height,
            rotation_y=v.rotation_y,
            usable_for_fire_escape=v.usable_for_fire_escape,
            attributes=dict(v.attributes_json or {}),
        )
        for v in sorted(plan_row.vertical_facilities, key=lambda item: item.facility_code)
        if v.kind == "stair" and v.usable_for_fire_escape
    ]

    forbidden_elevators = [
        ForbiddenElevatorRead(
            facility_code=v.facility_code,
            x=v.x,
            z=v.z,
            width=v.width,
            depth=v.depth,
            height=v.height,
            rotation_y=v.rotation_y,
            usable_for_fire_escape=False,
        )
        for v in sorted(plan_row.vertical_facilities, key=lambda item: item.facility_code)
        if v.kind == "elevator"
    ]

    rooms = [
        RoomOriginRead(
            room_code=r.room_code,
            label=r.label,
            area=r.area,
            centroid_x=r.centroid_x,
            centroid_z=r.centroid_z,
            door_ids=[str(did) for did in (r.door_ids_json or [])],
        )
        for r in sorted(plan_row.rooms, key=lambda item: item.room_code)
    ]

    escapable_windows = [
        EscapableWindowRead(
            window_code=w.window_code,
            x=w.x,
            z=w.z,
            width=w.width,
            height=w.height,
            sill_height=w.sill_height,
            rotation_y=w.rotation_y,
            is_exterior=w.is_exterior,
            escape_eligible=w.escape_eligible,
            usable_for_escape=w.usable_for_escape,
            status=w.status,
        )
        for w in sorted(plan_row.windows, key=lambda item: item.window_code)
        if w.usable_for_escape
    ]

    combustibles = [
        CombustibleZoneRead(
            zone_code=c.zone_code,
            tag=c.tag,
            label=c.label,
            x=c.x,
            z=c.z,
            width=c.width,
            depth=c.depth,
            is_obstacle=c.is_obstacle,
            fire_boost=c.fire_boost,
            smoke_boost=c.smoke_boost,
            room_code=c.room_code,
            source=c.source,
        )
        for c in sorted(plan_row.combustibles, key=lambda item: item.zone_code)
    ]

    active_walls = [
        WallGeometryRead(
            wall_code=w.wall_code,
            start_x=w.start_x,
            start_z=w.start_z,
            end_x=w.end_x,
            end_z=w.end_z,
            thickness=w.thickness,
            height=w.height,
            is_outer=w.is_outer,
            wall_material=w.wall_material,
            source=w.source,
            status=w.status,
        )
        for w in sorted(plan_row.walls, key=lambda item: item.wall_code)
        if w.status != "disabled"
    ]

    return BuildingExitsResponse(
        building_id=plan_row.building_id,
        floor_index=plan_row.floor_index,
        floor_name=plan_row.floor_name,
        scale_to_meters=plan_row.scale_to_meters,
        bounds=dict(plan_row.bounds_json or {}),
        exit_count=len(exit_doors),
        reviewed_door_count=plan_row.reviewed_door_count,
        reviewed_wall_count=plan_row.reviewed_wall_count,
        total_door_count=plan_row.door_count,
        escapable_window_count=len(escapable_windows),
        combustible_count=len(combustibles),
        wall_count=len(active_walls),
        exits=exit_doors,
        evacuation_stairs=evacuation_stairs,
        forbidden_elevators=forbidden_elevators,
        rooms=rooms,
        escapable_windows=escapable_windows,
        combustibles=combustibles,
        walls=active_walls,
    )
