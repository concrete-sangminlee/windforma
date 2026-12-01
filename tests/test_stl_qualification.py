from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from windforma.stl_qualification import qualify_stl, read_criteria


class STLQualificationTest(unittest.TestCase):
    def test_mesh_criteria_can_run_before_solving(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            criteria = case / "rules.toml"
            criteria.write_text("[mesh]\nmax_volume_error_percent = 0.2\nminimum_layer_face_percent = 40\n")
            mesh = {"removed_volume_error_percent": -0.1, "wall_layer_coverage": None,
                    "mesh_quality": {"max_aspect_ratio": 23, "max_non_orthogonality_deg": 41}}
            with patch("windforma.stl_qualification.stl_mesh_report", return_value=mesh):
                result = qualify_stl(case, criteria)
                self.assertTrue(result["checks"][0]["passed"])
                self.assertIsNone(result["checks"][1]["actual"])
                self.assertFalse(result["passed"])
            criteria.write_text("[wall_y_plus]\nminimum=30\nmaximum=300\nminimum_area_percent=101\n")
            with self.assertRaisesRegex(ValueError, "no greater than 100"):
                read_criteria(criteria)
