from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job, TransientPlan
from windforma.transient import read_transient_loads


class TransientTest(unittest.TestCase):
    def test_native_input_uses_physical_time_and_keeps_steady_launcher(self):
        job = Job.read(Path("examples/transient-box.toml"))
        with TemporaryDirectory() as tmp:
            steady, transient = Path(tmp) / "steady", Path(tmp) / "transient"
            self.assertEqual(prepare_case(job, steady), prepare_case(job, transient, transient=TransientPlan(0.004, 160)))
            control = (transient / "system/controlDict").read_text()
            self.assertIn("application pimpleFoam;", control)
            self.assertIn("endTime 0.64;", control)
            self.assertIn("deltaT 0.004;", control)
            self.assertIn("PIMPLE\n", (transient / "system/fvSolution").read_text())
            self.assertIn("default Euler;", (transient / "system/fvSchemes").read_text())
            self.assertIn("simpleFoam", (steady / "run-openfoam.sh").read_text())
            self.assertIn("pimpleFoam", (transient / "run-openfoam.sh").read_text())

    def test_load_samples_require_every_ordered_physical_time(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "force.dat"
            plan = TransientPlan(0.002, 3)
            row = " 1 2 3 4 5 6 7 8 9\n"
            path.write_text("# physical load\n" + "".join(str(t) + row for t in (0.002, 0.004, 0.006)))
            self.assertEqual(read_transient_loads(path, plan)[-1][0], 0.006)
            path.write_text("".join(str(t) + row for t in (0.002, 0.002, 0.006)))
            with self.assertRaisesRegex(ValueError, "physical load sample times"):
                read_transient_loads(path, plan)
        with self.assertRaisesRegex(ValueError, "positive and finite"):
            TransientPlan(float("nan"), 1)
