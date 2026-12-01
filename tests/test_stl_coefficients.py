from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.stl_coefficients import stl_coefficients


class STLCoefficientsTest(unittest.TestCase):
    def test_normalizes_by_explicit_area_and_preserves_signed_torsion(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        job = Job.read(example)
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "inputs.json").write_text(json.dumps(asdict(job)))
            force = job.wind.dynamic_pressure_pa * 600
            moment = force * 40
            summary = {
                "schema_version": 1, "kind": "stl_steady_rans", "solver_iteration": 400,
                "wind_from_deg": 270,
                "quality": {"status": "screening_checks_passed"},
                "force_n": {"xyz": [force, 0, 0], "pressure_xyz": [force, 0, 0],
                            "viscous_xyz": [0, 0, 0], "along_wind": force, "cross_wind_left": 0},
                "base_moment_nm": {"xyz": [0, moment, -moment], "pressure_xyz": [0, moment, -moment],
                                   "viscous_xyz": [0, 0, 0], "overturning_resultant": moment,
                                   "torsion_z": -moment},
            }
            (case / "stl-summary.json").write_text(json.dumps(summary))
            result = stl_coefficients(case, 600)
            self.assertEqual(result["force_coefficients"]["along_wind"], 1)
            self.assertEqual(result["moment_coefficients"]["torsion_z"], -1)
            self.assertEqual(stl_coefficients(case, 600, 20)["moment_coefficients"]["torsion_z"], -2)
            with self.assertRaisesRegex(ValueError, "positive"):
                stl_coefficients(case, 0)
