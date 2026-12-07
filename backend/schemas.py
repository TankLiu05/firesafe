from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
