"""create 2d plan and exit locator tables

Revision ID: 20261208_02
Revises: 20261206_01
Create Date: 2026-12-08 12:42:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20261208_02"
down_revision: str | None = "20261206_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "building_plans",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("building_id", sa.BigInteger(), nullable=False),
        sa.Column("floor_index", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("floor_name", sa.String(length=64), nullable=False, server_default="首层"),
        sa.Column("schema_version", sa.String(length=64), nullable=False, server_default="firesafe-plan@1"),
        sa.Column("scale_to_meters", sa.Float(), nullable=False, server_default="1"),
        sa.Column("bounds_json", sa.JSON(), nullable=False),
        sa.Column("wall_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("room_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("door_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stair_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("elevator_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reviewed_door_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("plan_payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["building_id"], ["building_models.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("building_id", "floor_index", name="uq_building_plans_building_floor"),
    )
    op.create_index("ix_building_plans_building_id", "building_plans", ["building_id"], unique=False)

    op.create_table(
        "plan_rooms",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("room_code", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False, server_default="房间"),
        sa.Column("area", sa.Float(), nullable=False, server_default="0"),
        sa.Column("centroid_x", sa.Float(), nullable=False, server_default="0"),
        sa.Column("centroid_z", sa.Float(), nullable=False, server_default="0"),
        sa.Column("polygon_json", sa.JSON(), nullable=False),
        sa.Column("door_ids_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "room_code", name="uq_plan_rooms_plan_code"),
    )
    op.create_index("ix_plan_rooms_plan_id", "plan_rooms", ["plan_id"], unique=False)

    op.create_table(
        "plan_doors",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("door_code", sa.String(length=32), nullable=False),
        sa.Column("x", sa.Float(), nullable=False),
        sa.Column("z", sa.Float(), nullable=False),
        sa.Column("width", sa.Float(), nullable=False),
        sa.Column("height", sa.Float(), nullable=False, server_default="2.1"),
        sa.Column("rotation_y", sa.Float(), nullable=False, server_default="0"),
        sa.Column("door_role", sa.String(length=32), nullable=False, server_default="room_door"),
        sa.Column("auto_role", sa.String(length=32), nullable=False, server_default="room_door"),
        sa.Column("is_exit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("usable_for_evacuation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("door_motion", sa.String(length=24), nullable=False, server_default="unknown"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="auto"),
        sa.Column("primary_room_code", sa.Integer(), nullable=True),
        sa.Column("connected_room_codes_json", sa.JSON(), nullable=False),
        sa.Column("stair_code", sa.String(length=32), nullable=True),
        sa.Column("elevator_code", sa.String(length=32), nullable=True),
        sa.Column("review_note", sa.String(length=255), nullable=True),
        sa.Column("source_handle", sa.String(length=64), nullable=True),
        sa.Column("wall_handle", sa.String(length=64), nullable=True),
        sa.Column("wall_match", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "door_code", name="uq_plan_doors_plan_code"),
    )
    op.create_index("ix_plan_doors_plan_id", "plan_doors", ["plan_id"], unique=False)
    op.create_index("ix_plan_doors_plan_exit", "plan_doors", ["plan_id", "is_exit"], unique=False)
    op.create_index("ix_plan_doors_plan_role", "plan_doors", ["plan_id", "door_role"], unique=False)

    op.create_table(
        "plan_vertical_facilities",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("facility_code", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("x", sa.Float(), nullable=False),
        sa.Column("z", sa.Float(), nullable=False),
        sa.Column("width", sa.Float(), nullable=False),
        sa.Column("depth", sa.Float(), nullable=False),
        sa.Column("height", sa.Float(), nullable=False, server_default="3"),
        sa.Column("rotation_y", sa.Float(), nullable=False, server_default="0"),
        sa.Column("usable_for_fire_escape", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("attributes_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "facility_code", name="uq_plan_vertical_plan_code"),
    )
    op.create_index("ix_plan_vertical_facilities_plan_id", "plan_vertical_facilities", ["plan_id"], unique=False)
    op.create_index("ix_plan_vertical_kind", "plan_vertical_facilities", ["plan_id", "kind"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_plan_vertical_kind", table_name="plan_vertical_facilities")
    op.drop_index("ix_plan_vertical_facilities_plan_id", table_name="plan_vertical_facilities")
    op.drop_table("plan_vertical_facilities")

    op.drop_index("ix_plan_doors_plan_role", table_name="plan_doors")
    op.drop_index("ix_plan_doors_plan_exit", table_name="plan_doors")
    op.drop_index("ix_plan_doors_plan_id", table_name="plan_doors")
    op.drop_table("plan_doors")

    op.drop_index("ix_plan_rooms_plan_id", table_name="plan_rooms")
    op.drop_table("plan_rooms")

    op.drop_index("ix_building_plans_building_id", table_name="building_plans")
    op.drop_table("building_plans")
