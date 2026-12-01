from pathlib import Path
import tempfile
import unittest

from windforma.stl_provenance import SOLVE_FILES, record_stl_inputs, verify_stl_inputs


class STLProvenanceTest(unittest.TestCase):
    def test_binds_reports_to_the_original_mesh_and_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            self.assertEqual(verify_stl_inputs(case)["status"], "no_execution_snapshot")
            for name in SOLVE_FILES:
                path = case / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            record_stl_inputs(case)
            self.assertEqual(verify_stl_inputs(case)["status"], "verified")
            with self.assertRaises(FileExistsError):
                record_stl_inputs(case)
            (case / "constant/polyMesh/points").write_text("changed")
            with self.assertRaisesRegex(ValueError, "since execution: constant/polyMesh/points"):
                verify_stl_inputs(case)
