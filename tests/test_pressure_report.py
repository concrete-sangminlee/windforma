from hashlib import sha256
from math import hypot
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from windforma.pressure_resultant import pressure_axis
from windforma.stl_pressure import cross
from windforma.workspace import read_report, render_case
from windforma.workspace_example import TOWER
from windforma.workspace_offline import pressure_report


class PressureReportTests(unittest.TestCase):
    def test_force_axis_recovers_moment_with_residual_torque(self):
        force = (3, -4, 12)
        moment = (31, 19, -5)
        point, torque = pressure_axis(force, moment, 1000)
        self.assertAlmostEqual(sum(a * b for a, b in zip(point, force)), 0)
        for index, component in enumerate(cross(point, force)):
            self.assertAlmostEqual(component + torque * force[index] / hypot(*force), moment[index])
        self.assertIsNone(pressure_axis((0, 0, 0), moment, 1))
        self.assertIsNone(pressure_axis((1e-12, 0, 0), moment, 100))
        self.assertEqual(pressure_axis((2, 0, 0), (0, 0, -6), 1), ((0, 3, 0), 0))

    def test_report_binds_geometry_pressure_and_wind_to_the_solve(self):
        summary = read_report(TOWER / "stl-summary.json")
        with TemporaryDirectory() as directory:
            case = Path(directory) / "서쪽-45"
            shutil.copytree(TOWER, case)
            html = pressure_report(case, summary, "Review numerical checks", study="<study>")
            self.assertIn("&lt;study&gt; / 서쪽-45", html)
            self.assertIn("Review numerical checks", html)
            self.assertIn("Source files match", html)
            for filename in ("inputs.json", "constant/triSurface/building.stl", "constant/triSurface/context.stl",
                             "building_pressure.csv", "context_pressure.csv"):
                with self.subTest(filename=filename):
                    path = case / filename
                    raw = path.read_bytes()
                    path.write_bytes(raw + b" ")
                    with self.assertRaisesRegex(ValueError, "differs from the file recorded"):
                        pressure_report(case, summary, "Review numerical checks")
                    path.write_bytes(raw)
            (case / "context_pressure.csv").unlink()
            with self.assertRaisesRegex(ValueError, "missing from the case"):
                pressure_report(case, summary, "Review numerical checks")
            summary["context_pressure_integration"] = None
            summary["mesh"]["context"] = None
            csv_path = case / "building_pressure.csv"
            raw = csv_path.read_bytes()
            csv_path.write_bytes(b"\xef\xbb\xbf" + raw)
            summary["pressure_integration"]["table_sha256"] = sha256(csv_path.read_bytes()).hexdigest()
            html = pressure_report(case, summary, "Review numerical checks")
            self.assertIn(r'\ufeffface_index', html)
            self.assertNotIn('"context_pressure.csv":', html)
            csv_path.unlink()
            csv_path.symlink_to(TOWER / csv_path.name)
            with self.assertRaisesRegex(ValueError, "missing from the case"):
                pressure_report(case, summary, "Review numerical checks")
            self.assertNotIn("Download offline pressure report", render_case(case.parent, case.name))
