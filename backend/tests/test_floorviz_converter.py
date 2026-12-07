from pathlib import Path
import math
import unittest

import ezdxf

from services.floorviz_converter import Point, Segment, Wall, floorviz_converter


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FloorVizConverterTest(unittest.TestCase):
    def test_builtin_dxf_recovers_semantic_building(self) -> None:
        source = PROJECT_ROOT / "frontend" / "public" / "samples" / "firesafe-floor.dxf"
        result = floorviz_converter.convert(source.read_bytes(), source.name)

        self.assertEqual(result["schema"], "firesafe-semantic-model@2")
        self.assertEqual(result["metadata"]["wallCenterlines"], 11)
        self.assertEqual(result["metadata"]["doorCount"], 2)
        self.assertEqual(result["metadata"]["roomCount"], 6)
        self.assertEqual(result["metadata"]["floorCount"], 1)
        self.assertEqual(result["devices"], [])
        self.assertEqual(result["source"]["scaleSource"], "inferred")
        self.assertAlmostEqual(result["source"]["scaleToMeters"], 0.001)
        self.assertAlmostEqual(result["bounds"]["maxX"] - result["bounds"]["minX"], 24.0, places=2)
        self.assertEqual(
            [room["label"] for room in result["rooms"]],
            ["CLASSROOM-101", "LAB-102", "OFFICE-103", "CLASSROOM-104", "LAB-105", "STUDIO-106"],
        )
        self.assertTrue(all(door["dimensions"]["width"] == 1.5 for door in result["doors"]))

    def test_explicit_scale_overrides_auto_inference(self) -> None:
        source = PROJECT_ROOT / "frontend" / "public" / "samples" / "firesafe-floor.dxf"
        result = floorviz_converter.convert(source.read_bytes(), source.name, scale=0.01)

        self.assertEqual(result["source"]["scaleSource"], "manual")
        self.assertAlmostEqual(result["source"]["scaleToMeters"], 0.01)
        self.assertAlmostEqual(result["bounds"]["maxX"] - result["bounds"]["minX"], 240.0, places=2)
        self.assertIn("用户指定", " ".join(result["warnings"]))
        self.assertGreaterEqual(result["processingTimeMs"], 0)

    def test_auto_scale_can_be_disabled(self) -> None:
        source = PROJECT_ROOT / "frontend" / "public" / "samples" / "firesafe-floor.dxf"
        result = floorviz_converter.convert(source.read_bytes(), source.name, auto_scale=False)

        self.assertEqual(result["source"]["scaleSource"], "default")
        self.assertAlmostEqual(result["source"]["scaleToMeters"], 1.0)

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
        opening = {
            "kind": "window",
            "x1": 4.4,
            "y1": 0.0,
            "x2": 5.6,
            "y2": 0.0,
            "width": 1.2,
            "source": "segment",
        }
        wall_boxes, _, windows = floorviz_converter._build_boxes([wall], [opening])

        opening_pieces = [box for box in wall_boxes if 4.3 <= box["position"]["x"] <= 5.7]
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(opening_pieces), 2)
        self.assertEqual(sorted(box["dimensions"]["height"] for box in opening_pieces), [0.9, 0.9])
        self.assertAlmostEqual(windows[0]["sillHeight"], 0.9)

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
        openings = floorviz_converter._detect_openings(doors, [], [], walls)
        _, door_boxes, _ = floorviz_converter._build_boxes(walls, openings)

        self.assertEqual(len(door_boxes), 2)
        self.assertTrue(all(door.get("isExit") is False for door in door_boxes))
        self.assertTrue(all("leaf" in door for door in door_boxes))

    def test_wall_split_at_perpendicular_junction(self) -> None:
        walls = [
            Wall(Point(0, 5), Point(20, 5), 0.2, 3.0, 1.0, True),
            Wall(Point(10, 0), Point(10, 10), 0.2, 3.0, 1.0, True),
        ]
        split = floorviz_converter._split_walls_at_junctions(walls)

        self.assertEqual(len(split), 4)
        self.assertEqual(sorted(round(wall.length, 3) for wall in split), [5.0, 5.0, 10.0, 10.0])

    def test_corner_extension_closes_wall_faces(self) -> None:
        walls = [
            Wall(Point(0, 0), Point(10, 0), 0.2, 3.0, 1.0, True),
            Wall(Point(10, 0), Point(10, 10), 0.2, 3.0, 1.0, True),
        ]
        extensions = floorviz_converter._compute_wall_extensions(walls)
        extended = floorviz_converter._apply_extensions(walls, extensions)

        horizontal, vertical = extended
        self.assertAlmostEqual(horizontal.end.x, 10.1, places=3)
        self.assertAlmostEqual(vertical.start.y, -0.1, places=3)

    def test_room_area_is_net_of_wall_thickness(self) -> None:
        walls = [
            Wall(Point(0, 0), Point(10, 0), 0.2, 3.0, 1.0, True),
            Wall(Point(10, 0), Point(10, 10), 0.2, 3.0, 1.0, True),
            Wall(Point(10, 10), Point(0, 10), 0.2, 3.0, 1.0, True),
            Wall(Point(0, 10), Point(0, 0), 0.2, 3.0, 1.0, True),
        ]
        rooms = floorviz_converter._detect_rooms(walls, [])

        self.assertEqual(len(rooms), 1)
        self.assertAlmostEqual(rooms[0]["area"], 9.8 * 9.8, places=2)
        self.assertAlmostEqual(rooms[0]["grossArea"], 100.0, places=2)

    def test_arc_door_span_comes_from_hinge_and_closed_end(self) -> None:
        walls = [
            Wall(Point(0, 7), Point(6.5, 7), 0.2, 3.0, 1.0, False),
            Wall(Point(9.5, 7), Point(14, 7), 0.2, 3.0, 1.0, False),
        ]
        arcs = [
            {
                "center": Point(8, 7),
                "radius": 1.5,
                "startAngle": math.radians(180),
                "endAngle": math.radians(270),
                "layer": "A-DOOR",
            }
        ]
        openings = floorviz_converter._detect_openings([], [], arcs, walls)
        wall_boxes, doors, _ = floorviz_converter._build_boxes(walls, openings)

        self.assertEqual(len(doors), 1)
        self.assertAlmostEqual(doors[0]["dimensions"]["width"], 1.5)
        self.assertEqual(doors[0]["source"], "arc")
        # Door sits in the gap between the two wall stubs, so walls stay untouched.
        self.assertEqual(len(wall_boxes), 2)

    def test_lwpolyline_bulge_is_tessellated_into_arc_segments(self) -> None:
        document = ezdxf.new()
        modelspace = document.modelspace()
        modelspace.add_lwpolyline(
            [(0, 0, 0.8), (2, 0, 0.0)],
            format="xyb",
            dxfattribs={"layer": "A-WALL"},
        )
        segments, _, _ = floorviz_converter._extract(modelspace, 1.0)

        self.assertGreaterEqual(len(segments), 8)
        self.assertTrue(all(segment.entity_type == "LWPOLYLINE" for segment in segments))


if __name__ == "__main__":
    unittest.main()
