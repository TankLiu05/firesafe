from pathlib import Path
from base64 import b64encode
from io import StringIO
import math
import unittest

import ezdxf
from ezdxf.entities import DXFTagStorage
from ezdxf.lldxf.extendedtags import ExtendedTags

from services.floorviz_converter import Point, Segment, Wall, floorviz_converter


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FloorVizConverterTest(unittest.TestCase):
    def test_reads_closed_wall_outline_and_avoids_duplicate_centerline(self) -> None:
        document = ezdxf.new()
        document.units = 4
        layout = document.modelspace()
        attrs = {"layer": "A-WALL"}
        outline = [(0, 0), (6000, 0), (6000, 400), (0, 400)]
        polyline = layout.add_lwpolyline(outline, close=True, dxfattribs=attrs)
        layout.add_line((0, 200), (6000, 200), dxfattribs=attrs)
        layout.add_hatch(dxfattribs=attrs).paths.add_polyline_path(outline, is_closed=True)
        layout.add_hatch(dxfattribs=attrs).paths.add_polyline_path(
            [(0, 3000), (4000, 3000), (4000, 3200), (0, 3200)], is_closed=True
        )
        stream = StringIO()
        document.write(stream)

        result = floorviz_converter.convert(stream.getvalue().encode(), "wall-outlines.dxf")

        self.assertEqual(result["metadata"]["wallCenterlines"], 2)
        self.assertEqual(sorted(wall["dimensions"]["depth"] for wall in result["walls"]), [0.2, 0.4])
        first = next(wall for wall in result["walls"] if wall["dimensions"]["depth"] == 0.4)
        self.assertEqual(first["recognition"]["method"], "closed_outline")
        self.assertEqual(first["recognition"]["sourceHandle"], polyline.dxf.handle)
        self.assertEqual(len(ezdxf.read(StringIO(result["previewDxf"])).modelspace().query('LINE[layer=="WALL"]')), 8)

    def test_recovers_door_host_from_surviving_endpoint_and_preserves_wall_height(self) -> None:
        document = ezdxf.new()
        document.units = 4
        layout = document.modelspace()

        def add_custom(tags):
            entity = DXFTagStorage.load(ExtendedTags.from_text(tags), document)
            layout.add_entity(entity)
            return entity.dxf.handle

        def add_wall(geometry):
            data = b64encode(geometry.encode("utf-16le")).decode()
            return add_custom(f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n39\n3200\n300\n{data}\n")

        add_wall("0,5000,0,0,0,0,100,100")
        host = add_wall("2000,2000,0,0,0,0,100,100")
        door = add_custom(
            "0\nTCH_OPENING\n100\nAcDbEntity\n8\nWINDOW\n100\nTDbOpening\n"
            "1\nsliding_door\n10\n2000\n20\n650\n30\n0\n11\n2300\n21\n650\n"
            f"40\n800\n41\n2000\n330\n{host}\n"
        )
        stream = StringIO()
        document.write(stream)
        data = stream.getvalue().encode()

        result = floorviz_converter.convert(data, "door-anchor.dxf")

        restored, = result["doors"]
        self.assertEqual(restored["sourceHandle"], door)
        self.assertEqual(restored["wallHandle"], host)
        self.assertEqual(restored["wallMatch"], "tianzheng_door_anchor")
        self.assertEqual(restored["doorMotion"], "sliding")
        header, = [wall for wall in result["walls"] if wall["dimensions"]["height"] == 1.2]
        self.assertEqual(header["position"], {"x": 2.0, "y": 2.6, "z": -0.65})
        self.assertEqual(header["recognition"]["heightSource"], "drawing")

        overridden = floorviz_converter.convert(data, "door-anchor.dxf", wall_height=3.5)
        self.assertTrue(all(wall["recognition"]["heightSource"] == "configured" for wall in overridden["walls"]))
        self.assertTrue(any(wall["dimensions"]["height"] == 3.5 for wall in overridden["walls"]))

    def test_tianzheng_opening_types_do_not_depend_on_cad_layer(self) -> None:
        document = ezdxf.new()
        document.units = 4
        layout = document.modelspace()

        def add_custom(tags):
            entity = DXFTagStorage.load(ExtendedTags.from_text(tags), document)
            layout.add_entity(entity)
            return entity

        wall_data = b64encode("0,10000,0,0,0,0,100,100".encode("utf-16le")).decode()
        wall = add_custom(f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n300\n{wall_data}\n")
        slide = document.blocks.new("SAMPLE_PANEL_ARROW")
        slide.add_line((-0.5, 0.6), (0.5, 0.6))
        slide.add_line((-0.2, 0.4), (0.15, 0.4))
        slide.add_line((0.15, 0.4), (0.07, 0.32))
        slide.add_line((0.07, 0.32), (0.07, 0.4))
        swing = document.blocks.new("SAMPLE_PANEL_ARC")
        swing.add_arc((0, 0), 1, 0, 90)
        frame_only = document.blocks.new("SAMPLE_PANEL_FRAME")
        frame_only.add_lwpolyline([(0, 0), (1, 0), (1, 0.1), (0, 0.1)], close=True)

        for x, z, block, kind in (
            (2000, 0, slide.name, "DOOR3D"),
            (4000, 0, swing.name, "DOOR3D"),
            (6000, 900, slide.name, "WIN3D"),
            (8000, 0, frame_only.name, "DOOR3D"),
        ):
            add_custom(
                "0\nTCH_OPENING\n100\nAcDbEntity\n8\nWINDOW\n100\nTDbOpening\n"
                f"1\n{block}\n2\n{kind}\n10\n{x}\n20\n0\n30\n{z}\n11\n{x}\n21\n-300\n"
                f"40\n1000\n41\n1200\n330\n{wall.dxf.handle}\n"
            )
        buffer = StringIO()
        document.write(buffer)

        result = floorviz_converter.convert(buffer.getvalue().encode(), "tianzheng.dxf")

        expected_motion = ["sliding", "swing", "unknown"]
        self.assertEqual([door["doorMotion"] for door in result["doors"]], expected_motion)
        self.assertEqual([door["doorMotion"] for door in result["plan"]["doors"]], expected_motion)
        self.assertEqual(result["metadata"]["windowCount"], 1)
        self.assertEqual(result["windows"][0]["sillHeight"], 0.9)
        self.assertTrue(all(not door["isExit"] for door in result["doors"]))
        sill_positions = [
            wall["position"]["x"] for wall in result["walls"]
            if wall["dimensions"]["height"] == 0.9 and wall["position"]["y"] == 0.45
        ]
        self.assertEqual(sill_positions, [6.0])

    def test_tianzheng_wall_axis_fills_missing_wall_without_duplicate_or_dashed_lines(self) -> None:
        document = ezdxf.new()
        document.units = 4
        document.layers.new("DOTE", dxfattribs={"color": 1})
        document.linetypes.new("AXIS_DASHED", dxfattribs={"pattern": [100, 75, -25]})
        layout = document.modelspace()
        native_spans = [(0, 0, 0, 3000), (0, 4000, 0, 0), (4000, 4000, 0, 3000)]
        for x1, x2, y1, y2 in [*native_spans, (0, 0, 3000, 3000)]:
            geometry = f"{x1},{x2},{y1},{y2},0,0,100,100"
            data = b64encode(geometry.encode("utf-16le")).decode()
            tags = f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n300\n{data}\n"
            layout.add_entity(DXFTagStorage.load(ExtendedTags.from_text(tags), document))
        for x1, x2, y1, y2 in [*native_spans, (0, 4000, 3000, 3000), (2000, 4000, 3000, 3000)]:
            layout.add_line((x1, y1), (x2, y2), dxfattribs={"layer": "DOTE"})
        layout.add_line((0, 1000), (4000, 1000), dxfattribs={"layer": "DOTE", "linetype": "AXIS_DASHED"})
        layout.add_line((0, 6000), (4000, 6000), dxfattribs={"layer": "DOTE"})
        buffer = StringIO()
        document.write(buffer)

        result = floorviz_converter.convert(buffer.getvalue().encode(), "wall-axes.dxf")

        self.assertEqual(result["metadata"]["wallCenterlines"], 4)
        self.assertTrue(any("DOTE 实线补建 1 段墙" in warning for warning in result["warnings"]))
        restored, = [wall for wall in result["walls"] if wall["confidence"] == 0.65]
        self.assertEqual(restored["position"]["z"], -3.0)
        self.assertGreaterEqual(restored["dimensions"]["width"], 4.0)

    def test_tianzheng_opening_cuts_both_pieces_of_a_split_wall(self) -> None:
        walls = [
            Wall(Point(0, 0), Point(2, 0), 0.2, 3.0, 1, False, source_handle="4A"),
            Wall(Point(2, 0), Point(4, 0), 0.2, 3.0, 1, False, source_handle="4A"),
        ]
        opening = {"kind": "door", "x1": 1.5, "y1": 0, "x2": 2.5, "y2": 0, "width": 1.0, "host": "4A"}

        wall_boxes, doors, _ = floorviz_converter._build_boxes(walls, [opening])

        self.assertEqual(len(doors), 1)
        headers = [wall for wall in wall_boxes if wall["position"]["y"] == 2.55]
        self.assertEqual([wall["position"]["x"] for wall in headers], [1.75, 2.25])
        self.assertEqual([wall["dimensions"]["width"] for wall in headers], [0.5, 0.5])

    def test_tianzheng_objects_recover_without_proxy_graphics(self) -> None:
        document = ezdxf.new()
        document.units = 4
        layout = document.modelspace()

        def add_custom(tags):
            entity = DXFTagStorage.load(ExtendedTags.from_text(tags), document)
            layout.add_entity(entity)
            return entity

        wall_data = b64encode("0,5000,0,0,0,0,125,75".encode("utf-16le")).decode()
        wall = add_custom(f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n300\n{wall_data}\n")
        add_custom(
            "0\nTCH_OPENING\n100\nAcDbEntity\n8\nWINDOW\n100\nTDbOpening\n"
            "2\n\u0024TCHSYS\u0024DOOR3D\n10\n2000\n20\n25\n30\n0\n11\n2000\n21\n-350\n"
            f"40\n900\n41\n2000\n330\n{wall.dxf.handle}\n"
        )
        furniture_block = document.blocks.new("desk")
        furniture_block.add_line((0, 0), (1000, 0))
        add_custom(
            "0\nTCH_BLOCK_INSERT\n100\nAcDbEntity\n8\n0\n100\nAcDbBlockReference\n"
            "2\ndesk\n10\n1000\n20\n1000\n50\n90\n"
        )
        add_custom("0\nTCH_RECTSTAIR\n100\nAcDbEntity\n8\nSTAIR\n")
        buffer = StringIO()
        document.write(buffer)

        result = floorviz_converter.convert(buffer.getvalue().encode(), "tianzheng.dxf")

        self.assertEqual(result["metadata"]["wallCenterlines"], 1)
        self.assertEqual(result["metadata"]["windowCount"], 0)
        door, = result["doors"]
        self.assertEqual(door["dimensions"]["width"], 0.9)
        self.assertEqual(door["dimensions"]["height"], 2.0)
        self.assertFalse(door["isExit"])
        self.assertEqual(len(result["walls"]), 3)
        self.assertEqual(result["furniture"][0]["position"], {"x": 1.0, "y": 0.25, "z": -1.5})
        self.assertIn("TCH_RECTSTAIR × 1", " ".join(result["warnings"]))
        preview = ezdxf.read(StringIO(result["previewDxf"]))
        self.assertEqual({e.dxf.layer for e in preview.modelspace()}, {"WALL", "DOOR", "FURNITURE"})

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

    def test_parallel_window_lines_merge_into_single_window(self) -> None:
        document = ezdxf.new("R2010")
        document.header["$INSUNITS"] = 4  # mm
        layout = document.modelspace()
        layout.add_lwpolyline([(0, 0), (6000, 0), (6000, 4000), (0, 4000)], close=True, dxfattribs={"layer": "A-WALL"})
        # Standard CAD 4-line window symbol across a 200mm wall.
        for y in (-100, -30, 30, 100):
            layout.add_line((2000, y), (3500, y), dxfattribs={"layer": "A-WINDOW"})
        stream = StringIO()
        document.write(stream)

        result = floorviz_converter.convert(stream.getvalue().encode("utf-8"), "window-cluster.dxf")

        self.assertEqual(result["metadata"]["windowCount"], 1)
        win = result["windows"][0]
        self.assertAlmostEqual(win["dimensions"]["width"], 1.5, places=2)
        self.assertTrue(win["attached"])

    def test_gbk_encoded_dxf_preserves_chinese_layers_and_room_labels(self) -> None:
        document = ezdxf.new("R2004")
        document.header["$INSUNITS"] = 4
        layout = document.modelspace()
        layout.add_lwpolyline([(0, 0), (5000, 0), (5000, 4000), (0, 4000)], close=True, dxfattribs={"layer": "墙体"})
        layout.add_text("配电室", dxfattribs={"insert": (2500, 2000), "layer": "文字"})
        stream = StringIO()
        document.write(stream)
        gbk_bytes = stream.getvalue().replace("ANSI_1252", "ANSI_936").encode("gbk")

        result = floorviz_converter.convert(gbk_bytes, "gbk-room.dxf")

        self.assertEqual(result["metadata"]["roomCount"], 1)
        self.assertEqual(result["rooms"][0]["label"], "配电室")

    def test_tianzheng_lwpolyline_staggered_sliding_door_is_recognized(self) -> None:
        document = ezdxf.new()
        document.units = 4
        layout = document.modelspace()
        wall_data = b64encode("0,6000,0,0,0,0,100,100".encode("utf-16le")).decode()
        wall = DXFTagStorage.load(
            ExtendedTags.from_text(f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n300\n{wall_data}\n"),
            document,
        )
        layout.add_entity(wall)
        block = document.blocks.new("STAGGERED_SLIDE")
        block.add_lwpolyline([(-0.5, 0.5), (0.5, 0.5)])
        block.add_lwpolyline([(-0.53, 0.79), (-0.03, 0.79)])
        block.add_lwpolyline([(0.03, 0.69), (0.53, 0.69)])
        opening = DXFTagStorage.load(
            ExtendedTags.from_text(
                "0\nTCH_OPENING\n100\nAcDbEntity\n8\nWINDOW\n100\nTDbOpening\n"
                f"1\nSTAGGERED_SLIDE\n2\nDOOR3D\n10\n3000\n20\n0\n30\n0\n11\n3000\n21\n-300\n40\n1000\n41\n2100\n330\n{wall.dxf.handle}\n"
            ),
            document,
        )
        layout.add_entity(opening)
        stream = StringIO()
        document.write(stream)

        result = floorviz_converter.convert(stream.getvalue().encode("utf-8"), "staggered-slide.dxf")

        self.assertEqual(result["doors"][0]["doorMotion"], "sliding")

    def test_detects_elevator_shaft_with_x_symbol_and_counterweight(self) -> None:
        document = ezdxf.new("R2010")
        document.header["$INSUNITS"] = 4
        layout = document.modelspace()
        layout.add_lwpolyline([(0, 0), (6000, 0), (6000, 5000), (0, 5000)], close=True, dxfattribs={"layer": "A-WALL"})
        # Elevator cabin rectangle + diagonal X + counterweight on EVTR layer.
        layout.add_lwpolyline([(2000, 1400), (3950, 1400), (3950, 2840), (2000, 2840)], close=True, dxfattribs={"layer": "EVTR"})
        layout.add_line((2000, 1400), (3950, 2840), dxfattribs={"layer": "EVTR"})
        layout.add_line((2000, 2840), (3950, 1400), dxfattribs={"layer": "EVTR"})
        layout.add_lwpolyline([(2380, 1050), (3550, 1050), (3550, 1230), (2380, 1230)], close=True, dxfattribs={"layer": "EVTR"})
        stream = StringIO()
        document.write(stream)

        result = floorviz_converter.convert(stream.getvalue().encode("utf-8"), "elevator.dxf")

        self.assertEqual(result["metadata"]["elevatorCount"], 1)
        elevator = result["elevators"][0]
        self.assertAlmostEqual(elevator["dimensions"]["width"], 1.95, places=2)
        self.assertAlmostEqual(elevator["dimensions"]["depth"], 1.44, places=2)
        self.assertTrue(elevator["hasCrossSymbol"])
        self.assertTrue(elevator["hasCounterweight"])
        self.assertAlmostEqual(elevator["rotationY"], 0.0, places=4)
        self.assertFalse(elevator["usableForFireEscape"])
        self.assertEqual(len(result["plan"]["elevators"]), 1)

    def test_recovers_tianzheng_rect_stair_with_steps_and_landing(self) -> None:
        document = ezdxf.new("R2010")
        document.units = 4
        layout = document.modelspace()
        wall_data = b64encode("0,6000,0,0,0,0,100,100".encode("utf-16le")).decode()
        layout.add_entity(
            DXFTagStorage.load(
                ExtendedTags.from_text(f"0\nTCH_WALL\n100\nAcDbEntity\n8\nWALL\n100\nTDbWall\n300\n{wall_data}\n"),
                document,
            )
        )
        stair = DXFTagStorage.load(
            ExtendedTags.from_text(
                "0\nTCH_RECTSTAIR\n100\nAcDbEntity\n8\nSTAIR\n100\nTDbRectStair\n"
                "10\n1500\n20\n4000\n30\n0\n40\n166.67\n41\n2450\n42\n1200\n"
                "43\n270\n44\n1225\n46\n60\n50\n0\n70\n1\n71\n9\n72\n9\n74\n2\n"
            ),
            document,
        )
        layout.add_entity(stair)
        stream = StringIO()
        document.write(stream)

        result = floorviz_converter.convert(stream.getvalue().encode("utf-8"), "stair.dxf")

        self.assertEqual(result["metadata"]["stairCount"], 1)
        st = result["stairs"][0]
        self.assertEqual(st["flights"], 2)
        self.assertEqual(st["stepsFirst"], 9)
        self.assertAlmostEqual(st["dimensions"]["width"], 2.45, places=2)
        self.assertAlmostEqual(st["dimensions"]["depth"], 3.36, places=2)
        self.assertTrue(st["usableForFireEscape"])
        self.assertEqual(len(result["plan"]["stairs"]), 1)
        self.assertNotIn("TCH_RECTSTAIR", " ".join(result["warnings"]))


if __name__ == "__main__":
    unittest.main()
