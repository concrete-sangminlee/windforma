import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from windforma.case import prepare_case
from windforma.config import Job
from windforma.stl_native import surface_check_diagnostic
from windforma.workspace_example import TOWER, matches_tower_surface, prepare_tower_case, tower_setup_values, tower_reference_surface
from windforma.run_monitor import RunMonitor, StudyMonitor
from windforma.box_solver import BOX_SOLVE_MARKER
from windforma.workspace import WorkspaceHandler, load_case, render_case, render_study
from windforma.workspace_runs import (
    RECENT_SECONDS, STL_MESH_ATTEMPT, STL_PREPARATION, LocalRuns, analysis_sheet, record_workspace_box, verify_workspace_box,
    verify_workspace_stl_mesh,
)
from windforma.workspace_setup import duplicate_workspace_case
from windforma.workspace_studies import DirectionStudy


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

    def test_active_run_shows_a_live_monitor_and_a_workspace_wide_summary(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary) / "box <1>"
            prepare_case(Job.read(Path("examples/box.toml")), case)
            job = Job.read_case(case)
            runs = LocalRuns(None)
            self.assertEqual(runs.activity(), {})
            self.assertEqual(runs.progress(case, "prepared"), {"state": "idle"})
            runs.active = case.name, "solve"
            runs.monitor = RunMonitor(case, "solve", job.solver.ranks, job.solver.iterations, job.wind.direction)
            report = runs.progress(case, "prepared", since=3)
            self.assertEqual((report["state"], report["message"], report["target"]), ("running", "Starting OpenFOAM", job.solver.iterations))
            self.assertEqual(runs.activity(), {"active": {"name": "box <1>", "kind": "case", "title": "Starting OpenFOAM",
                                                          "fraction": None, "detail": f"Step 1 of {len(report['stages'])}"}})
            page = runs.controls(case, "token", "/case?name=box", "prepared")
            for expected in ('data-run-monitor data-progress-url="/solve-status?name=box"', 'role="progressbar"', "data-run-stages",
                             'href="/case?name=box" data-run-link', "<span data-run-phase>Live</span> · OpenFOAM", "charts.js", "run-monitor.js"):
                self.assertIn(expected, page)
            self.assertNotIn(' style="', page)
            other = Path(temporary) / "other"
            other.mkdir()
            self.assertEqual(runs.progress(other, "prepared"), {"state": "idle"})
            runs.active = runs.monitor = None
            runs.recent = case.name, "study-box", True, monotonic()
            self.assertEqual(runs.activity(), {"recent": {"name": "box <1>", "kind": "study", "passed": True}})
            runs.recent = case.name, "solve", False, monotonic() - RECENT_SECONDS - 1
            self.assertEqual(runs.activity(), {})
            sheet = analysis_sheet("Running <now>")
            for expected in ("data-analysis-sheet", "data-run-manual", "Running &lt;now&gt;", "<span data-run-phase>Live</span> · OpenSees", "analysis-progress.js"):
                self.assertIn(expected, sheet)
            self.assertNotIn("data-progress-url", sheet)
            self.assertNotIn("Refresh status", sheet)

    def test_a_run_cannot_end_between_reading_a_case_and_reporting_its_run(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            case = root / "box"
            prepare_case(Job.read(Path("examples/box.toml")), case)
            record_workspace_box(case)
            (case / BOX_SOLVE_MARKER).touch()
            job = Job.read_case(case)
            runs = LocalRuns(None)
            runs.active = case.name, "solve"
            runs.monitor = RunMonitor(case, "solve", job.solver.ranks, job.solver.iterations, job.wind.direction)
            ended = Event()

            def end_run():
                with runs.lock:
                    runs.recent = case.name, "solve", True, monotonic()
                    runs.active = runs.monitor = None
                ended.set()

            def read_while_the_run_ends(folder):
                ending.start()
                ended.wait(0.2)
                return load_case(folder)

            ending = Thread(target=end_run)
            handler = Mock(root=root, runs=runs)
            with patch("windforma.workspace.load_case", side_effect=read_while_the_run_ends):
                WorkspaceHandler.send_solver_progress(handler, case.name, 3)
            self.assertEqual(json.loads(handler.send_content.call_args.args[0])["state"], "running")
            ending.join(2)
            self.assertTrue(ended.is_set())
            self.assertEqual(runs.progress(case, "passed"), {"state": "finished", "link_label": "Open case results"})

            runs.active = case.name, "solve"
            runs.monitor = RunMonitor(case, "solve", job.solver.ranks, job.solver.iterations, job.wind.direction)
            ended.clear()
            ending = Thread(target=end_run)
            with patch("windforma.workspace.load_case", side_effect=read_while_the_run_ends):
                page = render_case(root, case.name, runs, "token")
            self.assertIn("data-run-monitor", page)
            self.assertNotIn("ended without a completed report", page)
            ending.join(2)
            self.assertTrue(ended.is_set())
            self.assertIn("ended without a completed report", render_case(root, case.name, runs, "token"))

    def test_a_study_cannot_end_between_counting_its_results_and_reporting_its_run(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary) / "study"
            directory.mkdir()
            for name in ("case-001", "case-002"):
                prepare_case(Job.read(Path("examples/box.toml")), directory / name)
            job = Job.read_case(directory / "case-001")
            study = DirectionStudy(directory, "Rectangular", (("case-001", 0.0), ("case-002", 90.0)), False)
            runs = LocalRuns(None)
            ended = Event()

            def start_run():
                runs.active = "study", "study-box"
                runs.monitor = StudyMonitor([(directory / name, label, job.solver.ranks, job.solver.iterations, job.wind.direction)
                                             for name, label in (("case-001", "0°"), ("case-002", "90°"))], False)
                ended.clear()
                return Thread(target=end_run)

            def end_run():
                with runs.lock:
                    runs.active = runs.monitor = None
                ended.set()

            def read_while_the_study_ends(folder):
                if ending.ident is None:
                    ending.start()
                    ended.wait(0.2)
                return load_case(folder)

            ending = start_run()
            handler = Mock(runs=runs)
            with patch("windforma.workspace.load_case", side_effect=read_while_the_study_ends):
                WorkspaceHandler.send_study_progress(handler, study, 0)
            self.assertEqual(json.loads(handler.send_content.call_args.args[0])["state"], "running")
            ending.join(2)
            self.assertTrue(ended.is_set())
            self.assertEqual(runs.study_progress("study", 2, 2), {"state": "finished", "message": "Results for all directions are ready."})

            ending = start_run()
            with patch("windforma.workspace.load_case", side_effect=read_while_the_study_ends):
                page = render_study(study, runs, "token")
            self.assertIn('data-progress-url="/study-progress?name=study"', page)
            ending.join(2)
            self.assertTrue(ended.is_set())

    def test_study_page_marks_the_direction_being_solved(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary) / "study"
            directory.mkdir()
            for name in ("case-001", "case-002"):
                prepare_case(Job.read(Path("examples/box.toml")), directory / name)
            job = Job.read_case(directory / "case-001")
            study = DirectionStudy(directory, "Rectangular", (("case-001", 0.0), ("case-002", 90.0)), False)
            runs = LocalRuns(None)
            self.assertNotIn("Solving now", render_study(study, runs, "token"))
            runs.active = "study", "study-box"
            runs.monitor = StudyMonitor([(directory / name, label, job.solver.ranks, job.solver.iterations, job.wind.direction)
                                         for name, label in (("case-001", "0°"), ("case-002", "90°"))], False)
            page = render_study(study, runs, "token")
            self.assertEqual(page.count("Solving now"), 1)
            self.assertRegex(page, r'case-001</a></td><td><span class="status running">Solving now</span>')
            self.assertIn('data-progress-url="/study-progress?name=study"', page)
