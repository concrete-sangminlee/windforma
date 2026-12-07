from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.building_response import check_attachment_line
from windforma.workspace_example import EXAMPLE_SCHEDULE, TOWER
from windforma import workspace_project_response as project


STORIES = json.loads((TOWER / "structural-import.json").read_bytes())["stories"]
VALUES = {"young": "32", "ix": "5.5", "iy": "7.25", "damping": "1.5", "ramp": "0.7",
          "duration": "3.5", "steps": "700", "mass_0": "140", "mass_1": "145", "mass_2": "150", "mass_3": "115"}


class ProjectResponseTests(unittest.TestCase):
    def test_form_converts_units_and_maps_schedule_ids(self):
        model = json.loads(project.model_bytes(VALUES, STORIES))
        self.assertEqual(model["youngs_modulus_pa"], 32e9)
        self.assertEqual(model["first_mode_damping_ratio"], .015)
        self.assertEqual(model["mass_kg_by_story"], {"lower": 140000, "middle": 145000, "upper": 150000, "roof": 115000})
        check_attachment_line(STORIES)
        with self.assertRaisesRegex(ValueError, "collinear"):
            check_attachment_line([STORIES[0], {**STORIES[1], "node_xyz_m": [21., 5., 15.]}])
        for field, value in (("damping", "100"), ("mass_0", "-1"), ("young", "nan"), ("steps", "2.1"),
                             ("ramp", "5"), ("steps", "8000")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                project.model_bytes({**VALUES, field: value}, STORIES)

    @unittest.skipUnless(find_spec("openseespy"), "requires structural extra")
    def test_saved_native_review_stale_input_and_simultaneous_retries(self):
        with TemporaryDirectory() as directory:
            case = Path(directory)
            for filename in ("inputs.json", "stl-summary.json", "building.vtp", "building_pressure.csv"):
                (case / filename).write_bytes((TOWER / filename).read_bytes())
            source = sha256((case / "stl-summary.json").read_bytes()).hexdigest()
            loads = (TOWER / "story-loads.csv").read_bytes()
            schedule = EXAMPLE_SCHEDULE.read_bytes()
            model = project.model_bytes({**VALUES, "steps": "10"}, STORIES)
            with self.assertRaisesRegex(ValueError, "pressure case has changed"):
                project.run_project_response(case, loads, schedule, model, "outdated")
            self.assertEqual(list((case / project.STORE).iterdir()), [])
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(project.run_project_response, case, loads, schedule, model, source) for _ in range(2)]
                key, retried = [f.result() for f in futures]
            self.assertEqual(key, retried)
            self.assertEqual(len(list((case / project.STORE).iterdir())), 1)
            folder = project.saved_folder(case, key)
            record = json.loads(project.read_saved_file(folder / project.RECORD, key))
            self.assertFalse(record["verified"])
            for filename, raw in ((project.MODEL, model), (project.LOADS, loads), (project.SCHEDULE, schedule)):
                self.assertEqual(project.read_saved_file(folder / filename, record["sha256"][project.INPUT_HASHES[filename]]), raw)
            self.assertIn(key[:10], project.saved_links(case, "project"))
            (folder / project.LOADS).write_bytes(b"edited")
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                project.read_saved_file(folder / project.LOADS, record["sha256"]["structural_csv"])
