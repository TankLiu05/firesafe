from pathlib import Path
import unittest
import math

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
    def test_predicted_exit_loss_prevents_departure_before_actual_closure(self):
        plan = _make_single_room_with_door_and_window()
        args = dict(fire_x=2., fire_z=1.3, intensity="猛烈",
                    occupants_override=[{"x": 6., "z": 2.}], max_seconds=12.)
        result = run_evacuation_simulation(plan, **args)
        self.assertNotIn("D1", result["frames"][0]["blockedDoors"])
        self.assertIn("D1", result["frames"][-1]["blockedDoors"])
        self.assertTrue(all(f["agents"][0][1:3] == [6., 2.] for f in result["frames"]))
        alternate = run_evacuation_simulation(plan, escapable_window_ids=["W1"], **args)
        self.assertEqual(alternate["evacuatedTotal"], 1)
        self.assertTrue(any(e["id"] == "W1" and e["count"] == 1 for e in alternate["exitBreakdown"]))

    def test_thin_wall_blocks_disk_and_recorded_trajectory(self):
        plan = _make_single_room_with_door_and_window()
        plan["wallPolygons"].append([{"x": x, "z": z} for x, z in
                                     [(3.94, 0), (4.06, 0), (4.06, 6), (3.94, 6)]])
        env = PlanSimulationEnvironment(plan)
        self.assertFalse(env.can_move_segment(4.6, 2, 3.4, 2))
        self.assertFalse(env.can_move_segment(4.2, 2, 4.2, 3))
        self.assertTrue(env.can_move_segment(4.6, 2, 4.6, 3))
        result = run_evacuation_simulation(plan, fire_x=6, fire_z=3, max_seconds=6,
                                           occupants_override=[{"x": 4.6, "z": 2}])
        self.assertEqual(result["evacuatedTotal"], 0)
        self.assertTrue(all(f["agents"][0][1] >= 4.31 for f in result["frames"]))

    @unittest.skipUnless(SAMPLE_DXF.exists(), "No sample DXF")
    def test_cad_door_gaps_and_dynamic_seal(self):
        plan = floorviz_converter.convert(SAMPLE_DXF.read_bytes(), SAMPLE_DXF.name)["plan"]
        ids = {"D3", "D10", "D18", "D19", "D20", "D21"}
        opened = PlanSimulationEnvironment(plan)
        sealed = PlanSimulationEnvironment(plan, blocked_door_ids=ids)
        for key in ids:
            door = sealed.doors[key]
            self.assertFalse(any(sealed.passable_mask[z, x] for x, z in door.cells), key)
        for key in ("D3", "D10"):
            d = opened.doors[key]
            path = (d.x, d.z - 0.45, d.x, d.z + 0.45)
            self.assertTrue(opened.can_move_segment(*path))
            self.assertFalse(sealed.can_move_segment(*path))
            d.burning = True
            self.assertTrue(opened.sync_closed_doors())
            self.assertFalse(opened.can_move_segment(*path))
            d.burned_through = True
            self.assertFalse(opened.sync_closed_doors())
            self.assertFalse(opened.can_move_segment(*path))
            result = run_evacuation_simulation(
                plan, fire_x=d.x + 1, fire_z=d.z + 1, blocked_door_ids=[key],
                occupants_override=[{"x": d.x, "z": d.z - 0.65}], max_seconds=6)
            for frame in result["frames"]:
                self.assertIn(key, frame["blockedDoors"])
                _, x, z, *_ = frame["agents"][0]
                self.assertFalse(abs(x - d.x) < d.width / 2 and abs(z - d.z) < 0.3)

    def test_stair_cannot_bypass_closed_exit(self):
        plan = _make_single_room_with_door_and_window()
        plan["stairs"] = [{"x": 2, "z": 2, "width": 1, "depth": 1}]
        result = run_evacuation_simulation(
            plan, fire_x=6, fire_z=4, blocked_door_ids=["D1"],
            occupants_override=[{"x": 2, "z": 2}], max_seconds=5)
        self.assertEqual(result["evacuatedTotal"], 0)

    def test_replay_preserves_each_safe_step_around_corner(self):
        plan = _make_single_room_with_door_and_window()
        plan["wallPolygons"].append([{"x": x, "z": z} for x, z in
                                     [(3.94, 0), (4.06, 0), (4.06, 2), (3.94, 2)]])
        env = PlanSimulationEnvironment(plan)
        result = run_evacuation_simulation(plan, fire_x=7, fire_z=5, max_seconds=15,
                                           occupants_override=[{"x": 5, "z": 1}])
        self.assertEqual(result["evacuatedTotal"], 1)
        for a, b in zip(result["frames"], result["frames"][1:]):
            self.assertEqual(b["t"] - a["t"], 0.25)
            start, end = a["agents"][0][1:3], b["agents"][0][1:3]
            self.assertLessEqual(math.dist(start, end), 0.346)
            self.assertTrue(env.can_move_segment(*start, *end), (start, end))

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
            for agent_tuple in frame["agents"]:
                _aid, ax, az, state = agent_tuple[:4]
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

    def test_strict_wall_barrier_and_door_burn_through(self) -> None:
        # Two adjacent 4m x 6m rooms separated by an interior wall at x=4.0..4.3 with a closed wooden door D_MID
        two_room_plan = {
            "schema": "firesafe-plan@1",
            "unit": "m",
            "bounds": {"minX": 0.0, "maxX": 8.0, "minZ": 0.0, "maxZ": 6.0},
            "wallPolygons": [
                [{"x": 0.0, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 0.3}, {"x": 0.0, "z": 0.3}],
                [{"x": 0.0, "z": 5.7}, {"x": 8.0, "z": 5.7}, {"x": 8.0, "z": 6.0}, {"x": 0.0, "z": 6.0}],
                [{"x": 0.0, "z": 0.0}, {"x": 0.3, "z": 0.0}, {"x": 0.3, "z": 6.0}, {"x": 0.0, "z": 6.0}],
                [{"x": 7.7, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 6.0}, {"x": 7.7, "z": 6.0}],
                [{"x": 3.85, "z": 0.0}, {"x": 4.15, "z": 0.0}, {"x": 4.15, "z": 6.0}, {"x": 3.85, "z": 6.0}],
            ],
            "walls": [],
            "rooms": [
                {
                    "id": 1,
                    "label": "起火西室",
                    "area": 18.0,
                    "centroid": {"x": 2.0, "z": 3.0},
                    "polygon": [{"x": 0.3, "z": 0.3}, {"x": 3.85, "z": 0.3}, {"x": 3.85, "z": 5.7}, {"x": 0.3, "z": 5.7}],
                    "doorIds": ["D_MID"],
                },
                {
                    "id": 2,
                    "label": "安全东室",
                    "area": 18.0,
                    "centroid": {"x": 6.0, "z": 3.0},
                    "polygon": [{"x": 4.15, "z": 0.3}, {"x": 7.7, "z": 0.3}, {"x": 7.7, "z": 5.7}, {"x": 4.15, "z": 5.7}],
                    "doorIds": ["D_MID", "D_EXIT"],
                },
            ],
            "doors": [
                {
                    "id": "D_MID",
                    "x": 4.0,
                    "z": 3.0,
                    "width": 1.0,
                    "height": 2.1,
                    "rotationY": 1.5707963,
                    "doorRole": "room_door",
                    "doorMaterial": "wood",
                    "fireRatingSeconds": 3.0,
                    "isExit": False,
                    "disabled": True,
                    "status": "disabled",
                },
                {
                    "id": "D_EXIT",
                    "x": 6.0,
                    "z": 0.15,
                    "width": 1.2,
                    "height": 2.1,
                    "rotationY": 0.0,
                    "doorRole": "building_exit",
                    "doorMaterial": "fire_door",
                    "fireRatingSeconds": 50.0,
                    "isExit": True,
                    "status": "confirmed",
                },
            ],
            "windows": [],
            "stairs": [],
            "elevators": [],
        }

        res = run_evacuation_simulation(
            two_room_plan,
            fire_x=3.3,
            fire_z=3.0,
            intensity="猛烈",
            total_people=0,
            manual_occupants=[{"id": "P_EAST", "x": 7.4, "z": 5.4, "profile": "slow"}],
            max_seconds=30.0,
        )
        # Before door burns through (~t <= 2.5s), zero fire/smoke may bleed across solid wall into east room (x >= 4.25)
        early_frames = [f for f in res["frames"] if f["t"] <= 2.5]
        self.assertGreater(len(early_frames), 0)
        for frame in early_frames:
            self.assertFalse(
                any(fx >= 4.25 for fx, _fz, _lv in frame["fireCells"]),
                f"Fire bled through wall/closed door at t={frame['t']}!",
            )
            self.assertFalse(
                any(sx >= 4.25 for sx, _sz, _lv in frame["smokeCells"]),
                f"Smoke bled through wall/closed door at t={frame['t']}!",
            )

        # Verify wooden door burns through and spills smoke/fire into east room
        self.assertGreaterEqual(res["burnedThroughDoorCount"], 1)
        self.assertTrue(any(ev["kind"] == "burn_through" for ev in res["events"]))
        self.assertGreater(len(res["frames"][0].get("flowVectors") or []), 0)
        last_frame = res["frames"][-1]
        self.assertTrue(
            any(fx >= 4.25 for fx, _fz, _lv in last_frame["fireCells"])
            or any(sx >= 4.25 for sx, _sz, _lv in last_frame["smokeCells"])
        )

    def test_combustible_zone_obstacle_ignition_and_fed_telemetry(self) -> None:
        plan = _make_single_room_with_door_and_window()
        combustibles = [
            {
                "id": "C1",
                "tag": "sofa_bed",
                "label": "布艺沙发",
                "x": 2.5,
                "z": 3.0,
                "width": 1.6,
                "depth": 1.0,
                "isObstacle": True,
                "fireBoost": 1.8,
                "smokeBoost": 1.9,
            }
        ]
        env = PlanSimulationEnvironment(plan, combustibles=combustibles)
        cx, cz = env.world_to_grid(2.5, 3.0)
        self.assertFalse(env.passable_mask[cz, cx], "Obstacle combustible should block walking cells")
        self.assertTrue(env.fluid_passable_mask[cz, cx], "Fire fluid should burn through combustible cells")

        res = run_evacuation_simulation(
            plan,
            combustibles=combustibles,
            fire_x=2.2,
            fire_z=3.0,
            intensity="中等",
            total_people=0,
            manual_occupants=[{"id": "P_SMOKE", "x": 5.8, "z": 3.8, "profile": "slow"}],
            max_seconds=45.0,
        )
        self.assertGreaterEqual(res["ignitedZoneCount"], 1)
        self.assertTrue(any(ev["kind"] == "combustible" for ev in res["events"]))
        self.assertIn("maxFedPct", res)
        self.assertEqual(len(res["frames"][0]["agents"][0]), 6)

    def test_disabled_wall_does_not_block_and_manual_wall_blocks(self) -> None:
        plan = {
            "schema": "firesafe-plan@1",
            "unit": "m",
            "bounds": {"minX": 0.0, "maxX": 8.0, "minZ": 0.0, "maxZ": 6.0},
            "wallPolygons": [],
            "walls": [
                {
                    "id": "W_TOP",
                    "polygon": [{"x": 0.0, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 0.3}, {"x": 0.0, "z": 0.3}],
                    "thickness": 0.3,
                    "isOuter": True,
                    "source": "auto",
                },
                {
                    "id": "W_BOT",
                    "polygon": [{"x": 0.0, "z": 5.7}, {"x": 8.0, "z": 5.7}, {"x": 8.0, "z": 6.0}, {"x": 0.0, "z": 6.0}],
                    "thickness": 0.3,
                    "isOuter": True,
                    "source": "auto",
                },
                {
                    "id": "W_L",
                    "polygon": [{"x": 0.0, "z": 0.0}, {"x": 0.3, "z": 0.0}, {"x": 0.3, "z": 6.0}, {"x": 0.0, "z": 6.0}],
                    "thickness": 0.3,
                    "isOuter": True,
                    "source": "auto",
                },
                {
                    "id": "W_R",
                    "polygon": [{"x": 7.7, "z": 0.0}, {"x": 8.0, "z": 0.0}, {"x": 8.0, "z": 6.0}, {"x": 7.7, "z": 6.0}],
                    "thickness": 0.3,
                    "isOuter": True,
                    "source": "auto",
                },
                {
                    "id": "W_FALSE_POSITIVE",
                    "polygon": [{"x": 3.85, "z": 0.3}, {"x": 4.15, "z": 0.3}, {"x": 4.15, "z": 5.7}, {"x": 3.85, "z": 5.7}],
                    "thickness": 0.3,
                    "isOuter": False,
                    "disabled": True,
                    "status": "disabled",
                    "source": "auto",
                },
                {
                    "id": "MW1",
                    "polygon": [{"x": 5.85, "z": 0.3}, {"x": 6.15, "z": 0.3}, {"x": 6.15, "z": 5.7}, {"x": 5.85, "z": 5.7}],
                    "thickness": 0.3,
                    "isOuter": False,
                    "status": "confirmed",
                    "source": "manual",
                },
            ],
            "rooms": [],
            "doors": [
                {
                    "id": "D1",
                    "x": 2.0,
                    "z": 0.15,
                    "width": 1.2,
                    "height": 2.1,
                    "rotationY": 0.0,
                    "doorRole": "building_exit",
                    "isExit": True,
                    "status": "confirmed",
                }
            ],
            "windows": [],
            "stairs": [],
            "elevators": [],
        }
        env = PlanSimulationEnvironment(plan)
        dis_gx, dis_gz = env.world_to_grid(4.0, 3.0)
        man_gx, man_gz = env.world_to_grid(6.0, 3.0)
        self.assertFalse(env.wall_mask[dis_gz, dis_gx], "Disabled wall should not appear in wall_mask")
        self.assertTrue(env.passable_mask[dis_gz, dis_gx], "Disabled wall corridor must stay walkable")
        self.assertTrue(env.wall_mask[man_gz, man_gx], "Manual wall must seal wall_mask")
        self.assertFalse(env.passable_mask[man_gz, man_gx], "Manual wall must block walking")


if __name__ == "__main__":
    unittest.main()
