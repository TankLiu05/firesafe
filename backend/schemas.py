from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


DoorRole = Literal["stair_exit", "room_door", "building_exit", "elevator_door", "passage"]
DoorReviewStatus = Literal["auto", "confirmed", "modified", "disabled"]
DoorMaterial = Literal["wood", "fire_door"]
WallMaterial = Literal["masonry", "fire_wall", "partition"]
WallReviewStatus = Literal["auto", "confirmed", "modified", "disabled"]
CombustibleTag = Literal[
    "sofa_bed",
    "wood_cabinet",
    "elec_rack",
    "storage_pile",
    "kitchen_hazard",
    "non_combustible",
]


class HealthComponent(BaseModel):
    status: str
    detail: str | None = None


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    database: HealthComponent
    object_storage: HealthComponent


class BuildingBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class BuildingUpdate(BuildingBase):
    pass


class BuildingRead(BuildingBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dxf_filename: str
    dxf_object_key: str
    js_filename: str | None
    js_object_key: str | None
    created_at: datetime
    updated_at: datetime


class PlanSyncRequest(BaseModel):
    floor_index: int = Field(default=1, ge=1)
    floor_name: str = Field(default="首层", min_length=1, max_length=64)
    scale_to_meters: float = Field(default=1.0, gt=0.0)
    plan: dict[str, Any]


class PlanDoorPatch(BaseModel):
    doorRole: DoorRole | None = None
    isExit: bool | None = None
    status: DoorReviewStatus | None = None
    disabled: bool | None = None
    doorMaterial: DoorMaterial | None = None
    fireRatingSeconds: float | None = Field(default=None, ge=1.0, le=300.0)
    reviewNote: str | None = Field(default=None, max_length=255)


class PlanWallPatch(BaseModel):
    isOuter: bool | None = None
    thickness: float | None = Field(default=None, ge=0.05, le=1.2)
    height: float | None = Field(default=None, ge=1.5, le=12.0)
    wallMaterial: WallMaterial | None = None
    status: WallReviewStatus | None = None
    disabled: bool | None = None
    reviewNote: str | None = Field(default=None, max_length=255)


class PlanRoomRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    room_code: int
    label: str
    area: float
    centroid_x: float
    centroid_z: float
    polygon_json: list[Any]
    door_ids_json: list[Any]


class PlanDoorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    door_code: str
    x: float
    z: float
    width: float
    height: float
    rotation_y: float
    door_role: DoorRole
    auto_role: DoorRole
    is_exit: bool
    usable_for_evacuation: bool
    door_motion: str
    door_material: DoorMaterial = "wood"
    fire_rating_seconds: float = 14.0
    status: DoorReviewStatus
    primary_room_code: int | None
    connected_room_codes_json: list[int]
    stair_code: str | None
    elevator_code: str | None
    review_note: str | None
    source_handle: str | None
    wall_handle: str | None
    wall_match: str | None


class PlanVerticalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    facility_code: str
    kind: Literal["stair", "elevator"]
    x: float
    z: float
    width: float
    depth: float
    height: float
    rotation_y: float
    usable_for_fire_escape: bool
    attributes_json: dict[str, Any]


class PlanWindowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    window_code: str
    x: float
    z: float
    width: float
    height: float
    sill_height: float
    rotation_y: float
    is_exterior: bool
    escape_eligible: bool
    ineligible_reason: str | None = None
    usable_for_escape: bool
    status: str


class PlanCombustibleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    zone_code: str
    tag: CombustibleTag | str
    label: str
    x: float
    z: float
    width: float
    depth: float
    is_obstacle: bool
    fire_boost: float
    smoke_boost: float
    room_code: int | None = None
    source: str


class PlanWallRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    wall_code: str
    start_x: float
    start_z: float
    end_x: float
    end_z: float
    thickness: float
    height: float
    is_outer: bool
    wall_material: WallMaterial | str
    confidence: float
    method: str
    source: str
    status: WallReviewStatus | str
    polygon_json: list[Any]
    review_note: str | None = None


class BuildingPlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    building_id: int
    floor_index: int
    floor_name: str
    schema_version: str
    scale_to_meters: float
    bounds_json: dict[str, Any]
    wall_count: int
    room_count: int
    door_count: int
    exit_count: int
    stair_count: int
    elevator_count: int
    window_count: int = 0
    escapable_window_count: int = 0
    combustible_count: int = 0
    reviewed_door_count: int
    reviewed_wall_count: int = 0
    plan: dict[str, Any]
    rooms: list[PlanRoomRead]
    doors: list[PlanDoorRead]
    vertical_facilities: list[PlanVerticalRead]
    windows: list[PlanWindowRead] = Field(default_factory=list)
    combustibles: list[PlanCombustibleRead] = Field(default_factory=list)
    walls: list[PlanWallRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ExitTargetRead(BaseModel):
    door_code: str
    door_role: DoorRole
    x: float
    z: float
    width: float
    height: float
    rotation_y: float
    status: DoorReviewStatus
    stair_code: str | None = None
    primary_room_code: int | None = None
    connected_room_codes: list[int] = Field(default_factory=list)
    review_note: str | None = None


class EvacuationStairRead(BaseModel):
    facility_code: str
    x: float
    z: float
    width: float
    depth: float
    height: float
    rotation_y: float
    usable_for_fire_escape: bool = True
    attributes: dict[str, Any] = Field(default_factory=dict)


class ForbiddenElevatorRead(BaseModel):
    facility_code: str
    x: float
    z: float
    width: float
    depth: float
    height: float
    rotation_y: float
    usable_for_fire_escape: bool = False


class RoomOriginRead(BaseModel):
    room_code: int
    label: str
    area: float
    centroid_x: float
    centroid_z: float
    door_ids: list[str] = Field(default_factory=list)


class EscapableWindowRead(BaseModel):
    window_code: str
    x: float
    z: float
    width: float
    height: float
    sill_height: float
    rotation_y: float
    is_exterior: bool
    escape_eligible: bool
    usable_for_escape: bool
    status: str


class CombustibleZoneRead(BaseModel):
    zone_code: str
    tag: str
    label: str
    x: float
    z: float
    width: float
    depth: float
    is_obstacle: bool
    fire_boost: float
    smoke_boost: float
    room_code: int | None = None
    source: str


class WallGeometryRead(BaseModel):
    wall_code: str
    start_x: float
    start_z: float
    end_x: float
    end_z: float
    thickness: float
    height: float
    is_outer: bool
    wall_material: str
    source: str
    status: str


class BuildingExitsResponse(BaseModel):
    building_id: int
    floor_index: int
    floor_name: str
    scale_to_meters: float
    bounds: dict[str, Any]
    exit_count: int
    reviewed_door_count: int
    reviewed_wall_count: int = 0
    total_door_count: int
    escapable_window_count: int = 0
    combustible_count: int = 0
    wall_count: int = 0
    exits: list[ExitTargetRead]
    evacuation_stairs: list[EvacuationStairRead]
    forbidden_elevators: list[ForbiddenElevatorRead]
    rooms: list[RoomOriginRead]
    escapable_windows: list[EscapableWindowRead] = Field(default_factory=list)
    combustibles: list[CombustibleZoneRead] = Field(default_factory=list)
    walls: list[WallGeometryRead] = Field(default_factory=list)


class OccupantPointInput(BaseModel):
    id: str | None = None
    x: float
    z: float
    profile: Literal["adult", "slow"] = "adult"
    source: Literal["auto", "manual"] = "manual"


class OccupantGenerateRequest(BaseModel):
    building_id: int | None = None
    floor_index: int = Field(default=1, ge=1)
    plan: dict[str, Any] | None = None
    furniture: list[dict[str, Any]] = Field(default_factory=list)
    combustibles: list[dict[str, Any]] | None = None
    total_people: int = Field(default=24, ge=0, le=500)
    seed: int = 42
    slow_ratio: float = Field(default=0.18, ge=0.0, le=1.0)
    fire_x: float | None = None
    fire_z: float | None = None
    manual_occupants: list[OccupantPointInput] = Field(default_factory=list)


class SimulationRunRequest(BaseModel):
    building_id: int | None = None
    floor_index: int = Field(default=1, ge=1)
    plan: dict[str, Any] | None = None
    furniture: list[dict[str, Any]] = Field(default_factory=list)
    combustibles: list[dict[str, Any]] | None = None
    fire_x: float
    fire_z: float
    intensity: Literal["较小", "中等", "猛烈"] = "中等"
    total_people: int = Field(default=24, ge=0, le=500)
    seed: int = 42
    slow_ratio: float = Field(default=0.18, ge=0.0, le=1.0)
    occupants_override: list[OccupantPointInput] | None = None
    manual_occupants: list[OccupantPointInput] = Field(default_factory=list)
    blocked_door_ids: list[str] = Field(default_factory=list)
    escapable_window_ids: list[str] | None = None
    max_seconds: float = Field(default=150.0, ge=15.0, le=360.0)


