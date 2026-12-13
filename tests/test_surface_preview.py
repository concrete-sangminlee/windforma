import json
from dataclasses import replace
from os import utime
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_run_monitor import iteration
from test_workspace_app import Workspace
from windforma.case import control_dict, prepare_case
from windforma.config import Job, TransientPlan
from windforma.mesh import FACADES
from windforma.run_monitor import RunMonitor
from windforma.runner import run_openfoam
from windforma.surface_preview import PREVIEW_FOLDER, discard_previews, latest_preview, preview_interval
from windforma.workspace_surface import live_surface


JOB = Job.read(Path(__file__).parents[1] / "examples/box.toml")
POINTS = "0 0 0 1 0 0 1 0 2 0 0 2 2 0 0 2 0 2"
QUADS = "0 1 2 3 1 4 5 2"


def sample(folder: Path, name: str, time: int, pressures: str, *, points: str = POINTS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.vtp"
    path.write_text(f"""<?xml version='1.0'?>
<VTKFile type='PolyData' version='0.1' byte_order='LittleEndian' header_type='UInt64'>
  <PolyData>
    <FieldData><DataArray type='Float32' Name='TimeValue' NumberOfTuples='1' format='ascii'>{time}</DataArray></FieldData>
    <Piece NumberOfPoints='6' NumberOfPolys='2'>
      <Points><DataArray type='Float32' Name='Points' NumberOfComponents='3' format='ascii'>{points}</DataArray></Points>
      <Polys><DataArray type='Int32' Name='connectivity' format='ascii'>{QUADS}</DataArray>
        <DataArray type='Int32' Name='offsets' format='ascii'>4 8</DataArray></Polys>
      <CellData><DataArray type='Float32' Name='p' format='ascii'>{pressures}</DataArray></CellData>
    </Piece>
  </PolyData>
</VTKFile>
""", encoding="ascii")
    return path


def imported_case(root: Path, name: str = "tower") -> Path:
    case = root / name
    prepare_case(JOB, case)
    (case / "stl-mesh.json").write_text("{}", encoding="ascii")
    return case


class SamplerTests(unittest.TestCase):
    def test_spreads_about_twenty_samples_over_the_requested_iterations(self):
        self.assertEqual([preview_interval(count) for count in (1, 19, 20, 21, 400, 2000)], [1, 1, 1, 2, 20, 100])

    def test_steady_building_solves_sample_each_loaded_wall_patch(self):
        imported = control_dict(JOB, load_patches=("building",), context_loads=True)
        block = imported[imported.index("surfacePreview"):imported.index("wallYPlus")]
        for expected in ("type surfaces;", "libs (sampling);", "writeInterval 20;", "format ascii;", "fields (p);", "interpolate false;",
                         "patches (building);", "patches (context);"):
            self.assertIn(expected, block)
        self.assertEqual(block.count("type patch;"), 2)
        isolated = control_dict(JOB, load_patches=("building",))
        self.assertNotIn("patches (context);", isolated)
        box = control_dict(JOB)
        for facade in FACADES:
            self.assertIn(f"patches ({facade});", box[box.index("surfacePreview"):])
        self.assertIn("writeInterval 3;", control_dict(replace(JOB, solver=replace(JOB.solver, iterations=50))))

    def test_empty_domains_and_time_accurate_runs_write_no_samples(self):
        self.assertNotIn("surfacePreview", control_dict(JOB, obstacle=False))
        plan = TransientPlan(time_step_s=0.01, steps=100)
        self.assertNotIn("surfacePreview", control_dict(JOB, load_patches=("building",), transient=plan))


class StoredSampleTests(unittest.TestCase):
    def test_reports_the_newest_sample_the_solver_has_finished_writing(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            self.assertIsNone(latest_preview(case, 400))
            for name in ("20", "40", "60", "notes", "0", "-20", "4" * 13):
                (case / PREVIEW_FOLDER / name).mkdir(parents=True)
            self.assertEqual(latest_preview(case, 400), 60)
            self.assertEqual(latest_preview(case, 59), 40)
            self.assertEqual(latest_preview(case, 20), 20)
            self.assertIsNone(latest_preview(case, 19))
            self.assertIsNone(latest_preview(case, None))
            discard_previews(case)
            self.assertFalse((case / PREVIEW_FOLDER).exists())
            self.assertTrue((case / "postProcessing").is_dir())
            discard_previews(case)

    def test_ignores_and_keeps_a_linked_sample_folder(self):
        with TemporaryDirectory() as temporary:
            case, outside = Path(temporary) / "case", Path(temporary) / "outside"
            (outside / "20").mkdir(parents=True)
            (case / "postProcessing").mkdir(parents=True)
            (case / PREVIEW_FOLDER).symlink_to(outside, target_is_directory=True)
            self.assertIsNone(latest_preview(case, 400))
            discard_previews(case)
            self.assertTrue((outside / "20").is_dir())

    def test_the_runner_discards_samples_when_openfoam_ends_or_fails(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            for outcome in (None, subprocess.CalledProcessError(1, "bash")):
                (case / PREVIEW_FOLDER / "20").mkdir(parents=True)
                (case / "postProcessing/buildingLoads").mkdir(exist_ok=True)
                with patch("windforma.runner.subprocess.run", side_effect=outcome) as run:
                    if outcome is None:
                        run_openfoam(case, 2)
                    else:
                        with self.assertRaises(subprocess.CalledProcessError):
                            run_openfoam(case, 2)
                self.assertEqual(run.call_args.args[0], ["bash", "run-openfoam.sh", "2"])
                self.assertFalse((case / PREVIEW_FOLDER).exists())
                self.assertTrue((case / "postProcessing/buildingLoads").is_dir())


class LiveSurfaceTests(unittest.TestCase):
    def test_converts_sampled_kinematic_pressure_to_pascals_and_coefficients(self):
        with TemporaryDirectory() as temporary:
            case = imported_case(Path(temporary))
            sample(case / PREVIEW_FOLDER / "40", "building", 40, "100 -50")
            scene = live_surface(case, 40)
            self.assertEqual((scene["iteration"], scene["iterations"]), (40, JOB.solver.iterations))
            part, = scene["parts"]
            density, reference = JOB.wind.air_density_kg_m3, JOB.wind.dynamic_pressure_pa
            self.assertEqual(reference, 0.5 * density * JOB.wind.reference_speed_m_s ** 2)
            self.assertEqual(part["pressure_pa"], [round(density * 100, 3), round(density * -50, 3)])
            self.assertEqual(part["cp"], [round(density * 100 / reference, 5), round(density * -50 / reference, 5)])
            self.assertEqual((part["id"], part["role"], part["source"], part["label"]), ("building", "target", "openfoam", "Target building"))
            self.assertEqual((part["face_count"], part["sizes"], part["polys"]), (2, 4, [0, 1, 2, 3, 1, 4, 5, 2]))
            self.assertEqual(len(part["points"]), 18)
            sample(case / PREVIEW_FOLDER / "40", "context", 40, "10 20")
            both = live_surface(case, 40, geometry=False)
            self.assertEqual([(item["id"], item["face_count"]) for item in both["parts"]], [("building", 2), ("context", 2)])
            self.assertEqual(set(both["parts"][0]), {"id", "face_count", "cp", "pressure_pa"})
            self.assertEqual(live_surface(case, 40)["parts"][1]["role"], "context")

    def test_rectangular_cases_need_every_facade(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary) / "box"
            prepare_case(JOB, case)
            for facade in FACADES[:-1]:
                sample(case / PREVIEW_FOLDER / "20", facade, 20, "1 2")
            with self.assertRaises(FileNotFoundError):
                live_surface(case, 20)
            sample(case / PREVIEW_FOLDER / "20", FACADES[-1], 20, "1 2")
            parts = live_surface(case, 20)["parts"]
            self.assertEqual([part["id"] for part in parts], list(FACADES))
            self.assertEqual({part["role"] for part in parts}, {"target"})

    def test_refuses_samples_that_are_missing_partial_or_from_another_iteration(self):
        with TemporaryDirectory() as temporary:
            case = imported_case(Path(temporary))
            with self.assertRaises(FileNotFoundError):
                live_surface(case, 20)
            path = sample(case / PREVIEW_FOLDER / "20", "building", 40, "1 2")
            with self.assertRaisesRegex(ValueError, "another iteration"):
                live_surface(case, 20)
            sample(case / PREVIEW_FOLDER / "20", "building", 20, "1")
            with self.assertRaisesRegex(ValueError, "invalid p cell data"):
                live_surface(case, 20)
            sample(case / PREVIEW_FOLDER / "20", "building", 20, "1 nan")
            with self.assertRaises(ValueError):
                live_surface(case, 20)
            path.write_text(path.read_text(encoding="ascii")[:400], encoding="ascii")
            with self.assertRaisesRegex(ValueError, "could not be read"):
                live_surface(case, 20)
            path.unlink()
            path.symlink_to(sample(case / "elsewhere", "building", 20, "1 2"))
            with self.assertRaises(FileNotFoundError):
                live_surface(case, 20)


class MonitorTests(unittest.TestCase):
    def test_offers_a_sample_only_after_its_iteration_is_complete_in_the_log(self):
        with TemporaryDirectory() as temporary:
            case = Path(temporary)
            (case / "stl-mesh.json").write_text("{}")
            log = case / "log.simpleFoam"
            monitor = RunMonitor(case, "solve-stl", 1, 10, (1.0, 0.0), started=1000.0)
            log.write_bytes(b"".join(iteration(number, float(number)) for number in range(1, 5)))
            utime(log, (1001.0, 1001.0))
            self.assertNotIn("preview", monitor.snapshot())
            (case / PREVIEW_FOLDER / "2").mkdir(parents=True)
            (case / PREVIEW_FOLDER / "4").mkdir()
            report = monitor.snapshot()
            self.assertEqual((report["iteration"], report["preview"]), (3, {"iteration": 2}))
            with log.open("ab") as stream:
                stream.write(iteration(5, 5.0))
            self.assertEqual(monitor.snapshot()["preview"], {"iteration": 4})


class EndpointTests(unittest.TestCase):
    def test_serves_live_samples_beside_the_stored_scene(self):
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            case = imported_case(Path(root))
            sample(case / PREVIEW_FOLDER / "60", "building", 60, "100 -50")
            status, headers, body = workspace.get("/surface?name=tower&live=60")
            self.assertEqual((status, headers["Content-Type"]), (200, "application/json; charset=utf-8"))
            scene = json.loads(body)
            self.assertEqual((scene["iteration"], scene["parts"][0]["face_count"]), (60, 2))
            self.assertIn("points", scene["parts"][0])
            values = json.loads(workspace.get("/surface?name=tower&live=60&values=1")[2])
            self.assertNotIn("points", values["parts"][0])
            self.assertEqual(values["parts"][0]["cp"], scene["parts"][0]["cp"])
            self.assertEqual(workspace.get("/surface?name=tower&live=80")[0], 404)
            self.assertEqual(workspace.get("/surface?name=missing&live=60")[0], 404)
            for query in ("live=later", "live=-60", "live=60&live=80", f"live={'6' * 13}", "live=60&values=0", "live=60&values=1&values=1"):
                with self.subTest(query=query):
                    self.assertEqual(workspace.get(f"/surface?name=tower&{query}")[0], 400)
            sample(case / PREVIEW_FOLDER / "80", "building", 60, "100 -50")
            status, _, body = workspace.get("/surface?name=tower&live=80")
            self.assertEqual((status, json.loads(body)), (422, {"error": "The surface sample belongs to another iteration."}))
            stored = json.loads(workspace.get("/surface?name=tower")[2])
            self.assertNotIn("iteration", stored)
            page = workspace.get("/case?name=tower")[2].decode()
            for expected in ("data-live hidden", "data-live-title", "data-live-count", "data-live-note"):
                self.assertIn(expected, page)


if __name__ == "__main__":
    unittest.main()
