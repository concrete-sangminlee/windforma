from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job
from windforma.stl_native import surface_check_diagnostic
from windforma.workspace_runs import latest_solver_iteration, record_workspace_box, verify_workspace_box


class WorkspaceRunTests(unittest.TestCase):
    def test_distinguishes_generated_surface_files_from_solver_inputs(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for name in ("scene.vtp", "scene_1.obj", "scene_normal_1.obj", "scene.stl", "user.obj"):
                path = folder / name
                path.touch()
                self.assertEqual(surface_check_diagnostic(path, scene=True), name in (
                    "scene.vtp", "scene_1.obj", "scene_normal_1.obj"))
                self.assertFalse(surface_check_diagnostic(path, scene=False))

    def test_validates_workspace_snapshot_before_openfoam_runs(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary) / "browser-case"
            prepare_case(Job.read(Path("examples/box.toml")), case)
            record_workspace_box(case)
            verify_workspace_box(case)
            extra = case / "system" / "additional"
            extra.touch()
            with self.assertRaisesRegex(ValueError, "input files have changed"):
                verify_workspace_box(case)
            extra.unlink()
            speed = case / "0" / "U"
            speed.write_bytes(speed.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "changed since preparation"):
                verify_workspace_box(case)

    def test_solver_progress_uses_complete_iterations_at_the_end_of_the_log(self):
        with TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.simpleFoam"
            self.assertIsNone(latest_solver_iteration(log))
            log.write_bytes(b"Time = 2\n" + b"Long output\n" * 6000 + b"Time = 94\nTime = 950")
            self.assertEqual(latest_solver_iteration(log), 94)
            with log.open("ab") as stream:
                stream.write(b"\n")
            self.assertEqual(latest_solver_iteration(log), 950)
