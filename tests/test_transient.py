from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job, TransientPlan
from windforma.provenance import case_checksums
from windforma.transient import LOADS_FOLDER, SUMMARY_FILE, read_transient_loads, write_json
from windforma.transient_courant import courant_samples
from windforma.transient_loads import load_window
from windforma.wall_resolution import read_wall_y_plus


class TransientTest(unittest.TestCase):
    def test_wall_yplus_matches_native_fractional_end_time(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "yPlus.dat"
            path.write_text("0.1 building 31 180 55\n0.3 building 35 210 66\n")
            self.assertEqual(read_wall_y_plus(path, 3 * 0.1, {"building"}),
                             {"building": {"min": 35, "mean": 66, "max": 210}})

    def test_courant_records_use_the_physical_loop_and_reject_missing_steps(self):
        preamble = "Courant Number mean: 9 max: 10\nStarting time loop\n"
        steps = "Courant Number mean: 0.1 max: 0.2\nTime = 0.1\nCourant Number mean: 0.2 max: 0.4\nTime = 0.2\n"
        self.assertEqual(courant_samples(preamble + steps, TransientPlan(0.1, 2)), [
            {"time_s": 0.1, "domain_mean": 0.1, "cell_maximum": 0.2},
            {"time_s": 0.2, "domain_mean": 0.2, "cell_maximum": 0.4},
        ])
        with self.assertRaisesRegex(ValueError, "do not match the planned physical steps"):
            incomplete = steps.replace("Courant Number mean: 0.1 max: 0.2\n", "")
            courant_samples(preamble + incomplete, TransientPlan(0.1, 2))

    def test_load_window_preserves_signed_and_simultaneous_loads(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / LOADS_FOLDER).mkdir(parents=True)
            files = tuple((LOADS_FOLDER / name).as_posix() for name in ("force.dat", "moment.dat"))
            (case / files[0]).write_text("0.1 9 8 7 0 0 0 0 0 0\n0.2 -1 2 3 0 0 0 0 0 0\n0.3 -5 2 1 0 0 0 0 0 0\n")
            (case / files[1]).write_text("0.1 1 2 3 0 0 0 0 0 0\n0.2 4 6 7 0 0 0 0 0 0\n0.3 6 3 9 0 0 0 0 0 0\n")
            write_json(case / SUMMARY_FILE, {"schema_version": 1, "kind": "transient_urans_execution",
                     "plan": {"time_step_s": 0.1, "steps": 3},
                     "pressure_and_viscous_load_sha256": case_checksums(case, files)})
            report = load_window(case, 0.2, 0.3)
            self.assertEqual(report["sample_count"], 2)
            force = report["force_n"]["x"]
            self.assertEqual(force["minimum"]["time_s"], 0.3)
            self.assertEqual(force["minimum"]["value"], -5)
            self.assertEqual(force["minimum"]["base_moment_xyz_nm"], (6, 3, 9))
            self.assertEqual(force["mean"], -3)
            self.assertEqual(force["sampled_standard_deviation"], 2)
            with self.assertRaisesRegex(ValueError, "contains no load samples"):
                load_window(case, 0.11, 0.12)
            (case / files[0]).write_text("modified")
            with self.assertRaisesRegex(ValueError, "differ from the recorded execution"):
                load_window(case, 0.2, 0.3)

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
