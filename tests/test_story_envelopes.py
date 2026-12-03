import csv
from hashlib import sha256
from io import StringIO
import json
import unittest

from windforma.stl_story_loads import COUPLE_KEYS, FORCE_KEYS, story_envelopes
from windforma.workspace_example import EXAMPLE_SCHEDULE, TOWER
from windforma.workspace_story_directions import selected_csv


class StoryEnvelopeTests(unittest.TestCase):
    def test_sampled_extrema_retain_sign_case_and_deterministic_ties(self):
        def report(name, angle, force, couple):
            story = {"id": "level", "z_min_m": 0, "z_max_m": 10, "node_xyz_m": (1, 2, 5),
                     "force_xyz_n": force, "couple_xyz_nm": couple}
            return name, {"wind_from_deg": angle, "stories": [story]}

        a = report("west", 270, (-9, -3, 0), (4, -8, 13))
        b = report("east", 90, (7, -5, 0), (8, 2, -6))
        components = story_envelopes([a, b])[0]["components"]
        self.assertEqual(story_envelopes([a, b]), story_envelopes([b, a]))
        self.assertEqual(components["force_y_n"]["max"], {"load_case": "west", "wind_from_deg": 270, "value": -3})
        self.assertEqual(components["force_x_n"]["max"]["load_case"], "east")
        self.assertEqual(components["couple_z_nm"]["max"]["load_case"], "west")
        self.assertEqual(components["force_z_n"]["min"], components["force_z_n"]["max"])
        self.assertEqual(components["force_z_n"]["min"]["wind_from_deg"], 90)
        single = story_envelopes([a])[0]
        self.assertTrue(all(pair["min"] == pair["max"] for pair in single["components"].values()))

    def test_packaged_envelopes_and_full_selected_cases_match_the_native_export(self):
        data = (TOWER / "directional-story-loads.csv").read_bytes()
        report = json.loads((TOWER / "directional-story-loads.json").read_bytes())
        self.assertEqual(sha256(data).hexdigest(), report["output_sha256"])
        self.assertEqual(sha256(EXAMPLE_SCHEDULE.read_bytes()).hexdigest(), report["schedule_sha256"])
        self.assertEqual(report["angular_coverage"]["sampled_angles_deg"], [45, 135, 270])
        self.assertEqual(report["angular_coverage"]["widest_gap"]["gap_deg"], 135)
        rows = list(csv.DictReader(StringIO(data.decode())))
        for case in report["load_cases"]:
            selected, subset = selected_csv(data, case["id"])
            expected = [row for row in rows if row["load_case"] == case["id"]]
            self.assertEqual(selected, expected)
            self.assertEqual(list(csv.DictReader(StringIO(subset.decode()))), expected)
            self.assertEqual(len(selected), case["story_count"])
        for story in report["story_envelopes"]:
            samples = [row for row in rows if row["story_id"] == story["id"]]
            self.assertEqual(len(samples), 3)
            for component in (*FORCE_KEYS, *COUPLE_KEYS):
                for bound, pick in (("min", min), ("max", max)):
                    value = pick(float(row[component]) for row in samples)
                    point = story["components"][component][bound]
                    row = next(row for row in samples if row["load_case"] == point["load_case"])
                    self.assertEqual((point["value"], float(row[component]), float(row["wind_from_deg"])),
                                     (value, value, point["wind_from_deg"]))
