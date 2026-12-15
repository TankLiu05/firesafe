from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from models import BuildingPlan
from schemas import OccupantGenerateRequest, SimulationRunRequest
from services.evacuation_sim import (
    PlanSimulationEnvironment,
    generate_occupants,
    run_evacuation_simulation,
)

router = APIRouter(prefix="/simulation", tags=["evacuation-simulation"])


def _resolve_plan(
    db: Session,
    plan_payload: dict[str, Any] | None,
    building_id: int | None,
    floor_index: int,
) -> dict[str, Any]:
    if plan_payload is not None:
        return plan_payload
    if building_id is not None:
        stmt = select(BuildingPlan).where(
            BuildingPlan.building_id == building_id,
            BuildingPlan.floor_index == floor_index,
        )
        row = db.scalars(stmt).first()
        if row is not None and row.plan_payload_json:
            return dict(row.plan_payload_json)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到建筑 #{building_id} 第 {floor_index} 层的二维平面图记录",
        )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="必须提供二维平面图 plan 数据或关联建筑 building_id",
    )


@router.post("/occupants")
def create_occupant_layout(
    payload: OccupantGenerateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan_data = _resolve_plan(db, payload.plan, payload.building_id, payload.floor_index)
    env = PlanSimulationEnvironment(
        plan_data,
        furniture=payload.furniture,
        combustibles=payload.combustibles,
    )
    fire_origin = (
        (payload.fire_x, payload.fire_z)
        if payload.fire_x is not None and payload.fire_z is not None
        else None
    )
    manual = [item.model_dump() for item in payload.manual_occupants]
    return generate_occupants(
        env,
        total_people=payload.total_people,
        seed=payload.seed,
        slow_ratio=payload.slow_ratio,
        fire_origin=fire_origin,
        manual_occupants=manual,
    )


@router.post("/run")
def run_simulation(
    payload: SimulationRunRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan_data = _resolve_plan(db, payload.plan, payload.building_id, payload.floor_index)
    override = [item.model_dump() for item in payload.occupants_override] if payload.occupants_override else None
    manual = [item.model_dump() for item in payload.manual_occupants]
    return run_evacuation_simulation(
        plan_data,
        fire_x=payload.fire_x,
        fire_z=payload.fire_z,
        intensity=payload.intensity,
        total_people=payload.total_people,
        seed=payload.seed,
        slow_ratio=payload.slow_ratio,
        furniture=payload.furniture,
        combustibles=payload.combustibles,
        occupants_override=override,
        manual_occupants=manual,
        blocked_door_ids=payload.blocked_door_ids,
        escapable_window_ids=payload.escapable_window_ids,
        max_seconds=payload.max_seconds,
    )
