from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job
from windforma.stl_native import surface_check_diagnostic
from windforma.workspace_example import TOWER, matches_tower_surface, prepare_tower_case, tower_setup_values, tower_reference_surface
from windforma.workspace_runs import (
    STL_MESH_ATTEMPT, STL_PREPARATION, latest_solver_iteration, record_workspace_box, verify_workspace_box,
    verify_workspace_stl_mesh,
)
from windforma.workspace_setup import duplicate_workspace_case


class WorkspaceRunTests(unittest.TestCase):
    def test_tower_setup_reuses_reference_inputs_and_accepts_an_isolated_wind_case(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            values = tower_setup_values(root)
            source = root / prepare_tower_case(root, values)
            self.assertEqual(Job.read_case(source), Job.read_case(TOWER))
            for surface in ("building.stl", "context.stl"):
                path = Path("constant/triSurface") / surface
                self.assertEqual((source / path).read_bytes(), (TOWER / path).read_bytes())
            _, digest = tower_reference_surface()
            self.assertTrue(matches_tower_surface(source, digest))
            self.assertFalse(matches_tower_surface(source, "different"))
            (source / "constant/triSurface/building.stl").write_bytes(b"different target")
            self.assertFalse(matches_tower_surface(source, digest))
            variant = tower_setup_values(root)
            self.assertNotEqual(variant["name"], values["name"])
            variant.update(scene="isolated", from_deg="135", reference_speed_m_s="22.5")
            isolated = root / prepare_tower_case(root, variant)
            self.assertFalse((isolated / "context-source.stl").exists())
            self.assertEqual(Job.read_case(isolated).wind.from_deg, 135)
            self.assertEqual(Job.read_case(isolated).wind.reference_speed_m_s, 22.5)
            verify_workspace_stl_mesh(isolated)

    def test_interrupted_mesh_recovers_verified_inputs_and_excludes_partial_results(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            case = root / prepare_tower_case(root, tower_setup_values(root))
            (case / STL_MESH_ATTEMPT).touch()
            (case / "log.snappyHexMesh").write_text("Interrupted")
            (case / "constant/polyMesh").mkdir()
            copy = root / duplicate_workspace_case(root, case, {"name": "retry"}, imported=True)
            verify_workspace_stl_mesh(copy)
            self.assertEqual((copy / STL_PREPARATION).read_bytes(), (case / STL_PREPARATION).read_bytes())
            self.assertFalse((copy / "constant/polyMesh").exists())
            self.assertEqual((case / "log.snappyHexMesh").read_text(), "Interrupted")
            (case / "geometry-source.stl").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed since preparation"):
                duplicate_workspace_case(root, case, {"name": "tampered"}, imported=True)
            self.assertFalse((root / "tampered").exists())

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
