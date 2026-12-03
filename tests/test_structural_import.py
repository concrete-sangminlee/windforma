import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from windforma.stl_story_loads import read_story_schedule
from windforma.structural_import import load_rows, verify_story_import
from windforma.workspace_example import EXAMPLE_SCHEDULE, TOWER


LOADS = (TOWER / "story-loads.csv").read_bytes()
SCHEDULE = EXAMPLE_SCHEDULE.read_bytes()
STORIES = read_story_schedule(SCHEDULE)
HAS_SOLVER = find_spec("openseespy") is not None and find_spec("numpy") is not None


def rows():
    return list(csv.DictReader(StringIO(LOADS.decode())))


def encode(records):
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=records[0].keys())
    writer.writeheader()
    writer.writerows(records)
    return output.getvalue().encode()


class StructuralCsvTests(unittest.TestCase):
    def test_multi_case_requires_selection_and_story_alignment(self):
        records = rows()
        combined = encode(records[::-1] + [dict(row, load_case="other", wind_from_deg="90") for row in records])
        with self.assertRaisesRegex(ValueError, "select one"):
            load_rows(combined, STORIES, 45, None)
        self.assertEqual(load_rows(combined, STORIES, 45, "tower-045"), load_rows(LOADS, STORIES, 45, None))
        with self.assertRaisesRegex(ValueError, "wind direction"):
            load_rows(combined, STORIES, 45, "other")

    def test_inconsistent_ids_nodes_and_nonfinite_loads(self):
        for changes in ({"story_id": rows()[1]["story_id"]}, {"node_x_m": "-2.5"}, {"force_z_n": "nan"}):
            with self.subTest(changes=changes):
                records = rows()
                records[0].update(changes)
                with self.assertRaises(ValueError):
                    load_rows(encode(records), STORIES, 45, None)

    def test_example_fingerprints(self):
        report = json.loads((TOWER / "structural-import.json").read_bytes())
        for key, file in (("source_summary", "stl-summary.json"), ("pressure_table", "building_pressure.csv"),
                          ("pressure_vtp", "building.vtp"), ("structural_csv", "story-loads.csv"),
                          ("schedule_csv", EXAMPLE_SCHEDULE.name)):
            self.assertEqual(report["sha256"][key], sha256((TOWER / file).read_bytes()).hexdigest())


@unittest.skipUnless(HAS_SOLVER, "requires the optional structural extra")
class OpenSeesImportTests(unittest.TestCase):
    def test_tower_reactions_and_all_signed_story_actions(self):
        report = verify_story_import(TOWER, LOADS, SCHEDULE)
        reference = json.loads((TOWER / "structural-import.json").read_bytes())
        self.assertTrue(report["verified"])
        self.assertTrue(all(report["checks"].values()))
        self.assertEqual(report["sha256"], reference["sha256"])
        self.assertAlmostEqual(report["base_shear_n"], 262080.947, places=2)
        self.assertAlmostEqual(report["overturning_moment_nm"], 5675408.780, places=2)
        self.assertLess(report["pressure_at_origin"][5], 0)
        self.assertGreater(report["reaction_at_origin"][5], 0)
        self.assertNotEqual(report["reaction_at_support"][5], report["reaction_at_origin"][5])
        for story, reference_story in zip(report["stories"], reference["stories"], strict=True):
            self.assertTrue(story["matches"])
            for expected, recovered in zip(reference_story["pressure_at_node"], story["element_end_actions"], strict=True):
                self.assertAlmostEqual(expected, recovered, delta=1e-5)

    def test_compensating_couples_fail_two_story_checks_even_with_correct_reaction(self):
        records = rows()
        for index, shift in enumerate((20000, -20000)):
            records[index]["couple_z_nm"] = str(float(records[index]["couple_z_nm"]) + shift)
        report = verify_story_import(TOWER, encode(records), SCHEDULE)
        self.assertFalse(report["verified"])
        self.assertEqual([story["id"] for story in report["stories"] if not story["matches"]],
                         [row["story_id"] for row in records[:2]])
        self.assertEqual(report["checks"], {"all_story_components": False, "support_equilibrium": True,
                                           "pressure_integration": True, "openfoam_pressure_resultant": True})

    def test_pressure_surface_checked_against_fingerprinted_table(self):
        with TemporaryDirectory() as folder:
            case = Path(folder)
            for name in ("inputs.json", "stl-summary.json", "building.vtp", "building_pressure.csv"):
                shutil.copyfile(TOWER / name, case / name)
            surface = case / "building.vtp"
            tree = ElementTree.parse(surface)
            values = tree.find("./PolyData/Piece/CellData/DataArray[@Name='p']")
            pressures = values.text.split()
            pressures[0] = str(float(pressures[0]) + 100)
            values.text = " ".join(pressures)
            tree.write(surface)
            with self.assertRaisesRegex(ValueError, "audited face table"):
                verify_story_import(case, LOADS, SCHEDULE)
