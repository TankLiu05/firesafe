from pathlib import Path
import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    BuildingModel,
    BuildingPlan,
    PlanCombustible,
    PlanDoor,
    PlanRoom,
    PlanVerticalFacility,
    PlanWall,
    PlanWindow,
)
from routers.plans import (
    get_building_exits,
    get_building_plan,
    patch_plan_door,
    patch_plan_wall,
    upsert_building_plan,
)
from schemas import PlanDoorPatch, PlanSyncRequest, PlanWallPatch
from services.db_init import ensure_database_schema
from services.floorviz_converter import floorviz_converter


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DXF = PROJECT_ROOT / "library-read-w8gxpvqj" / "120户型图(1).dxf"


class PlanPersistenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def _enable_sqlite_fk(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.db: Session = self.SessionLocal()

        building = BuildingModel(
            name="120户型图测试建筑",
            description="2D plan persistence and exit locator test",
            dxf_filename="120户型图(1).dxf",
            dxf_object_key="buildings/test/120.dxf",
            js_filename="120-model.js",
            js_object_key="buildings/test/120-model.js",
        )
        self.db.add(building)
        self.db.commit()
        self.db.refresh(building)
        self.building_id = building.id

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def _build_real_sync_request(self) -> PlanSyncRequest:
        semantic = floorviz_converter.convert(SAMPLE_DXF.read_bytes(), SAMPLE_DXF.name)
        return PlanSyncRequest(
            floor_index=1,
            floor_name="首层",
            scale_to_meters=semantic["source"]["scaleToMeters"],
            plan=semantic["plan"],
        )

    def test_upsert_get_patch_and_exit_locator_with_real_dxf(self) -> None:
        if not SAMPLE_DXF.exists():
            self.skipTest(f"Sample DXF not found at {SAMPLE_DXF}")

        req = self._build_real_sync_request()
        saved = upsert_building_plan(self.building_id, req, db=self.db)

        self.assertEqual(saved.building_id, self.building_id)
        self.assertGreater(saved.room_count, 0)
        self.assertGreater(saved.door_count, 0)
        self.assertGreater(saved.exit_count, 0)
        self.assertGreater(saved.stair_count, 0)
        self.assertGreater(saved.elevator_count, 0)
        self.assertEqual(saved.reviewed_door_count, 0)

        fetched = get_building_plan(self.building_id, floor_index=1, db=self.db)
        self.assertEqual(len(fetched.doors), saved.door_count)
        self.assertEqual(len(fetched.rooms), saved.room_count)
        self.assertEqual(
            len(fetched.vertical_facilities),
            saved.stair_count + saved.elevator_count,
        )

        # Pick a non-exit room door to promote into a confirmed building exit via human review
        room_door = next(
            (d for d in fetched.doors if not d.is_exit and d.door_role == "room_door"),
            None,
        )
        self.assertIsNotNone(room_door)
        assert room_door is not None

        patched = patch_plan_door(
            self.building_id,
            room_door.door_code,
            PlanDoorPatch(
                doorRole="building_exit",
                isExit=True,
                doorMaterial="fire_door",
                fireRatingSeconds=60.0,
                reviewNote="人工复核：外墙安全疏散出口",
            ),
            floor_index=1,
            db=self.db,
        )
        self.assertEqual(patched.door_role, "building_exit")
        self.assertEqual(patched.door_material, "fire_door")
        self.assertEqual(patched.fire_rating_seconds, 60.0)
        self.assertTrue(patched.is_exit)
        self.assertTrue(patched.usable_for_evacuation)
        self.assertEqual(patched.status, "modified")
        self.assertEqual(patched.review_note, "人工复核：外墙安全疏散出口")

        # Mark an elevator door role as elevator_door even if isExit were omitted -> unusable for evacuation
        another_door = next((d for d in fetched.doors if d.door_code != room_door.door_code), None)
        self.assertIsNotNone(another_door)
        assert another_door is not None
        elevator_patched = patch_plan_door(
            self.building_id,
            another_door.door_code,
            PlanDoorPatch(doorRole="elevator_door", isExit=False),
            floor_index=1,
            db=self.db,
        )
        self.assertFalse(elevator_patched.usable_for_evacuation)

        exits_payload = get_building_exits(self.building_id, floor_index=1, db=self.db)
        self.assertEqual(exits_payload.reviewed_door_count, 2)
        exit_codes = {item.door_code for item in exits_payload.exits}
        self.assertIn(room_door.door_code, exit_codes)
        self.assertNotIn(another_door.door_code, exit_codes)
        self.assertTrue(all(s.usable_for_fire_escape for s in exits_payload.evacuation_stairs))
        self.assertTrue(all(not e.usable_for_fire_escape for e in exits_payload.forbidden_elevators))
        self.assertEqual(len(exits_payload.rooms), saved.room_count)

        # Upserting the same floor updates cleanly without leaving stale child rows
        updated_saved = upsert_building_plan(self.building_id, req, db=self.db)
        self.assertEqual(updated_saved.id, saved.id)
        self.assertEqual(len(updated_saved.doors), saved.door_count)

    def test_cascade_delete_and_not_found_errors(self) -> None:
        minimal_plan = {
            "schema": "firesafe-plan@1",
            "unit": "m",
            "bounds": {"minX": 0.0, "maxX": 10.0, "minZ": 0.0, "maxZ": 8.0},
            "walls": [{"id": "W1"}],
            "rooms": [
                {
                    "id": 1,
                    "label": "走道",
                    "area": 18.5,
                    "centroid": {"x": 5.0, "z": 4.0},
                    "polygon": [{"x": 0.0, "z": 0.0}, {"x": 10.0, "z": 0.0}, {"x": 10.0, "z": 8.0}],
                    "doorIds": ["D1"],
                }
            ],
            "doors": [
                {
                    "id": "D1",
                    "x": 5.0,
                    "z": 0.0,
                    "width": 1.2,
                    "height": 2.2,
                    "rotationY": 0.0,
                    "doorRole": "stair_exit",
                    "autoRole": "stair_exit",
                    "isExit": True,
                    "doorMotion": "swing",
                    "status": "auto",
                    "primaryRoomId": 1,
                    "connectedRoomIds": [1],
                    "stairId": "S1",
                }
            ],
            "stairs": [
                {
                    "id": "S1",
                    "x": 5.0,
                    "z": -1.5,
                    "width": 2.4,
                    "depth": 4.0,
                    "height": 3.0,
                    "rotationY": 0.0,
                    "usableForFireEscape": True,
                }
            ],
            "elevators": [
                {
                    "id": "E1",
                    "x": 8.0,
                    "z": -1.5,
                    "width": 1.8,
                    "depth": 1.8,
                    "height": 3.0,
                    "rotationY": 0.0,
                }
            ],
            "windows": [
                {
                    "id": "W1",
                    "x": 9.8,
                    "z": 4.0,
                    "width": 1.5,
                    "height": 1.5,
                    "sillHeight": 0.9,
                    "rotationY": 1.57,
                    "isExterior": True,
                    "usableForEscape": True,
                },
                {
                    "id": "W2",
                    "x": 5.0,
                    "z": 7.8,
                    "width": 0.9,
                    "height": 1.5,
                    "sillHeight": 0.9,
                    "rotationY": 0.0,
                    "isExterior": True,
                    "usableForEscape": True,
                },
            ],
            "combustibles": [
                {
                    "id": "C1",
                    "tag": "sofa_bed",
                    "label": "沙发床铺",
                    "x": 3.5,
                    "z": 3.5,
                    "width": 2.0,
                    "depth": 1.1,
                    "isObstacle": True,
                    "fireBoost": 1.75,
                    "smokeBoost": 1.85,
                    "roomId": 1,
                }
            ],
            "graph": {"stats": {"wallCount": 1, "nodeCount": 2, "openingCount": 1, "components": 1}},
        }
        saved_min = upsert_building_plan(
            self.building_id,
            PlanSyncRequest(floor_index=1, floor_name="首层", scale_to_meters=0.001, plan=minimal_plan),
            db=self.db,
        )
        self.assertEqual(saved_min.window_count, 2)
        self.assertEqual(saved_min.escapable_window_count, 1)
        self.assertEqual(saved_min.combustible_count, 1)
        exits_resp = get_building_exits(self.building_id, floor_index=1, db=self.db)
        self.assertEqual(exits_resp.escapable_window_count, 1)
        self.assertEqual([w.window_code for w in exits_resp.escapable_windows], ["W1"])
        self.assertEqual(exits_resp.combustible_count, 1)
        self.assertEqual(exits_resp.combustibles[0].tag, "sofa_bed")
        self.assertEqual(len(saved_min.walls), 1)
        self.assertEqual(exits_resp.wall_count, 1)

        patched_wall = patch_plan_wall(
            self.building_id,
            "W1",
            PlanWallPatch(isOuter=True, thickness=0.32, wallMaterial="fire_wall", disabled=True),
            floor_index=1,
            db=self.db,
        )
        self.assertTrue(patched_wall.is_outer)
        self.assertEqual(patched_wall.thickness, 0.32)
        self.assertEqual(patched_wall.wall_material, "fire_wall")
        self.assertEqual(patched_wall.status, "disabled")
        self.assertEqual(get_building_exits(self.building_id, floor_index=1, db=self.db).wall_count, 0)

        # Deleting parent building removes plan, rooms, doors, windows, combustibles, walls, vertical_facilities via FK CASCADE
        building = self.db.get(BuildingModel, self.building_id)
        assert building is not None
        self.db.delete(building)
        self.db.commit()

        self.assertEqual(self.db.scalar(select(func.count(BuildingPlan.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanRoom.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanDoor.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanWindow.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanCombustible.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanWall.id))), 0)
        self.assertEqual(self.db.scalar(select(func.count(PlanVerticalFacility.id))), 0)

        with self.assertRaises(HTTPException) as ctx:
            get_building_exits(self.building_id, floor_index=1, db=self.db)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_ensure_database_schema_upgrades_partial_db(self) -> None:
        # Simulate an older DB that only had building_models + minimal 20261208_02 building_plans without new columns/tables
        eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE building_models (id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL)"))
            conn.execute(text("CREATE TABLE building_plans (id INTEGER PRIMARY KEY, building_id INTEGER NOT NULL)"))
        ensure_database_schema(eng, stamp_alembic=False)
        insp = inspect(eng)
        tables = set(insp.get_table_names())
        self.assertTrue({"building_plans", "plan_doors", "plan_windows", "plan_combustibles", "plan_walls"}.issubset(tables))
        bp_cols = {col["name"] for col in insp.get_columns("building_plans")}
        self.assertTrue({"window_count", "escapable_window_count", "combustible_count", "reviewed_wall_count"}.issubset(bp_cols))
        pd_cols = {col["name"] for col in insp.get_columns("plan_doors")}
        self.assertTrue({"door_material", "fire_rating_seconds"}.issubset(pd_cols))
        eng.dispose()


if __name__ == "__main__":
    unittest.main()
