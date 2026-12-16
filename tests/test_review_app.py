import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from streamlit.testing.v1 import AppTest

from arch2struct.dxf import read_drawing
from arch2struct.elevation import read_elevation
from arch2struct.plan import read_plan
from examples.make_dxf_pair import write_pair


class ReviewAppTests(unittest.TestCase):
    def test_an_edit_invalidates_the_downloadable_model(self):
        with TemporaryDirectory() as folder:
            write_pair(folder)
            plan = read_drawing(Path(folder) / "typical-plan.dxf")
            elevation = read_drawing(Path(folder) / "frame-elevation.dxf")
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "review_app.py"), default_timeout=30)
        app.session_state["revision"] = 1
        app.session_state["detection"] = (
            read_plan(plan), read_elevation(elevation), plan.unit_note, elevation.unit_note, "plan.dxf", "elevation.dxf",
        )
        app.run()
        self.assertFalse(app.exception)

        def material_field():
            return next(widget for widget in app.text_input if widget.label == "Confirmed ETABS concrete material")

        material_field().set_value("4000Psi")
        next(widget for widget in app.number_input if widget.label.startswith("Beam depth")).set_value(0.5)
        next(widget for widget in app.checkbox if widget.label.startswith("I verified the flags")).check()
        app.run()
        next(widget for widget in app.button if widget.label == "Validate reviewed model").click().run()
        self.assertFalse(app.exception)
        self.assertIn("Download reviewed JSON", [item.proto.label for item in app.get("download_button")])

        material_field().set_value("Different concrete")
        app.run()
        self.assertFalse(app.exception)
        self.assertFalse(app.get("download_button"))


if __name__ == "__main__":
    unittest.main()
