import io
import math
import unittest
from pathlib import Path

import ezdxf

from services.floorviz_converter import floorviz_converter
from services.wall_graph import build_plan


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class WallGraphTest(unittest.TestCase):
    def _sample_result(self) -> dict:
        source = PROJECT_ROOT / "frontend" / "public" / "samples" / "firesafe-floor.dxf"
        return floorviz_converter.convert(source.read_bytes(), source.name)

    def test_plan_is_generated_for_builtin_dxf(self) -> None:
        result = self._sample_result()
        plan = result["plan"]

        self.assertIsNotNone(plan)
        self.assertEqual(plan["schema"], "firesafe-plan@1")
        self.assertEqual(plan["unit"], "meter")
        self.assertGreater(plan["tolerance"], 0)
        self.assertEqual(len(plan["walls"]), 17)
        self.assertGreaterEqual(len(plan["wallPolygons"]), 1)
        self.assertEqual(len(plan["doors"]), 2)
        self.assertEqual(len(plan["windows"]), 0)
        self.assertEqual(len(plan["rooms"]), 6)
        self.assertEqual(plan["graph"]["stats"]["wallCount"], 17)
        self.assertEqual(plan["graph"]["stats"]["components"], 1)
        self.assertGreaterEqual(plan["graph"]["stats"]["openingCount"], 2)

    def test_wall_edges_reference_shared_nodes(self) -> None:
        plan = self._sample_result()["plan"]
        node_ids = {node["id"] for node in plan["graph"]["nodes"]}
        for edge in plan["graph"]["edges"]:
            self.assertIn(edge["from"], node_ids)
            self.assertIn(edge["to"], node_ids)

    def test_door_gap_between_walls_is_reported_as_opening(self) -> None:
        document = ezdxf.new("R2010")
        document.header["$INSUNITS"] = 4  # mm
        modelspace = document.modelspace()
        wall = {"layer": "A-WALL"}
        modelspace.add_lwpolyline([(0, 0), (10000, 0), (10000, 8000), (0, 8000)], close=True, dxfattribs=wall)
        modelspace.add_line((5000, 0), (5000, 3000), dxfattribs=wall)
        modelspace.add_line((5000, 4000), (5000, 8000), dxfattribs=wall)
        modelspace.add_arc(center=(5000, 3000), radius=1000, start_angle=0, end_angle=90, dxfattribs={"layer": "A-DOOR"})

        stream = io.StringIO()
        document.write(stream)
        result = floorviz_converter.convert(stream.getvalue().encode("utf-8"), "synthetic.dxf")
        plan = result["plan"]

        self.assertEqual(len(plan["doors"]), 1)
        self.assertAlmostEqual(plan["doors"][0]["width"], 1.0, places=2)
        self.assertGreaterEqual(plan["graph"]["stats"]["openingCount"], 1)
        openings = plan["graph"]["openings"]
        door_gap = [opening for opening in openings if 0.5 <= opening["width"] <= 1.5]
        self.assertTrue(door_gap)
        self.assertAlmostEqual(door_gap[0]["width"], 1.0, places=2)
        self.assertEqual(door_gap[0]["doorId"], plan["doors"][0]["id"])

    def test_rejects_opening_candidates_across_walls_and_between_offset_wall_ends(self) -> None:
        def wall(x, z, width, angle=0.0):
            return {
                "position": {"x": x, "y": 1.5, "z": z},
                "dimensions": {"width": width, "height": 3.0, "depth": 0.2},
                "rotationY": angle,
            }

        bounds = {"minX": 0, "maxX": 6, "minZ": -2, "maxZ": 2}
        left, right = wall(1, 0, 2), wall(5, 0, 2)
        self.assertEqual(len(build_plan({"walls": [left, right], "bounds": bounds})["graph"]["openings"]), 1)

        for walls in ([left, right, wall(3.4, 0, 4, math.pi / 2)], [left, wall(5, 0.6, 2)]):
            self.assertFalse(build_plan({"walls": walls, "bounds": bounds})["graph"]["openings"])

    def test_plan_handles_empty_semantic_model(self) -> None:
        plan = build_plan({"walls": [], "doors": [], "windows": [], "rooms": [], "bounds": {}})

        self.assertEqual(plan["schema"], "firesafe-plan@1")
        self.assertEqual(plan["walls"], [])
        self.assertTrue(plan["warnings"])

    def test_plan_wall_polygon_has_four_corners(self) -> None:
        plan = self._sample_result()["plan"]
        wall = plan["walls"][0]

        self.assertEqual(len(wall["polygon"]), 4)
        self.assertGreater(wall["thickness"], 0)
        self.assertIn("confidence", wall)
        self.assertTrue(0.0 <= wall["confidence"] <= 1.0)
        self.assertIn(wall["source"], {"auto"})

    def test_collinear_merge_updates_from_node_when_middle_node_is_start(self) -> None:
        def wall(x, z, width, angle=0.0):
            return {
                "position": {"x": x, "y": 1.5, "z": z},
                "dimensions": {"width": width, "height": 3.0, "depth": 0.2},
                "rotationY": angle,
            }

        # Two collinear wall stubs sharing middle node x=5 with opposite directions:
        # edge 1 goes 5 -> 0 (from == middle), edge 2 goes 5 -> 10 (from == middle).
        semantic = {
            "walls": [wall(2.5, 0, 5.0, math.pi), wall(7.5, 0, 5.0, 0.0)],
            "doors": [],
            "windows": [],
            "rooms": [],
            "bounds": {"minX": 0, "maxX": 10, "minZ": -1, "maxZ": 1},
        }
        plan = build_plan(semantic)
        edges = plan["graph"]["edges"]
        nodes = {node["id"]: (node["x"], node["z"]) for node in plan["graph"]["nodes"]}

        self.assertEqual(len(edges), 1)
        merged = edges[0]
        self.assertNotEqual(merged["from"], merged["to"])
        self.assertEqual(nodes[merged["from"]], (merged["start"]["x"], merged["start"]["z"]))
        self.assertEqual(nodes[merged["to"]], (merged["end"]["x"], merged["end"]["z"]))
        self.assertEqual(sorted([(merged["start"]["x"], merged["start"]["z"]), (merged["end"]["x"], merged["end"]["z"])]), [(0.0, 0.0), (10.0, 0.0)])

    def test_classifies_stair_exit_elevator_door_and_room_doors(self) -> None:
        source = PROJECT_ROOT / "library-read-w8gxpvqj" / "120户型图(1).dxf"
        if not source.exists():
            self.skipTest("Sample Tianzheng DXF not present")
        plan = floorviz_converter.convert(source.read_bytes(), source.name)["plan"]
        stats = plan["graph"]["stats"]

        self.assertEqual(stats["stairExitCount"], 2)
        self.assertEqual(stats["elevatorDoorCount"], 1)
        self.assertEqual(stats["roomDoorCount"], 18)
        stair_exits = [door for door in plan["doors"] if door["doorRole"] == "stair_exit"]
        self.assertTrue(all(door["isExit"] and door["stairId"] == "ST1" for door in stair_exits))
        elevator_doors = [door for door in plan["doors"] if door["doorRole"] == "elevator_door"]
        self.assertTrue(all(not door["isExit"] and door["elevatorId"] == "EL1" for door in elevator_doors))


if __name__ == "__main__":
    unittest.main()
