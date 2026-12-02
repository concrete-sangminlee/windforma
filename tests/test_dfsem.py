from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job, TransientPlan
from windforma.dfsem import BOUNDARY_FILES, DfsemInlet, PROFILE_FILE, dfsem_boundary_data
from windforma.transient import LES_EXECUTION, transient_input_files


PROFILE = Path("examples/benchmarks/uf-prism-dfsem-assumed.toml")


class DfsemTests(unittest.TestCase):
    def test_prepare_preserves_statistics_and_archives_the_native_boundary_data(self):
        job = Job.read(Path("examples/benchmarks/uf-prism-transient.toml"))
        inlet = DfsemInlet.read(PROFILE)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "les"
            prepare_case(job, case, transient=TransientPlan(0.0016, 20), dfsem=inlet)
            self.assertEqual((case / PROFILE_FILE).read_bytes(), PROFILE.read_bytes())
            for path in BOUNDARY_FILES:
                self.assertIn(path, transient_input_files(LES_EXECUTION))
                self.assertTrue((case / path).is_file())
            self.assertIn("type turbulentDFSEMInlet", (case / "0/U").read_text())
            self.assertIn("default backward;", (case / "system/fvSchemes").read_text())
            self.assertIn("LESModel Smagorinsky;", (case / "constant/turbulenceProperties").read_text())
            self.assertFalse((case / "0/epsilon").exists())

            north_wind = replace(job, wind=replace(job.wind, from_deg=0))
            _, _, stresses, lengths = dfsem_boundary_data(north_wind, inlet)
            first = tuple(map(float, stresses[2][0].strip("()").split()))
            self.assertEqual(first, (1.9097962571, 0, 0, 3.3064339631, 0.5290294341, 0.8266084908))
            self.assertEqual(lengths[2][0], "0.1")

            oblique = replace(job, wind=replace(job.wind, from_deg=45))
            with self.assertRaisesRegex(ValueError, "single planar"):
                prepare_case(oblique, root / "oblique", transient=TransientPlan(0.0016, 20), dfsem=inlet)
            self.assertFalse((root / "oblique").exists())

    def test_rejects_an_unrealizable_reynolds_stress(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.toml"
            path.write_text(PROFILE.read_text().replace("-0.5290294341", "10.0"))
            with self.assertRaisesRegex(ValueError, "positive definite"):
                DfsemInlet.read(path)
