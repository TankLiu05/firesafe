from pathlib import Path
import unittest

from services.evacuation_sim import (
    PlanSimulationEnvironment,
    generate_occupants,
    run_evacuation_simulation,
)
from services.floorviz_converter import floorviz_converter


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DXF = PROJECT_ROOT / "library-read-w8gxpvqj" / "120户型图(1).dxf"


def _make_single_room_with_door_and_window() -> dict:
    # Enclosed 8m x 6m room with outer walls (thickness 0.24m), one exit door D1 at z=0,
    # one exterior window W1 at x=8, and one forbidden elevator shaft E1 near x=4, z=5.
    return {
        "schema": "firesafe-plan@1",
        "unit": "m",
        "bounds": {"minX": 0.0, "maxX": 8.0, "minZ": 0.0, "maxZ": 6.0},
        "wallPolygons": [
            [{"x": 0.0, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 0.25}, {"x": 0.0, "z": 0.25}],
            [{"x": 0.0, "z": 5.75}, {"x": 8.0, "z": 5.75}, {"x": 8.0, "z": 6.0}, {"x": 0.0, "z": 6.0}],
            [{"x": 0.0, "z": 0.0}, {"x": 0.25, "z": 0.0}, {"x": 0.25, "z": 6.0}, {"x": 0.0, "z": 6.0}],
            [{"x": 7.75, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 6.0}, {"x": 7.75, "z": 6.0}],
        ],
        "walls": [{"id": "W_TOP"}, {"id": "W_BOT"}, {"id": "W_L"}, {"id": "W_R"}],
        "rooms": [
            {
                "id": 1,
                "label": "主客厅",
                "area": 44.0,
                "centroid": {"x": 4.0, "z": 3.0},
                "polygon": [{"x": 0.25, "z": 0.25}, {"x": 7.75, "z": 0.25}, {"x": 7.75, "z": 5.75}, {"x": 0.25, "z": 5.75}],
                "doorIds": ["D1"],
            }
        ],
        "doors": [
            {
                "id": "D1",
                "x": 2.0,
                "z": 0.12,
                "width": 1.2,
                "height": 2.1,
                "rotationY": 0.0,
                "doorRole": "building_exit",
                "isExit": True,
                "status": "confirmed",
            },
            {
                "id": "D_ELEV",
                "x": 4.0,
                "z": 4.5,
                "width": 1.0,
                "height": 2.1,
                "rotationY": 0.0,
                "doorRole": "elevator_door",
                "isExit": True,  # Even if mistagged, engine must forbid elevator_door
                "status": "auto",
            },
        ],
        "windows": [
            {
                "id": "W1",
                "x": 7.88,
                "z": 3.0,
                "width": 1.4,
                "height": 1.5,
                "sillHeight": 0.9,
                "rotationY": 1.5708,
                "usableForEscape": False,
                "status": "auto",
            }
        ],
        "elevators": [
            {
                "id": "E1",
                "x": 4.0,
                "z": 5.0,
                "width": 1.4,
                "depth": 1.4,
                "rotationY": 0.0,
                "usableForFireEscape": False,
            }
        ],
        "stairs": [],
    }


