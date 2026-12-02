from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.pressure_taps import FacadeIndex, benchmark_taps, sample_taps


class PressureTapTest(unittest.TestCase):
    def test_index_preserves_overlapping_matches_and_input_order(self):
        index = FacadeIndex([
            ("upper", ((0, 0), (7, 8), (0, 1))),
            ("wide", ((0, 0), (0, 10), (0, 1))),
            ("middle", ((0, 0), (4, 5), (0, 1))),
        ], tolerance=0.001)
        self.assertEqual(index.containing((0, 7.5, 0.5)), ["upper", "wide"])
        self.assertEqual(index.containing((0, 3.9995, 0.5)), ["wide", "middle"])
        self.assertEqual(index.containing((0.01, 7.5, 0.5)), [])

    def test_samples_cell_interiors_and_averages_shared_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            example = Path(__file__).resolve().parents[1] / "examples/box.toml"
            (case / "inputs.json").write_text(json.dumps(asdict(Job.read(example))))
            (case / "VTK").mkdir()
            (case / "VTK/west.vtp").write_text("""<VTKFile type="PolyData">
<PolyData>
  <FieldData><DataArray Name="TimeValue" format="ascii">400</DataArray></FieldData>
  <Piece NumberOfPoints="6" NumberOfPolys="2">
    <Points><DataArray format="ascii">-10 -1 0 -10 0 0 -10 0 1 -10 -1 1 -10 1 0 -10 1 1</DataArray></Points>
    <Polys><DataArray Name="connectivity" format="ascii">0 1 2 3 1 4 5 2</DataArray>
      <DataArray Name="offsets" format="ascii">4 8</DataArray></Polys>
    <CellData><DataArray Name="p" format="ascii">100 200</DataArray></CellData>
  </Piece>
</PolyData></VTKFile>""")
            taps = case / "taps.csv"
            header = "id,facade,x_m,y_m,z_m\n"
            taps.write_text(header + "interior,west,-10,-0.5,0.5\nedge,west,-10,0,0.5\n")
            interior, edge = sample_taps(case, taps)["samples"]
            self.assertAlmostEqual(interior["cp"], 0.5)
            self.assertAlmostEqual(edge["cp"], 0.75)
            self.assertEqual(edge["cells_used"], 2)
            taps.write_text("id,facade,x_m,y_m,z_m,observed_cp\n"
                            "interior,west,-10,-0.5,0.5,0.4\nedge,west,-10,0,0.5,0.95\n")
            benchmark = benchmark_taps(case, taps)
            self.assertAlmostEqual(benchmark["metrics"]["bias_cp"], -0.05)
            self.assertAlmostEqual(benchmark["metrics"]["mae_cp"], 0.15)
            self.assertAlmostEqual(benchmark["metrics"]["rmse_cp"], 0.025**0.5)
            self.assertEqual(len(benchmark["observations_sha256"]), 64)
            taps.write_text(header + "off_wall,west,-8,0,0.5\n")
            with self.assertRaisesRegex(ValueError, "does not lie on"):
                sample_taps(case, taps)
