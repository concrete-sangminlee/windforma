import unittest

from windforma.stl_layers import retained_layer_report


class LayerCoverageTest(unittest.TestCase):
    def test_uses_last_extrusion_and_checked_mesh(self):
        log = """Snapped mesh : cells:100
Extruding 8 out of 10 faces (80%). Removed extrusion at 1 faces.
Added 18 out of 30 cells (60%).
Extruding 5 out of 10 faces (50%). Removed extrusion at 0 faces.
Added 12 out of 30 cells (40%).
Layer mesh : cells:112
"""
        result = retained_layer_report(log, {"count": 3}, 112, 10)
        self.assertEqual(result["cell_coverage_percent"], 40)
        self.assertEqual(result["last_reported_face_coverage_percent"], 50)
        self.assertEqual(result["retained_layer_cells"], 12)
        with self.assertRaisesRegex(ValueError, "checked mesh"):
            retained_layer_report(log, {"count": 3}, 111, 10)
