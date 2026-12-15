"""add plan_walls table and reviewed_wall_count

Revision ID: 20261215_04
Revises: 20261215_03
Create Date: 2026-12-15 20:18:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20261215_04"
down_revision: str | None = "20261215_03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("building_plans", sa.Column("reviewed_wall_count", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "plan_walls",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("wall_code", sa.String(length=48), nullable=False),
        sa.Column("start_x", sa.Float(), nullable=False),
        sa.Column("start_z", sa.Float(), nullable=False),
        sa.Column("end_x", sa.Float(), nullable=False),
        sa.Column("end_z", sa.Float(), nullable=False),
        sa.Column("thickness", sa.Float(), nullable=False, server_default="0.2"),
        sa.Column("height", sa.Float(), nullable=False, server_default="3"),
        sa.Column("is_outer", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("wall_material", sa.String(length=24), nullable=False, server_default="masonry"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1"),
        sa.Column("method", sa.String(length=32), nullable=False, server_default="wall_layer"),
        sa.Column("source", sa.String(length=24), nullable=False, server_default="auto"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="auto"),
        sa.Column("polygon_json", sa.JSON(), nullable=False),
        sa.Column("review_note", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["building_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "wall_code", name="uq_plan_walls_plan_code"),
    )
    op.create_index("ix_plan_walls_plan_id", "plan_walls", ["plan_id"], unique=False)
    op.create_index("ix_plan_walls_plan_status", "plan_walls", ["plan_id", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_plan_walls_plan_status", table_name="plan_walls")
    op.drop_index("ix_plan_walls_plan_id", table_name="plan_walls")
    op.drop_table("plan_walls")
    op.drop_column("building_plans", "reviewed_wall_count")
