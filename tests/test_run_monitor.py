from os import utime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.run_monitor import MeshHistory, RunMonitor, SolverHistory, StudyMonitor, log_tail, stage_progress


def iteration(number: int, seconds: float, *, pressure: float = 0.02, force: tuple[float, float, float] = (3000.0, 4000.0, 10.0)) -> bytes:
    return (f"Time = {number}\n\n"
            "smoothSolver:  Solving for Ux, Initial residual = 0.5, Final residual = 0.003, No Iterations 2\n"
            "smoothSolver:  Solving for Uy, Initial residual = 0.7, Final residual = 0.002, No Iterations 2\n"
            "smoothSolver:  Solving for Uz, Initial residual = 0.1, Final residual = 0.002, No Iterations 2\n"
            "GAMG:  Solving for p, Initial residual = 0.9, Final residual = 0.0001, No Iterations 6\n"
            f"GAMG:  Solving for p, Initial residual = {pressure}, Final residual = 2e-06, No Iterations 4\n"
            "smoothSolver:  Solving for epsilon, Initial residual = 0.03, Final residual = 4e-05, No Iterations 2\n"
            "smoothSolver:  Solving for k, Initial residual = 0.4, Final residual = 0.001, No Iterations 2\n"
            f"ExecutionTime = {seconds} s  ClockTime = 0 s\n\n"
            "forces buildingLoads write:\n    Sum of forces\n"
            f"        Total    : ({force[0]} {force[1]} {force[2]})\n"
            "        Pressure : (1 2 3)\n\n").encode()


def stamp(path: Path, content: bytes, moment: float) -> None:
    path.write_bytes(content)
    utime(path, (moment, moment))


