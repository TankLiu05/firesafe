from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import models  # noqa: F401  # Register all ORM models on Base.metadata
from database import Base, engine

logger = logging.getLogger(__name__)

# Incremental columns added in 20261215_03 and 20261215_04 for existing DB upgrades
_INCREMENTAL_COLUMNS: list[tuple[str, str, str]] = [
    ("building_plans", "window_count", "INTEGER NOT NULL DEFAULT 0"),
    ("building_plans", "escapable_window_count", "INTEGER NOT NULL DEFAULT 0"),
    ("building_plans", "combustible_count", "INTEGER NOT NULL DEFAULT 0"),
    ("building_plans", "reviewed_wall_count", "INTEGER NOT NULL DEFAULT 0"),
    ("plan_doors", "door_material", "VARCHAR(24) NOT NULL DEFAULT 'wood'"),
    ("plan_doors", "fire_rating_seconds", "FLOAT NOT NULL DEFAULT 14"),
]


def ensure_database_schema(target_engine: Engine = engine, *, stamp_alembic: bool = True) -> None:
    """Idempotently ensures all FireSafe tables and incremental columns exist on startup."""
    Base.metadata.create_all(bind=target_engine)

    inspector = inspect(target_engine)
    existing_tables = set(inspector.get_table_names())
    missing_stmts: list[str] = []
    for table_name, column_name, ddl in _INCREMENTAL_COLUMNS:
        if table_name not in existing_tables:
            continue
        col_names = {col["name"] for col in inspector.get_columns(table_name)}
        if column_name not in col_names:
            missing_stmts.append(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl}")

    if missing_stmts:
        with target_engine.begin() as conn:
            for stmt in missing_stmts:
                conn.execute(text(stmt))
        logger.info("已自动补全 %d 个增量数据库列", len(missing_stmts))

    if stamp_alembic and target_engine is engine:
        backend_dir = Path(__file__).resolve().parents[1]
        ini_path = backend_dir / "alembic.ini"
        if ini_path.exists():
            try:
                cfg = Config(str(ini_path))
                cfg.attributes["configure_logger"] = False
                cfg.set_main_option("script_location", str(backend_dir / "alembic"))
                cfg.set_main_option(
                    "sqlalchemy.url",
                    target_engine.url.render_as_string(hide_password=False),
                )
                command.stamp(cfg, "head")
            except Exception as exc:
                logger.debug("Alembic stamp 跳过：%s", exc)
