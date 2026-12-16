import math
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf.math import Matrix44

from arch2struct.dxf import read_drawing
from arch2struct.elevation import match_elevation, read_elevation
from arch2struct.frame import build_frame_model
from arch2struct.plan import read_plan
from examples.make_dxf_pair import make_elevation, make_plan


class DxfWorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _view(self, document, **options):
        path = self.folder / "fixture.dxf"
        document.saveas(path)
        return read_drawing(path, **options)

    def test_readers_match_and_extrude_the_demo(self):
        plan = read_plan(self._view(make_plan()))
        elevation = read_elevation(self._view(make_elevation()))
        self.assertEqual([(grid.label, grid.coordinate) for grid in plan.grids[:3]],
                         [("A", 0.0), ("B", 4.2), ("C", 9.5)])
        self.assertEqual((len(plan.columns), len(plan.beams), len(plan.walls)), (6, 7, 1))
        self.assertEqual(match_elevation(plan.grids, elevation.grids).axis, "x")
        self.assertEqual([level.elevation for level in elevation.levels], [0, 3.2, 6.65])
        model = build_frame_model(
            plan.grids, plan.columns, plan.beams, elevation.levels, material="4000Psi",
            beam_depths={beam.id: 0.5 for beam in plan.beams}, beam_levels=["FFL 2", "Roof"],
        )
        self.assertEqual((len(model["nodes"]), len(model["columns"]), len(model["beams"])), (18, 12, 14))
        self.assertEqual([(item["width"], item["depth"]) for item in model["sections"]], [(0.3, 0.4), (0.25, 0.5)])
        self.assertEqual(model["slabs"], [])

    def test_rotated_grid_keeps_its_labels_and_physical_dimensions(self):
        document = make_plan()
        rotation = Matrix44.z_rotate(math.radians(15))
        for entity in document.modelspace():
            entity.transform(rotation)
        plan = read_plan(self._view(document))
        self.assertAlmostEqual(plan.rotation_deg, 15, places=5)
        self.assertEqual([grid.label for grid in plan.grids], ["A", "B", "C", "1", "2"])
        self.assertEqual((len(plan.columns), len(plan.beams)), (6, 7))

    def test_off_grid_column_retains_original_center_and_suggested_joint(self):
        document = make_plan()
        for entity in document.modelspace().query('LWPOLYLINE HATCH[layer=="COLUMN"]'):
            entity.translate(380, 0, 0)
        plan = read_plan(self._view(document))
        column = plan.columns[0]
        self.assertAlmostEqual(column.x, 0.38)
        self.assertEqual((column.x_grid, column.y_grid), ("GX01", "GY01"))
        self.assertIn("Off grid", column.review)
        self.assertEqual(plan.beams, [])

    def test_detects_hatches_and_open_polyline_beam_edges(self):
        document = make_plan()
        space = document.modelspace()
        for polyline in list(space.query('LWPOLYLINE[layer=="COLUMN"]')):
            space.delete_entity(polyline)
        for line in list(space.query('LINE[layer=="BEAM"]')):
            space.add_lwpolyline([line.dxf.start.xy, line.dxf.end.xy], dxfattribs={"layer": "BEAM"})
            space.delete_entity(line)
        plan = read_plan(self._view(document))
        self.assertEqual((len(plan.columns), len(plan.beams)), (6, 7))

    def test_wall_faces_may_be_offset_from_the_grid_centerline(self):
        document = make_plan()
        for line in document.modelspace().query('LINE[layer=="WALL"]'):
            line.translate(0, 130, 0)
        plan = read_plan(self._view(document))
        self.assertEqual(len(plan.walls), 1)
        self.assertAlmostEqual(plan.walls[0].offset_m, 0.13)

    def test_title_block_units_and_plot_scale_are_independent(self):
        document = ezdxf.new(units=0)
        document.modelspace().add_line((0, 0), (50, 0))
        layout = document.layout()
        layout.add_mtext("All dimensions in mm\nSCALE 1:100")
        full_size = self._view(document)
        self.assertAlmostEqual(full_size.lines[0].length, 0.05)
        self.assertIn("plotting scale", full_size.warnings[0])
        paper_sized = self._view(document, use_title_scale=True)
        self.assertAlmostEqual(paper_sized.lines[0].length, 5)
        self.assertAlmostEqual(self._view(document, unit="m").lines[0].length, 50)

    def test_unitless_scale_note_does_not_grant_drawing_units(self):
        document = ezdxf.new(units=0)
        document.modelspace().add_text("Scale 1:100")
        with self.assertRaisesRegex(ValueError, "Drawing units are unknown"):
            self._view(document)

    def test_crop_keeps_one_view_and_resolves_grid_layer_zero_in_a_block(self):
        document = make_plan()
        block = document.blocks.new("GRID_MARK")
        block.add_circle((0, 0), 180)
        block.add_text("Z", height=100)
        document.modelspace().add_blockref("GRID_MARK", (20000, 0), dxfattribs={"layer": "GRID"})
        full = self._view(document)
        self.assertIn(("Z", "GRID"), {(text.value, text.layer) for text in full.texts})
        cropped = self._view(document, crop=(-900, -900, 10500, 5700))
        self.assertEqual(len(read_plan(cropped).grids), 5)
        self.assertNotIn("Z", {text.value for text in cropped.texts})

    def test_mirrored_match_and_spacing_conflict(self):
        plan = read_plan(self._view(make_plan()))
        elevation = read_elevation(self._view(make_elevation()))
        mirrored = [replace(grid, coordinate=13 - grid.coordinate) for grid in elevation.grids]
        match = match_elevation(plan.grids, mirrored)
        self.assertEqual((match.axis, match.mirrored, match.review), ("x", True, ""))
        distorted = [replace(grid, coordinate=0.2 * grid.coordinate) for grid in elevation.grids]
        self.assertIn("spacing", match_elevation(plan.grids, distorted).review)

    def test_elevation_uses_bubbles_when_grid_lines_are_missing(self):
        plan = read_plan(self._view(make_plan()))
        document = make_elevation()
        for line in list(document.modelspace().query('LINE[layer=="GRID"]')):
            document.modelspace().delete_entity(line)
        elevation = read_elevation(self._view(document))
        self.assertEqual(match_elevation(plan.grids, elevation.grids).axis, "x")
        self.assertTrue(all(grid.review for grid in elevation.grids))

    def test_name_only_markers_and_explicit_unit_suffix_are_retained(self):
        document = make_elevation()
        space = document.modelspace()
        space.add_text("Roof plant", dxfattribs={"layer": "LEVEL"}).set_placement((16000, 9000))
        space.add_mtext("Parapet +7150 mm", dxfattribs={"layer": "LEVEL", "insert": (-1600, 7150)})
        levels = read_elevation(self._view(document)).levels
        plant = next(level for level in levels if level.label == "Roof plant")
        parapet = next(level for level in levels if level.label == "Parapet")
        self.assertFalse(plant.include)
        self.assertIsNone(plant.elevation)
        self.assertFalse(parapet.include)
        self.assertAlmostEqual(parapet.elevation, 7.15)

    def test_review_requires_material_and_beam_depth(self):
        plan = read_plan(self._view(make_plan()))
        elevation = read_elevation(self._view(make_elevation()))
        for material, error in (("", "material"), ("4000Psi", "positive depth")):
            with self.subTest(material=material), self.assertRaisesRegex(ValueError, error):
                build_frame_model(plan.grids, plan.columns, plan.beams, elevation.levels,
                                  material=material, beam_depths={}, beam_levels=["Roof"])


if __name__ == "__main__":
    unittest.main()
