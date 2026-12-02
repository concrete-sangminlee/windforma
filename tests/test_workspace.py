from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.workspace import render_workspace, scan_cases


class WorkspaceTests(unittest.TestCase):
    def test_case_states_and_escaping(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, report, content in (
                ("<checked>", "stl-summary.json", '{"schema_version":1,"quality":{"status":"screening_checks_passed"}}'),
                ("abl", "abl-summary.json", '{"schema_version":1,"screening_status":"review_needed"}'),
                ("bad", "summary.json", "{"),
                ("mesh", "stl-checked-mesh.json", "{}"),
                ("ready", "stl-mesh.json", "{}"),
                ("unknown", "other.json", "{}"),
            ):
                folder = root / name
                folder.mkdir()
                (folder / "inputs.json").write_text("{}", encoding="utf-8")
                (folder / report).write_text(content, encoding="utf-8")
            (root / "not-a-case").mkdir()
            self.assertEqual([entry.status for entry in scan_cases(root)],
                             ["passed", "review", "unavailable", "meshed", "prepared", "prepared"])
            page = render_workspace(root)
            self.assertIn("&lt;checked&gt;", page)
            self.assertNotIn("<checked>", page)
            self.assertNotIn("not-a-case", page)
