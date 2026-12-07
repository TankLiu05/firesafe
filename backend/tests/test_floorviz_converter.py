from pathlib import Path
import unittest

from services.floorviz_converter import Point, Segment, Wall, floorviz_converter


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FloorVizConverterTest(unittest.TestCase):
    def test_builtin_dxf_recovers_semantic_building(self) -> None:
        source = PROJECT_ROOT / "frontend" / "public" / "samples" / "firesafe-floor.dxf"
        result = floorviz_converter.convert(source.read_bytes(), source.name)

        self.assertEqual(result["schema"], "firesafe-semantic-model@1")
        self.assertEqual(result["metadata"]["wallCenterlines"], 11)
        self.assertEqual(result["metadata"]["doorCount"], 2)
        self.assertEqual(result["metadata"]["roomCount"], 6)
        self.assertEqual(
            [room["label"] for room in result["rooms"]],
            ["CLASSROOM-101", "LAB-102", "OFFICE-103", "CLASSROOM-104", "LAB-105", "STUDIO-106"],
        )

    def test_long_wall_does_not_pair_with_short_parallel_fragment(self) -> None:
        segments = [
            Segment(Point(0, 0), Point(10, 0), "A-WALL", "LINE"),
            Segment(Point(0, 0.2), Point(10, 0.2), "A-WALL", "LINE"),
            Segment(Point(0, 0.1), Point(0.3, 0.1), "A-WALL", "LINE"),
        ]
        walls = floorviz_converter._detect_walls(segments, explicit=True)
        paired = [wall for wall in walls if wall.paired]

        self.assertEqual(len(paired), 1)
        self.assertAlmostEqual(paired[0].length, 10.0)
        self.assertAlmostEqual(paired[0].thickness, 0.2)

    def test_window_keeps_sill_and_header_wall_geometry(self) -> None:
        wall = Wall(Point(0, 0), Point(10, 0), 0.2, 3.0, 1.0, True)
        wall_boxes, _, windows = floorviz_converter._build_boxes(
            [wall],
            {0: [{"kind": "window", "t": 0.5, "width": 1.2}]},
        )

        opening_pieces = [box for box in wall_boxes if 4.3 <= box["position"]["x"] <= 5.7]
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(opening_pieces), 2)
        self.assertEqual(sorted(box["dimensions"]["height"] for box in opening_pieces), [0.9, 0.9])

    def test_furniture_lines_become_low_non_structural_boxes(self) -> None:
        furniture = floorviz_converter._build_furniture([
            Segment(Point(1, 1), Point(2.2, 1), "A-FURN", "LINE"),
            Segment(Point(2.2, 1), Point(2.2, 1.6), "A-FURN", "LINE"),
        ])

        self.assertEqual(len(furniture), 2)
        self.assertTrue(all(item["type"] == "furniture" for item in furniture))
        self.assertTrue(all(item["dimensions"]["height"] == 0.5 for item in furniture))

    def test_detected_doors_are_not_automatically_classified_as_exits(self) -> None:
        walls = [
            Wall(Point(0, 0), Point(10, 0), 0.2, 3.0, 1.0, True),
            Wall(Point(0, 8), Point(10, 8), 0.2, 3.0, 1.0, True),
            Wall(Point(0, 0), Point(0, 8), 0.2, 3.0, 1.0, True),
            Wall(Point(10, 0), Point(10, 8), 0.2, 3.0, 1.0, True),
            Wall(Point(0, 4), Point(10, 4), 0.2, 3.0, 1.0, True),
        ]
        doors = [
            Segment(Point(4, 0), Point(4, 0.9), "A-DOOR", "LINE"),
            Segment(Point(6, 4), Point(6, 4.9), "A-DOOR", "LINE"),
        ]
        openings = floorviz_converter._detect_openings(doors, [], walls)
        _, door_boxes, _ = floorviz_converter._build_boxes(walls, openings)

        self.assertEqual(len(door_boxes), 2)
        self.assertTrue(all("isExit" not in door for door in door_boxes))


if __name__ == "__main__":
    unittest.main()
