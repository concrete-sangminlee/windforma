from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job
from windforma.workspace_runs import record_workspace_box, verify_workspace_box


class WorkspaceRunTests(unittest.TestCase):
    def test_validates_workspace_snapshot_before_openfoam_runs(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary) / "browser-case"
            prepare_case(Job.read(Path("examples/box.toml")), case)
            record_workspace_box(case)
            verify_workspace_box(case)
            extra = case / "system" / "additional"
            extra.touch()
            with self.assertRaisesRegex(ValueError, "입력 파일이 변경"):
                verify_workspace_box(case)
            extra.unlink()
            speed = case / "0" / "U"
            speed.write_bytes(speed.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "changed since preparation"):
                verify_workspace_box(case)
