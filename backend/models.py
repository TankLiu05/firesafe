from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


PKBigInt = BigInteger().with_variant(Integer, "sqlite")


class BuildingModel(Base):
    __tablename__ = "building_models"

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    dxf_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    dxf_object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    js_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    js_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    plans: Mapped[list["BuildingPlan"]] = relationship(
        back_populates="building",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class BuildingPlan(Base):
    """Stores a building floor's 2D vector plan & wall-graph snapshot for review and 3D simulation."""

    __tablename__ = "building_plans"
    __table_args__ = (
        UniqueConstraint("building_id", "floor_index", name="uq_building_plans_building_floor"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    building_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_models.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    floor_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    floor_name: Mapped[str] = mapped_column(String(64), nullable=False, default="首层")
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False, default="firesafe-plan@1")
    scale_to_meters: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    bounds_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    wall_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    room_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    door_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stair_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    elevator_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    escapable_window_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    combustible_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reviewed_door_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reviewed_wall_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    plan_payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    building: Mapped["BuildingModel"] = relationship(back_populates="plans")
    rooms: Mapped[list["PlanRoom"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    doors: Mapped[list["PlanDoor"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    vertical_facilities: Mapped[list["PlanVerticalFacility"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    windows: Mapped[list["PlanWindow"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    combustibles: Mapped[list["PlanCombustible"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    walls: Mapped[list["PlanWall"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanRoom(Base):
    """Enclosed room polygon & area linked to its doors for fire origin and occupant routing."""

    __tablename__ = "plan_rooms"
    __table_args__ = (
        UniqueConstraint("plan_id", "room_code", name="uq_plan_rooms_plan_code"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room_code: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="房间")
    area: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    centroid_x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    centroid_z: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    polygon_json: Mapped[list] = mapped_column(JSON, nullable=False)
    door_ids_json: Mapped[list] = mapped_column(JSON, nullable=False)

    plan: Mapped["BuildingPlan"] = relationship(back_populates="rooms")


class PlanDoor(Base):
    """Classified and human-reviewed door/exit nodes used by the 3D evacuation exit locator."""

    __tablename__ = "plan_doors"
    __table_args__ = (
        UniqueConstraint("plan_id", "door_code", name="uq_plan_doors_plan_code"),
        Index("ix_plan_doors_plan_exit", "plan_id", "is_exit"),
        Index("ix_plan_doors_plan_role", "plan_id", "door_role"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    door_code: Mapped[str] = mapped_column(String(32), nullable=False)
    x: Mapped[float] = mapped_column(Float, nullable=False)
    z: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False, default=2.1)
    rotation_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    door_role: Mapped[str] = mapped_column(String(32), nullable=False, default="room_door")
    auto_role: Mapped[str] = mapped_column(String(32), nullable=False, default="room_door")
    is_exit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    usable_for_evacuation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    door_motion: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown")
    door_material: Mapped[str] = mapped_column(String(24), nullable=False, default="wood")
    fire_rating_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=14.0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="auto")
    primary_room_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    connected_room_codes_json: Mapped[list] = mapped_column(JSON, nullable=False)
    stair_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    elevator_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_handle: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wall_handle: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wall_match: Mapped[str | None] = mapped_column(String(64), nullable=True)

    plan: Mapped["BuildingPlan"] = relationship(back_populates="doors")


class PlanVerticalFacility(Base):
    """Staircases (usable evacuation targets) and elevator shafts (forbidden zones)."""

    __tablename__ = "plan_vertical_facilities"
    __table_args__ = (
        UniqueConstraint("plan_id", "facility_code", name="uq_plan_vertical_plan_code"),
        Index("ix_plan_vertical_kind", "plan_id", "kind"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    facility_code: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    x: Mapped[float] = mapped_column(Float, nullable=False)
    z: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    depth: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)
    rotation_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    usable_for_fire_escape: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    attributes_json: Mapped[dict] = mapped_column(JSON, nullable=False)

    plan: Mapped["BuildingPlan"] = relationship(back_populates="vertical_facilities")


class PlanWindow(Base):
    """Exterior/interior windows with physical breakable-escape eligibility and human confirmation."""

    __tablename__ = "plan_windows"
    __table_args__ = (
        UniqueConstraint("plan_id", "window_code", name="uq_plan_windows_plan_code"),
        Index("ix_plan_windows_plan_escape", "plan_id", "usable_for_escape"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    window_code: Mapped[str] = mapped_column(String(32), nullable=False)
    x: Mapped[float] = mapped_column(Float, nullable=False)
    z: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    height: Mapped[float] = mapped_column(Float, nullable=False, default=1.5)
    sill_height: Mapped[float] = mapped_column(Float, nullable=False, default=0.9)
    rotation_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_exterior: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escape_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ineligible_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    usable_for_escape: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="auto")

    plan: Mapped["BuildingPlan"] = relationship(back_populates="windows")


class PlanCombustible(Base):
    """User-annotated furniture & combustible fuel zones on the 2D floorplan."""

    __tablename__ = "plan_combustibles"
    __table_args__ = (
        UniqueConstraint("plan_id", "zone_code", name="uq_plan_combustibles_plan_code"),
        Index("ix_plan_combustibles_plan_tag", "plan_id", "tag"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    zone_code: Mapped[str] = mapped_column(String(48), nullable=False)
    tag: Mapped[str] = mapped_column(String(32), nullable=False, default="sofa_bed")
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="可燃家具")
    x: Mapped[float] = mapped_column(Float, nullable=False)
    z: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[float] = mapped_column(Float, nullable=False)
    depth: Mapped[float] = mapped_column(Float, nullable=False)
    is_obstacle: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    fire_boost: Mapped[float] = mapped_column(Float, nullable=False, default=1.45)
    smoke_boost: Mapped[float] = mapped_column(Float, nullable=False, default=1.35)
    room_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual_box")

    plan: Mapped["BuildingPlan"] = relationship(back_populates="combustibles")


class PlanWall(Base):
    """Auto-detected or manually supplemented wall segments used by 2D fire barrier & 3D generation."""

    __tablename__ = "plan_walls"
    __table_args__ = (
        UniqueConstraint("plan_id", "wall_code", name="uq_plan_walls_plan_code"),
        Index("ix_plan_walls_plan_status", "plan_id", "status"),
    )

    id: Mapped[int] = mapped_column(PKBigInt, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        PKBigInt,
        ForeignKey("building_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    wall_code: Mapped[str] = mapped_column(String(48), nullable=False)
    start_x: Mapped[float] = mapped_column(Float, nullable=False)
    start_z: Mapped[float] = mapped_column(Float, nullable=False)
    end_x: Mapped[float] = mapped_column(Float, nullable=False)
    end_z: Mapped[float] = mapped_column(Float, nullable=False)
    thickness: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    height: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)
    is_outer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wall_material: Mapped[str] = mapped_column(String(24), nullable=False, default="masonry")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    method: Mapped[str] = mapped_column(String(32), nullable=False, default="wall_layer")
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="auto")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="auto")
    polygon_json: Mapped[list] = mapped_column(JSON, nullable=False)
    review_note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    plan: Mapped["BuildingPlan"] = relationship(back_populates="walls")