class SolverHistoryTests(unittest.TestCase):
    def test_reads_only_complete_iterations_and_continues_from_the_last_position(self):
        with TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.simpleFoam"
            history = SolverHistory((0.6, 0.8))
            history.update(log)
            self.assertEqual(history.rows, [])
            log.write_bytes(b"Starting time loop\n\n" + iteration(1, 0.5) + iteration(2, 1.0)[:120])
            history.update(log)
            self.assertEqual([row[0] for row in history.rows], [1])
            with log.open("ab") as stream:
                stream.write(iteration(2, 1.0)[120:] + iteration(3, 1.5, pressure=0.004))
            history.update(log)
            self.assertEqual([row[0] for row in history.rows], [1, 2])
            with log.open("ab") as stream:
                stream.write(b"End\n\nFinalising parallel run\n")
            history.update(log)
            self.assertEqual([row[0] for row in history.rows], [1, 2, 3])
            self.assertEqual(history.rows[2][1:4], [0.7, 0.004, 0.4])
            self.assertAlmostEqual(history.rows[0][4], (3000 * 0.6 + 4000 * 0.8) / 1000)
            history.update(log)
            self.assertEqual(len(history.rows), 3)

    def test_estimates_the_remaining_time_from_recent_solver_clock_readings(self):
        with TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.simpleFoam"
            history = SolverHistory((1.0, 0.0))
            log.write_bytes(iteration(1, 2.0))
            history.update(log)
            self.assertIsNone(history.remaining(100))
            log.write_bytes(b"".join(iteration(number, 2.0 * number) for number in range(1, 12)) + b"End\n")
            history = SolverHistory((1.0, 0.0))
            history.update(log)
            self.assertAlmostEqual(history.remaining(100), (100 - 11) * 2.0)
            self.assertEqual(history.remaining(11), 0)

    def test_skips_sections_with_missing_or_unreadable_residuals(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "log.simpleFoam"
            broken = iteration(2, 1.0).replace(b"Solving for p, Initial residual = 0.02", b"Solving for p, Initial residual = nan")
            log.write_bytes(iteration(1, 0.5) + broken + b"Time = 3\n\nExecutionTime = 2 s\n" + iteration(4, 2.5) + b"End\n")
            history = SolverHistory((1.0, 0.0))
            history.update(log)
            self.assertEqual([row[0] for row in history.rows], [1, 4])
            link = root / "linked"
            link.symlink_to(log)
            other = SolverHistory((1.0, 0.0))
            other.update(link)
            self.assertEqual(other.rows, [])


class MeshHistoryTests(unittest.TestCase):
    def test_follows_the_cell_count_and_the_current_meshing_phase(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            mesh = MeshHistory()
            mesh.update(case)
            self.assertEqual((mesh.cells, mesh.phase), ([], ""))
            (case / "log.blockMesh").write_bytes(b"Mesh Information\n  nPoints: 10\n  nCells: 51072\n")
            (case / "log.snappyHexMesh").write_bytes(
                b"Initial mesh : cells:51072  faces:1  points:2\nRefinement phase\n"
                b"After refinement surface refinement iteration 0 : cells:51296  faces:1  points:2\n")
            mesh.update(case)
            self.assertEqual((mesh.cells, mesh.phase), ([51072, 51296], "Refining near the building"))
            with (case / "log.snappyHexMesh").open("ab") as stream:
                stream.write(b"Refined mesh : cells:53349  faces:1\nMorphing phase\nSnapped mesh : cells:53349  faces:1\n")
            (case / "log.checkMesh").write_bytes(b"Mesh stats\n    cells:            53349\n")
            mesh.update(case)
            self.assertEqual((mesh.cells, mesh.phase), ([51072, 51296, 53349], "Snapping to the surface"))


class RunMonitorTests(unittest.TestCase):
    def test_reports_mesh_stages_from_the_logs_written_since_the_run_started(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            monitor = RunMonitor(case, "mesh", 1, 400, (1.0, 0.0), started=1000.0)
            report = monitor.snapshot()
            self.assertEqual((report["message"], report["stage"], report["progress"]), ("Starting OpenFOAM", "surfaceCheck", None))
            stamp(case / "log.surfaceCheck", b"End\n", 1002.0)
            stamp(case / "log.blockMesh", b"  nCells: 800\nEnd\n", 1005.0)
            stamp(case / "log.snappyHexMesh", b"Refinement phase\nAfter refinement : cells:950  faces:1\n", 1011.0)
            report = monitor.snapshot()
            self.assertEqual([stage["state"] for stage in report["stages"]], ["done", "done", "active", "pending", "pending"])
            self.assertEqual([stage["seconds"] for stage in report["stages"][:2]], [2.0, 3.0])
            self.assertEqual(report["message"], "Fit the mesh to the building")
            self.assertEqual(report["mesh"], {"cells": 950, "history": [800, 950], "phase": "Refining near the building"})
            self.assertEqual(report["log"], {"name": "log.snappyHexMesh",
                                             "lines": ["Refinement phase", "After refinement : cells:950  faces:1"]})
            stamp(case / "log.checkMesh", b"    cells:            950\n\nEnd\n", 1014.0)
            report = monitor.snapshot()
            self.assertEqual(report["stage"], "report")
            self.assertEqual([stage["state"] for stage in report["stages"]], ["done"] * 4 + ["active"])
            self.assertNotIn("log", report)

    def test_reports_solver_iterations_progress_and_new_rows_only(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            (case / "stl-mesh.json").write_text("{}")
            stamp(case / "log.blockMesh", b"  nCells: 800\nEnd\n", 900.0)
            monitor = RunMonitor(case, "solve-stl", 2, 10, (0.6, 0.8), started=1000.0)
            self.assertEqual([stage["key"] for stage in monitor.snapshot()["stages"]],
                             ["decomposePar", "simpleFoam", "reconstructPar", "foamToVTK", "foamToVTK.inlet", "report"])
            stamp(case / "log.decomposePar", b"End\n", 1001.0)
            stamp(case / "log.simpleFoam", b"".join(iteration(number, float(number)) for number in range(1, 6)), 1006.0)
            report = monitor.snapshot()
            self.assertEqual((report["stage"], report["iteration"], report["target"]), ("simpleFoam", 4, 10))
            self.assertAlmostEqual(report["progress"], 0.9 * 4 / 10)
            self.assertAlmostEqual(report["remaining_s"], 6.0)
            self.assertEqual(report["residuals"]["labels"], ["Velocity U", "Pressure p", "Turbulence"])
            self.assertEqual([row[0] for row in report["residuals"]["rows"]], [1, 2, 3, 4])
            self.assertEqual(report["force"]["rows"][0], [1, 5.0])
            self.assertNotIn("mesh", report)
            self.assertEqual(report["stages"][0]["label"], "Split the mesh between 2 processors")
            later = monitor.snapshot(since=3)
            self.assertEqual([row[0] for row in later["residuals"]["rows"]], [4])
            self.assertEqual(later["force"]["rows"], [[4, 5.0]])
            self.assertEqual(monitor.summary(), {"title": "Solve the flow", "fraction": later["progress"], "detail": "4 / 10 iterations"})
            with (case / "log.simpleFoam").open("ab") as stream:
                stream.write(b"End\n")
            utime(case / "log.simpleFoam", (1010.0, 1010.0))
            stamp(case / "log.reconstructPar", b"End\n", 1011.0)
            stamp(case / "log.foamToVTK", b"working\n", 1012.0)
            report = monitor.snapshot(since=5)
            self.assertEqual((report["stage"], report["iteration"], report["remaining_s"]), ("foamToVTK", 5, None))
            self.assertAlmostEqual(report["progress"], 0.9 + 0.1 * 1 / 4)
            self.assertEqual(monitor.summary()["detail"], "Step 4 of 6")

    def test_box_runs_include_meshing_and_optional_stages(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            monitor = RunMonitor(case, "solve", 1, 50, (1.0, 0.0), started=1000.0)
            self.assertEqual([stage["key"] for stage in monitor.snapshot()["stages"]],
                             ["blockMesh", "checkMesh", "simpleFoam", "foamToVTK", "foamToVTK.inlet", "report"])
            (case / ".windforma-empty-abl").touch()
            stamp(case / "log.blockMesh", b"  nCells: 640\nEnd\n", 1001.0)
            stamp(case / "log.groundCentres", b"End\n", 1002.0)
            report = monitor.snapshot()
            self.assertEqual([stage["key"] for stage in report["stages"]],
                             ["blockMesh", "checkMesh", "groundCentres", "simpleFoam", "foamToVTK.inlet", "report"])
            self.assertEqual(report["mesh"]["cells"], 640)

    def test_progress_gives_the_solver_most_of_the_ring(self):
        stages = [{"key": key, "state": state} for key, state in
                  (("blockMesh", "active"), ("simpleFoam", "pending"), ("foamToVTK", "pending"), ("report", "pending"))]
        self.assertIsNone(stage_progress(stages, "simpleFoam", None, 100))
        self.assertIsNone(stage_progress(stages[:1], "simpleFoam", None, 100))
        stages[0]["state"], stages[1]["state"] = "done", "active"
        self.assertEqual(stage_progress(stages, "simpleFoam", None, 100), 0)
        self.assertEqual(stage_progress(stages, "simpleFoam", None, None), 0)
        self.assertAlmostEqual(stage_progress(stages, "simpleFoam", 50, 100), 0.45)
        self.assertAlmostEqual(stage_progress(stages, "simpleFoam", 500, 100), 0.9)
        self.assertAlmostEqual(stage_progress(stages, "simpleFoam", 50, 100, 0.8), 0.4)
        stages[1]["state"], stages[2]["state"] = "done", "done"
        self.assertAlmostEqual(stage_progress(stages, "simpleFoam", 100, 100), 0.95)
        self.assertEqual(stage_progress(stages[:2], "simpleFoam", 100, 100), 1.0)

    def test_log_tail_keeps_recent_printable_lines(self):
        with TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.simpleFoam"
            self.assertEqual(log_tail(log), [])
            log.write_bytes(b"".join(f"line {index}\n".encode() for index in range(2000)) + b"\n" + b"x" * 400 + b"\x1b[31m\n")
            lines = log_tail(log)
            self.assertEqual(len(lines), 10)
            self.assertEqual(lines[0], "line 1991")
            self.assertEqual(lines[-1], "x" * 160)


class StudyMonitorTests(unittest.TestCase):
    def test_reports_each_direction_and_the_stage_of_the_active_one(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cases = []
            for index, angle in enumerate((0, 90, 180), 1):
                case = root / f"case-{index:03d}"
                case.mkdir()
                cases.append((case, f"{angle}°", 1, 10, (1.0, 0.0)))
            monitor = StudyMonitor(cases, imported=False)
            monitor.started = 1000.0
            stamp(cases[0][0] / "summary.json", b"{}", 1030.0)
            stamp(cases[1][0] / "log.blockMesh", b"  nCells: 640\nEnd\n", 1031.0)
            stamp(cases[1][0] / "log.checkMesh", b"End\n", 1032.0)
            stamp(cases[1][0] / "log.simpleFoam", b"".join(iteration(number, float(number)) for number in range(1, 7)), 1040.0)
            report = monitor.snapshot()
            self.assertEqual([(row["label"], row["state"]) for row in report["directions"]],
                             [("0°", "done"), ("90°", "active"), ("180°", "pending")])
            self.assertEqual(report["directions"][0]["seconds"], 30.0)
            self.assertEqual((report["series"], report["message"], report["operation"]), ("case-002", "90° · Solve the flow", "study"))
            self.assertEqual(report["study"], {"done": 1, "total": 3, "label": "90°"})
            self.assertEqual((report["iteration"], report["stage"]), (5, "simpleFoam"))
            self.assertAlmostEqual(report["progress"], (1 + 0.9 * 5 / 10) / 3, places=4)
            self.assertEqual([stage["seconds"] for stage in report["stages"][:2]], [1.0, 1.0])
            self.assertEqual(monitor.summary()["detail"], "1 of 3 directions done")
            for case, *_ in cases[1:]:
                stamp(case / "summary.json", b"{}", 1090.0)
            report = monitor.snapshot()
            self.assertEqual((report["message"], report["progress"], report["study"]),
                             ("Recording the study", 1.0, {"done": 3, "total": 3}))
            self.assertNotIn("series", report)

    def test_imported_directions_mesh_before_they_solve(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary) / "case-001"
            case.mkdir()
            (case / "stl-mesh.json").write_text("{}")
            monitor = StudyMonitor([(case, "45°", 1, 10, (1.0, 0.0))], imported=True)
            monitor.started = 1000.0
            stamp(case / "stl-summary.json", b"{}", 1001.0)
            stamp(case / "log.surfaceCheck", b"End\n", 1002.0)
            report = monitor.snapshot()
            self.assertEqual(report["directions"][0]["state"], "active")
            self.assertEqual([stage["key"] for stage in report["stages"]],
                             ["surfaceCheck", "blockMesh", "snappyHexMesh", "checkMesh", "simpleFoam", "foamToVTK",
                              "foamToVTK.inlet", "report"])
            self.assertEqual(report["message"], "45° · Check the STL surface")


if __name__ == "__main__":
    unittest.main()
