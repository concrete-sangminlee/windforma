from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import initial_fields, prepare_case, write_fv_schemes, write_model_files, write_numerics
from windforma.config import Job
from windforma.stl_solver import recent_turbulence_bounding


class STLSteadyTurbulenceTests(unittest.TestCase):
    def test_sst_uses_omega_for_relaxation_transport_boundary_fields_and_export(self):
        inputs = asdict(Job.read(Path("examples/benchmarks/tpu-t114-4-aligned.toml")))
        inputs["solver"].update(turbulence_model="kOmegaSST", turbulence_advection="upwind")
        job = Job.from_mapping(inputs)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "steady imported STL cases"):
                prepare_case(job, root / "unsupported-box")
            (root / "constant").mkdir()
            (root / "system").mkdir()
            write_model_files(job, root)
            write_fv_schemes(job, root)
            write_numerics(job, root, imported=True)
            initial_fields(job.wind, root, {"inlet": "patch", "ground": "wall"}, dissipation_field="omega")
            self.assertIn("RASModel kOmegaSST", (root / "constant/turbulenceProperties").read_text())
            solution = (root / "system/fvSolution").read_text()
            self.assertIn('"(k|omega)"', solution)
            self.assertIn('"(U|k|omega)"', solution)
            self.assertIn("div(phi,omega) bounded Gauss upwind;", (root / "system/fvSchemes").read_text())
            self.assertIn("'(U k omega)'", (root / "run-openfoam.sh").read_text())
            self.assertIn("atmBoundaryLayerInletOmega", (root / "0/omega").read_text())
            self.assertIn("omegaWallFunction", (root / "0/omega").read_text())
            self.assertFalse((root / "0/epsilon").exists())

    def test_late_negative_turbulence_is_counted_by_iteration_and_field(self):
        sections = ["bounding k, min: -9 max: 15 average: 4\n"] * 2 + [""] * 19
        sections.append("bounding k, min: -0.02 max: 5 average: 2\nbounding k, min: -0.04 max: 5 average: 2\n")
        data = recent_turbulence_bounding(sections, "omega")
        self.assertEqual(data["window_iterations"], 20)
        self.assertEqual(data["fields"]["k"], {"iterations_with_negative_minimum": 1, "minimum_before_bounding": -0.04})
        self.assertEqual(data["fields"]["omega"]["iterations_with_negative_minimum"], 0)
