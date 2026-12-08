from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


DoorRole = Literal["stair_exit", "room_door", "building_exit", "elevator_door", "passage"]
DoorReviewStatus = Literal["auto", "confirmed", "modified"]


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
    reviewed_door_count: int
    plan: dict[str, Any]
    rooms: list[PlanRoomRead]
    doors: list[PlanDoorRead]
    vertical_facilities: list[PlanVerticalRead]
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


class BuildingExitsResponse(BaseModel):
    building_id: int
    floor_index: int
    floor_name: str
    scale_to_meters: float
    bounds: dict[str, Any]
    exit_count: int
    reviewed_door_count: int
    total_door_count: int
    exits: list[ExitTargetRead]
    evacuation_stairs: list[EvacuationStairRead]
    forbidden_elevators: list[ForbiddenElevatorRead]
    rooms: list[RoomOriginRead]

