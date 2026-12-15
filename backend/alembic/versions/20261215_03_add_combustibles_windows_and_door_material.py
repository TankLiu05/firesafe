"""add plan_windows, plan_combustibles, and door material columns

Revision ID: 20261215_03
Revises: 20261208_02
Create Date: 2026-12-15 14:25:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20261215_03"
down_revision: str | None = "20261208_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("building_plans", sa.Column("window_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("building_plans", sa.Column("escapable_window_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("building_plans", sa.Column("combustible_count", sa.Integer(), nullable=False, server_default="0"))

    op.add_column("plan_doors", sa.Column("door_material", sa.String(length=24), nullable=False, server_default="wood"))
    op.add_column("plan_doors", sa.Column("fire_rating_seconds", sa.Float(), nullable=False, server_default="14"))

    op.create_table(
        "plan_windows",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("window_code", sa.String(length=32), nullable=False),
        sa.Column("x", sa.Float(), nullable=False),
        sa.Column("z", sa.Float(), nullable=False),
        sa.Column("width", sa.Float(), nullable=False),
        sa.Column("height", sa.Float(), nullable=False, server_default="1.5"),
        sa.Column("sill_height", sa.Float(), nullable=False, server_default="0.9"),
        sa.Column("rotation_y", sa.Float(), nullable=False, server_default="0"),
        sa.Column("is_exterior", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("escape_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ineligible_reason", sa.String(length=160), nullable=True),
        sa.Column("usable_for_escape", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="auto"),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "window_code", name="uq_plan_windows_plan_code"),
    )
    op.create_index("ix_plan_windows_plan_id", "plan_windows", ["plan_id"], unique=False)
    op.create_index("ix_plan_windows_plan_escape", "plan_windows", ["plan_id", "usable_for_escape"], unique=False)

    op.create_table(
        "plan_combustibles",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("zone_code", sa.String(length=48), nullable=False),
        sa.Column("tag", sa.String(length=32), nullable=False, server_default="sofa_bed"),
        sa.Column("label", sa.String(length=128), nullable=False, server_default="可燃家具"),
        sa.Column("x", sa.Float(), nullable=False),
        sa.Column("z", sa.Float(), nullable=False),
        sa.Column("width", sa.Float(), nullable=False),
        sa.Column("depth", sa.Float(), nullable=False),
        sa.Column("is_obstacle", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("fire_boost", sa.Float(), nullable=False, server_default="1.45"),
        sa.Column("smoke_boost", sa.Float(), nullable=False, server_default="1.35"),
        sa.Column("room_code", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=24), nullable=False, server_default="manual_box"),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "zone_code", name="uq_plan_combustibles_plan_code"),
    )
    op.create_index("ix_plan_combustibles_plan_id", "plan_combustibles", ["plan_id"], unique=False)
    op.create_index("ix_plan_combustibles_plan_tag", "plan_combustibles", ["plan_id", "tag"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_plan_combustibles_plan_tag", table_name="plan_combustibles")
    op.drop_index("ix_plan_combustibles_plan_id", table_name="plan_combustibles")
    op.drop_table("plan_combustibles")

    op.drop_index("ix_plan_windows_plan_escape", table_name="plan_windows")
    op.drop_index("ix_plan_windows_plan_id", table_name="plan_windows")
    op.drop_table("plan_windows")

    op.drop_column("plan_doors", "fire_rating_seconds")
    op.drop_column("plan_doors", "door_material")

    op.drop_column("building_plans", "combustible_count")
    op.drop_column("building_plans", "escapable_window_count")
    op.drop_column("building_plans", "window_count")