class EvacuationSimTest(unittest.TestCase):
    def test_combined_mode1_and_mode3_avoids_walls_and_elevators(self) -> None:
        plan = _make_single_room_with_door_and_window()
        env = PlanSimulationEnvironment(plan)
        generated = generate_occupants(
            env,
            total_people=12,
            seed=7,
            fire_origin=(1.5, 4.5),
            manual_occupants=[
                {"id": "M1", "x": 6.5, "z": 2.5, "profile": "slow"},
                {"id": "M2", "x": 4.0, "z": 5.0, "profile": "adult"},  # Inside elevator shaft -> should snap out
            ],
        )
        self.assertEqual(len(generated["occupants"]), 14)
        for occ in generated["occupants"]:
            gx, gz = env.world_to_grid(occ["x"], occ["z"])
            self.assertFalse(env.elevator_mask[gz, gx], f"Occupant {occ['id']} spawned inside elevator")
            self.assertTrue(env.passable_mask[gz, gx], f"Occupant {occ['id']} spawned inside wall")

    def test_fire_t2_growth_and_door_evacuation_avoids_elevator(self) -> None:
        plan = _make_single_room_with_door_and_window()
        res = run_evacuation_simulation(
            plan,
            fire_x=6.2,
            fire_z=4.2,
            intensity="猛烈",
            total_people=10,
            seed=11,
            max_seconds=90.0,
        )
        frames = res["frames"]
        self.assertGreater(len(frames), 3)
        self.assertGreater(frames[-1]["hrrKw"], frames[0]["hrrKw"])
        self.assertGreater(frames[-1]["smokeAreaM2"], 0.0)

        exited_ids = {item["id"]: item["count"] for item in res["exitBreakdown"]}
        self.assertGreater(exited_ids.get("D1", 0), 0)
        self.assertEqual(exited_ids.get("D_ELEV", 0), 0)

    def test_blocked_door_triggers_breakable_window_escape(self) -> None:
        plan = _make_single_room_with_door_and_window()
        res = run_evacuation_simulation(
            plan,
            fire_x=1.5,
            fire_z=1.5,
            intensity="中等",
            total_people=0,
            manual_occupants=[
                {"id": "M1", "x": 5.5, "z": 3.0, "profile": "adult"},
                {"id": "M2", "x": 5.8, "z": 2.2, "profile": "adult"},
            ],
            blocked_door_ids=["D1"],
            escapable_window_ids=["W1"],
            max_seconds=90.0,
        )
        self.assertEqual(res["evacuatedTotal"], 2)
        window_exit = next((e for e in res["exitBreakdown"] if e["id"] == "W1"), None)
        self.assertIsNotNone(window_exit)
        assert window_exit is not None
        self.assertEqual(window_exit["count"], 2)
        self.assertTrue(any(ev["kind"] == "window" for ev in res["events"]))

    def test_real_120_dxf_plan_simulation_end_to_end(self) -> None:
        if not SAMPLE_DXF.exists():
            self.skipTest(f"Sample DXF missing: {SAMPLE_DXF}")
        semantic = floorviz_converter.convert(SAMPLE_DXF.read_bytes(), SAMPLE_DXF.name)
        plan = semantic["plan"]
        first_room = plan["rooms"][0]
        fire_pt = first_room.get("centroid") or {"x": 0.0, "z": 0.0}

        res = run_evacuation_simulation(
            plan,
            furniture=semantic.get("furniture") or [],
            fire_x=fire_pt["x"],
            fire_z=fire_pt["z"],
            intensity="中等",
            total_people=26,
            manual_occupants=[{"id": "M_TEST", "x": fire_pt["x"] + 2.0, "z": fire_pt["z"], "profile": "slow"}],
            max_seconds=120.0,
        )
        self.assertGreater(res["totalPeople"], 20)
        self.assertGreater(len(res["frames"]), 5)
        self.assertGreater(len(res["flowVectors"]), 0)
        self.assertGreater(res["evacuatedTotal"], 0)

    def test_breakable_window_never_leaks_agents_outside_building(self) -> None:
        plan = _make_single_room_with_door_and_window()
        env = PlanSimulationEnvironment(plan, escapable_window_ids=["W1"])
        # Exterior outdoor cells around the perimeter must be blocked
        self.assertTrue(env.exterior_mask[0, 0])
        self.assertFalse(env.passable_mask[0, 0])
        # Window cells themselves must stay inside the building (not outdoor)
        win = env.windows["W1"]
        self.assertGreater(len(win.cells), 0)
        for gx, gz in win.cells:
            self.assertFalse(env.exterior_mask[gz, gx])
            self.assertTrue(env.passable_mask[gz, gx])

        # Verify no agent coordinates in any frame ever enter exterior_mask or wall_mask
        res = run_evacuation_simulation(
            plan,
            fire_x=1.5,
            fire_z=1.5,
            intensity="中等",
            total_people=0,
            manual_occupants=[{"id": "M_OUT", "x": 6.8, "z": 3.0, "profile": "adult"}],
            blocked_door_ids=["D1"],
            escapable_window_ids=["W1"],
            max_seconds=60.0,
        )
        self.assertEqual(res["evacuatedTotal"], 1)
        for frame in res["frames"]:
            for _aid, ax, az, state in frame["agents"]:
                if state == 3:
                    continue
                gx, gz = env.world_to_grid(ax, az)
                self.assertFalse(env.exterior_mask[gz, gx], "Agent leaked outside building!")
                self.assertTrue(env.passable_mask[gz, gx], "Agent clipped into wall or elevator!")

    def test_disabled_door_acts_as_closed_wall_and_120_window_eligibility(self) -> None:
        plan = _make_single_room_with_door_and_window()
        plan["doors"][0]["disabled"] = True
        plan["doors"][0]["status"] = "disabled"
        env = PlanSimulationEnvironment(plan, escapable_window_ids=["W1"])
        self.assertTrue(env.doors["D1"].blocked_by_user)
        self.assertFalse(env.doors["D1"].is_exit)

        # Occupant cannot exit via disabled D1; must route via breakable W1
        res = run_evacuation_simulation(
            plan,
            fire_x=1.5,
            fire_z=4.5,
            intensity="较小",
            total_people=0,
            manual_occupants=[{"id": "M_DIS", "x": 3.0, "z": 1.0, "profile": "adult"}],
            escapable_window_ids=["W1"],
            max_seconds=60.0,
        )
        self.assertEqual(res["evacuatedTotal"], 1)
        win_stat = next((e for e in res["exitBreakdown"] if e["id"] == "W1"), None)
        self.assertIsNotNone(win_stat)
        assert win_stat is not None
        self.assertEqual(win_stat["count"], 1)

        if SAMPLE_DXF.exists():
            sem = floorviz_converter.convert(SAMPLE_DXF.read_bytes(), SAMPLE_DXF.name)
            wins = sem["plan"]["windows"]
            eligible_cnt = sum(1 for w in wins if w["escapeEligible"])
            ineligible_cnt = sum(1 for w in wins if not w["escapeEligible"])
            self.assertGreater(eligible_cnt, 0)
            self.assertGreater(ineligible_cnt, 0)


if __name__ == "__main__":
    unittest.main()
