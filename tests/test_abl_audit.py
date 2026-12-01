from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from windforma.abl_audit import audit_inlet, case_inlet_audit
from windforma.abl_profile import inlet_sample
from windforma.config import Job


class InletAuditTest(unittest.TestCase):
    def test_measures_exported_velocity_error(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        job = Job.read(example)
        expected = inlet_sample(job.wind, 5)
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "inputs.json").write_text(json.dumps(asdict(job)))
            surface = case / "inlet.vtp"
            surface.write_text(f"""<VTKFile type="PolyData"><PolyData>
<FieldData><DataArray Name="TimeValue" format="ascii">400</DataArray></FieldData>
<Piece NumberOfPoints="4" NumberOfPolys="1">
<Points><DataArray format="ascii">-10 0 0 -10 2 0 -10 2 10 -10 0 10</DataArray></Points>
<Polys><DataArray Name="connectivity" format="ascii">0 1 2 3</DataArray>
<DataArray Name="offsets" format="ascii">4</DataArray></Polys>
<CellData>
<DataArray Name="U" format="ascii">{expected['mean_speed_m_s'] + 1} 0 0</DataArray>
<DataArray Name="k" format="ascii">{expected['k_m2_s2']}</DataArray>
<DataArray Name="epsilon" format="ascii">{expected['epsilon_m2_s3']}</DataArray>
</CellData></Piece></PolyData></VTKFile>""")
            result = audit_inlet(case, surface)
            self.assertEqual(result["face_area_m2"], 20)
            self.assertAlmostEqual(result["errors"]["velocity_xyz_m_s"]["area_weighted_rmse"], 1)
            self.assertEqual(result["errors"]["k_m2_s2"]["max_absolute"], 0)
            self.assertIsNone(case_inlet_audit(case, job))
            folder = case / "ABL-VTK"
            folder.mkdir()
            archive = folder / "inlet.vtp"
            archive.write_text(surface.read_text())
            recorded = case_inlet_audit(case, job)
            self.assertEqual(recorded["surface"], "ABL-VTK/inlet.vtp")
            self.assertNotIn("case", recorded)
            surface.write_text(surface.read_text().replace(">400<", ">399<"))
            with self.assertRaisesRegex(ValueError, "unexpected solver iteration"):
                audit_inlet(case, surface)
