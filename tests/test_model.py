import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from arch2struct.model import SCHEMA_PATH, ModelValidationError, load_model, node_positions, validate_model


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-storey-frame.json"


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.model = load_model(EXAMPLE)

    def test_schema_and_example(self):
        Draft202012Validator.check_schema(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
        positions = node_positions(self.model)
        self.assertEqual(positions["N01"], (0, 0, 0))
        self.assertEqual(positions["N11"], (0, 0, 3.4))

    def test_duplicate_ids_and_near_coincident_nodes(self):
        self.model["nodes"].extend([
            {"id": "N01", "x": 20, "y": 20, "level_id": "Base"},
            {"id": "N07", "x": -0.0000004, "y": 0.0000004, "level_id": "Base"},
        ])
        with self.assertRaises(ModelValidationError) as result:
            validate_model(self.model)
        self.assertIn("/nodes/18/id: duplicate ID", str(result.exception))
        self.assertIn("/nodes/19: node 'N07' is coincident with 'N01'", str(result.exception))

    def test_close_nodes_beyond_euclidean_tolerance_are_distinct(self):
        self.model["nodes"].append(
            {"id": "N07", "x": 0.0000008, "y": 0.0000008, "level_id": "Base"}
        )
        validate_model(self.model)

    def test_member_requires_exactly_two_distinct_endpoints(self):
        for endpoints in (["N11"], ["N11", "N11"], ["N11", "N12", "N13"]):
            with self.subTest(endpoints=endpoints):
                self.model["beams"][0]["node_ids"] = endpoints
                with self.assertRaisesRegex(ModelValidationError, "/beams/0/node_ids"):
                    validate_model(self.model)

    def test_unknown_references_are_reported_together(self):
        self.model["nodes"][0]["level_id"] = "Missing"
        self.model["beams"][0]["node_ids"][1] = "Missing"
        self.model["columns"][0]["section_id"] = "Missing"
        with self.assertRaises(ModelValidationError) as result:
            validate_model(self.model)
        for message in (
            "/nodes/0/level_id: unknown level",
            "/beams/0/node_ids/1: unknown node",
            "/columns/0/section_id: unknown section",
        ):
            self.assertIn(message, str(result.exception))

    def test_reversed_endpoints_still_duplicate_an_existing_member(self):
        self.model["beams"].append({"id": "Duplicate", "node_ids": ["N12", "N11"], "section_id": "B300x500"})
        with self.assertRaisesRegex(ModelValidationError, "duplicates frame connectivity at /beams/0"):
            validate_model(self.model)

    def test_beams_follow_grid_and_columns_stack(self):
        self.model["beams"][0]["node_ids"] = ["N11", "N15"]
        self.model["columns"][0]["node_ids"] = ["N01", "N12"]
        with self.assertRaises(ModelValidationError) as result:
            validate_model(self.model)
        self.assertIn("/beams/0/node_ids: a beam must follow a grid line", str(result.exception))
        self.assertIn("/columns/0/node_ids: a column must be vertical", str(result.exception))

    def test_grid_positions_and_level_elevations_are_distinct(self):
        self.model["grids"]["x"][1]["coordinate"] = 0
        self.model["levels"][1]["elevation"] = 0
        with self.assertRaises(ModelValidationError) as result:
            validate_model(self.model)
        self.assertIn("/grids/x/1/coordinate", str(result.exception))
        self.assertIn("/levels/1/elevation", str(result.exception))

    def test_section_kind_must_match_element(self):
        self.model["columns"][0]["section_id"] = "S150"
        with self.assertRaisesRegex(ModelValidationError, "/columns/0/section_id:.*must have kind"):
            validate_model(self.model)

    def test_section_dimensions_are_required_and_kind_specific(self):
        del self.model["sections"][0]["depth"]
        self.model["sections"][2]["width"] = 0.3
        with self.assertRaises(ModelValidationError) as result:
            validate_model(self.model)
        self.assertIn("/sections/0: 'depth' is a required property", str(result.exception))
        self.assertIn("/sections/2: Unevaluated properties are not allowed", str(result.exception))

    def test_slab_requires_simple_perimeter_on_one_level(self):
        for perimeter, error in (
            (["N11", "N15", "N12", "N14"], "perimeter must be simple"),
            (["N11", "N12", "N25", "N14"], "vertices must be on one level"),
            (["N11", "N12", "N15", "N14", "N11"], "/slabs/0/node_ids"),
        ):
            with self.subTest(perimeter=perimeter):
                self.model["slabs"][0]["node_ids"] = perimeter
                with self.assertRaisesRegex(ModelValidationError, error):
                    validate_model(self.model)

    def test_reader_rejects_duplicate_json_keys_and_overflow(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            path.write_text('{"units":"m","units":"ft"}', encoding="utf-8")
            with self.assertRaisesRegex(ModelValidationError, "duplicate JSON object key"):
                load_model(path)

            self.model["nodes"][0]["x"] = "NUMBER"
            path.write_text(json.dumps(self.model).replace('"NUMBER"', "1e999"), encoding="utf-8")
            with self.assertRaisesRegex(ModelValidationError, "/nodes/0/x: expected a finite number"):
                load_model(path)


if __name__ == "__main__":
    unittest.main()
