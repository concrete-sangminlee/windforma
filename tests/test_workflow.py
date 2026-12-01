import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest

from windforma.cli import main
from windforma.config import Job
from windforma.mesh import FACADES, block_mesh
from windforma.results import pressure_resultant, pressures, reconcile_pressures, screening


ROOT = Path(__file__).resolve().parents[1]


class WorkflowTest(unittest.TestCase):
    def test_prepare_records_western_wind_and_preserves_existing_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "box"
            config = ROOT / "examples" / "box.toml"
            args = ["prepare", str(config), "--case", str(directory)]
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 0)
                original = (directory / "0/U").read_text()
                self.assertEqual(main(args), 1)

            self.assertEqual((directory / "0/U").read_text(), original)
            self.assertIn("flowDir (1 0 0);", original)
            self.assertIn("type atmBoundaryLayerInletVelocity;", original)
            self.assertEqual(json.loads((directory / "inputs.json").read_text())["wind"]["from_deg"], 270)

    def test_prepared_inputs_round_trip_and_incomplete_case_cannot_be_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "box"
            config = ROOT / "examples" / "box.toml"
            errors = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(errors):
                self.assertEqual(main(["prepare", str(config), "--case", str(directory)]), 0)
                self.assertEqual(Job.read_case(directory), Job.read(config))
                self.assertEqual(main(["report", str(directory)]), 1)
            self.assertIn("log.checkMesh", errors.getvalue())
            self.assertFalse((directory / "summary.json").exists())

    def test_oblique_wind_has_five_facades_and_no_symmetry_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "wind.toml"
            sample = (ROOT / "examples" / "box.toml").read_text()
            config.write_text(sample.replace("270.0", "225.0"))
            job = Job.read(config)
            mesh, patches, cells = block_mesh(job)
            dx, dy = job.wind.direction
            self.assertGreater(dx, 0)
            self.assertAlmostEqual(dx, dy)
            self.assertGreater(cells, 0)
            self.assertEqual(mesh.count("hex "), 17)
            self.assertNotIn("sides", patches)
            self.assertTrue(all(patches[face] == "wall" for face in FACADES))

    def test_rectangular_pressure_converts_kinematic_pressure_to_pascal_and_cp(self):
        with tempfile.TemporaryDirectory() as tmp:
            face = Path(tmp) / "west.vtp"
            face.write_text("""<VTKFile type="PolyData">
<PolyData>
  <FieldData><DataArray Name="TimeValue" format="ascii">20</DataArray></FieldData>
  <Piece NumberOfPoints="4" NumberOfPolys="1">
    <Points><DataArray format="ascii">-2 -1 0 -2 1 0 -2 1 3 -2 -1 3</DataArray></Points>
    <Polys>
      <DataArray Name="connectivity" format="ascii">0 1 2 3</DataArray>
      <DataArray Name="offsets" format="ascii">4</DataArray>
    </Polys>
    <CellData><DataArray Name="p" format="ascii">80</DataArray></CellData>
  </Piece>
</PolyData>
</VTKFile>""")
            (row,) = pressures(face, 20, density=1.25, q_ref=200)
            self.assertEqual(row, ("west", 0, -2, 0, 1.5, 6, 100, 0.5))
            force, moment = pressure_resultant([row])
            self.assertEqual(force, (600, 0, 0))
            self.assertEqual(moment, (0, 900, 0))
            check = reconcile_pressures([row], force, moment, 1200, 3600)
            self.assertEqual(check["moment_coefficient_error"], 0)
            with self.assertRaisesRegex(ValueError, "pressure integral"):
                reconcile_pressures([row], (-600, 0, 0), (0, 900, 0), 1200, 3600)

    def test_screening_guards_against_short_or_unstable_load_histories(self):
        fields = ("Ux", "Uy", "Uz", "p", "k", "epsilon")
        log = "\nTime = 20\n" + "\n".join(
            f"Solving for {field}, Initial residual = 1e-5, Final residual = 1e-6"
            for field in fields
        )
        history = [(step, 10, 0, 0) for step in range(1, 21)]
        self.assertEqual(screening(log, history, history, 100, 100)["status"],
                         "screening_checks_passed")
        self.assertEqual(screening(log, history[:-1], history[:-1], 100, 100)["status"],
                         "review_required")
        self.assertEqual(screening(log, history, history[:-1] + [(20, 12, 0, 0)], 100, 100)["status"],
                         "review_required")


if __name__ == "__main__":
    unittest.main()
