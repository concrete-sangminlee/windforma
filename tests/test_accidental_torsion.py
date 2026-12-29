import copy
import csv
from importlib.util import find_spec
from io import StringIO
import json
from types import SimpleNamespace
import unittest

from windforma.accidental_torsion import (
    AXES, CODE, IRREGULAR_ABOVE, KEY, LARGEST_AMPLIFICATION, RECORDS_PART, SUITE_DRIFT_KEY, amplification, direction_torsion,
    floor_values, plan_edges, summary,
)
from windforma.cracked_sections import KEY as CRACKED
from windforma.record_suite import analyze_suite
from windforma.seismic_design import (
    CATEGORY_KEY, KEY as DESIGN_KEY, design_category, design_csv, design_values, spectrum_design_values,
)
from windforma.spectrum_analysis import analyze_response_spectrum, story_csv
from windforma.time_history import building_frame, read_building
from windforma.workspace_example import SEISMIC_MODEL, SPECTRUM, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN, SUITE_RECORD

from test_record_suite import TARGET, pairs
from test_time_history import model


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(SPECTRUM_RECORD.read_bytes())
SUITE = json.loads(SUITE_RECORD.read_bytes())
BOTH = {"record_scale": {"x": 1.0, "y": 1.0}}
UNEVEN = {"column_lines_x_m": [-12.0, -9.0, -6.0, 0.0, 12.0], "column_lines_y_m": [-6.0, 0.0, 6.0], "modes": 9, **BOTH}
NARROW = {"column_lines_x_m": [-28.0, -21.0, -14.0, -7.0, 0.0, 7.0, 14.0, 21.0, 28.0], "column_lines_y_m": [-3.5, 3.5],
          "modes": 9, "story_mass_kg": [250000.0, 230000.0, 200000.0], **BOTH}
MODERATE = {"sds_g": 0.3, "sd1_g": 0.12, "long_period_s": 5.0}


def shear_building(stories, plan, heights):
    import numpy as np

    count = len(stories)
    stiffness = np.zeros((3 * count, 3 * count))
    for k, story in enumerate(stories):
        block = np.array(story, dtype=float)
        upper = slice(3 * k, 3 * k + 3)
        stiffness[upper, upper] += block
        if k:
            lower = slice(3 * k - 3, 3 * k)
            stiffness[lower, lower] += block
            stiffness[lower, upper] -= block
            stiffness[upper, lower] -= block
    zs = [sum(heights[:k + 1]) for k in range(count)]
    frame = SimpleNamespace(zs=zs, heights=heights, plan=plan, ids=[f"L{k:02d}" for k in range(1, count + 1)],
                            xs=[-plan[0] / 2, plan[0] / 2], ys=[-plan[1] / 2, plan[1] / 2])
    return frame, stiffness


def diagonal(kx, ky, kt):
    return [[kx, 0.0, 0.0], [0.0, ky, 0.0], [0.0, 0.0, kt]]


def even_edges(frame, d, drift):
    lines = frame.ys if d == 0 else frame.xs
    return [(lines[0], list(drift)), (lines[-1], list(drift))]


class FormulaTests(unittest.TestCase):
    def test_amplification_follows_equation_7_2_11_between_one_and_three(self):
        self.assertAlmostEqual(amplification(1.5), 1.5625, places=15)
        self.assertAlmostEqual(amplification(1.8), 2.25, places=15)
        self.assertEqual(amplification(1.2), 1.0)
        self.assertEqual(amplification(1.0), 1.0)
        self.assertEqual(amplification(2.5), 3.0)
        self.assertEqual((IRREGULAR_ABOVE, LARGEST_AMPLIFICATION), (1.2, 3.0))

    @unittest.skipUnless(HAS_NUMPY, "requires NumPy")
    def test_floor_values_are_the_steps_of_the_story_values(self):
        self.assertEqual(floor_values([10.0, 7.0, 3.0]).tolist(), [3.0, 4.0, 3.0])
        self.assertEqual(floor_values([5.0]).tolist(), [5.0])

    def test_seismic_design_category_reads_both_tables_and_takes_the_higher(self):
        short = {"special": ("A", "C", "D", "D"), "i": ("A", "B", "C", "D"), "ii": ("A", "B", "C", "D")}
        for grade, letters in short.items():
            for sds, sd1, letter in zip((0.1699, 0.17, 0.33, 0.50), (0.0699, 0.07, 0.14, 0.20), letters, strict=True):
                with self.subTest(grade=grade, sds=sds):
                    self.assertEqual(design_category(sds, 0.01, grade), {"short_period": letter, "one_second": "A", "governing": letter})
                    self.assertEqual(design_category(0.01, sd1, grade), {"short_period": "A", "one_second": letter, "governing": letter})
        self.assertEqual(design_category(0.3299, 0.1399, "ii")["governing"], "B")
        self.assertEqual(design_category(0.4999, 0.1999, "i")["governing"], "C")
        self.assertEqual(design_category(0.498667, 0.287467, "i"), {"short_period": "C", "one_second": "D", "governing": "D"})
        self.assertEqual(design_category(0.2, 0.05, "special"), {"short_period": "C", "one_second": "A", "governing": "C"})

    def test_summary_is_irregular_when_any_direction_is(self):
        block = summary({"x": {"irregular": False}, "y": {"irregular": True}})
        self.assertEqual((block["code"], block["eccentricity_share"], block["irregular_above"], block["largest_amplification"]),
                         (CODE, 0.05, 1.2, 3.0))
        self.assertTrue(block["irregular"])
        self.assertFalse(summary({"x": {"irregular": False}})["irregular"])


@unittest.skipUnless(HAS_NUMPY, "requires NumPy")
class HandSolutionTests(unittest.TestCase):
    def test_one_story_with_separate_sway_and_twist_stiffness(self):
        frame, stiffness = shear_building([diagonal(2e8, 1e8, 1e10)], (20.0, 10.0), [4.0])
        along_x = direction_torsion(frame, stiffness, 0, [1e6], even_edges(frame, 0, [1e-3]))
        story = along_x.block["stories"][0]
        self.assertEqual((along_x.block["plan_dimension_m"], along_x.block["eccentricity_m"]), (10.0, 0.5))
        self.assertAlmostEqual(story["torsional_moment_nm"], 5e5, places=6)
        self.assertAlmostEqual(story["displacement_ratio"], 1.05, places=12)
        self.assertEqual((story["amplification_factor"], along_x.block["irregular"]), (1.0, False))
        self.assertAlmostEqual(along_x.drift[0]["accidental_torsion"], 6.25e-5, places=15)
        self.assertAlmostEqual(along_x.drift[0]["value"], 1.0625e-3, places=15)
        self.assertEqual(along_x.drift[0]["combined_modes"], 1e-3)
        self.assertEqual(story["amplified_drift_ratio"], along_x.drift[0])
        self.assertEqual(len(along_x.cases), 2)
        along_y = direction_torsion(frame, stiffness, 1, [1e6], even_edges(frame, 1, [2e-3]))
        story = along_y.block["stories"][0]
        self.assertEqual((along_y.block["plan_dimension_m"], along_y.block["eccentricity_m"]), (20.0, 1.0))
        self.assertAlmostEqual(story["torsional_moment_nm"], 1e6, places=6)
        self.assertAlmostEqual(story["displacement_ratio"], 1.1, places=12)
        self.assertAlmostEqual(along_y.drift[0]["accidental_torsion"], 2.5e-4, places=15)

    def test_soft_twist_is_irregular_and_amplified_once(self):
        frame, stiffness = shear_building([diagonal(2e8, 1e8, 1e9)], (20.0, 10.0), [4.0])
        result = direction_torsion(frame, stiffness, 1, [1e6], even_edges(frame, 1, [2e-3]))
        story = result.block["stories"][0]
        self.assertAlmostEqual(story["displacement_ratio"], 2.0, places=12)
        self.assertTrue(result.block["irregular"])
        self.assertEqual(result.block["largest_ratio"], {"value": story["displacement_ratio"], "story": "L01"})
        self.assertAlmostEqual(story["amplification_factor"], (2 / 1.2) ** 2, places=12)
        self.assertAlmostEqual(story["amplified_torsional_moment_nm"], 1e6 * (2 / 1.2) ** 2, places=3)
        self.assertAlmostEqual(result.drift[0]["accidental_torsion"], 2.5e-3, places=14)
        self.assertAlmostEqual(story["amplified_drift_ratio"]["accidental_torsion"], 2.5e-3 * (2 / 1.2) ** 2, places=14)
        self.assertAlmostEqual(story["amplified_drift_ratio"]["value"], 2e-3 + 2.5e-3 * (2 / 1.2) ** 2, places=14)
        self.assertEqual(len(result.cases), 3)
        softer, _ = shear_building([diagonal(2e8, 1e8, 2e8)], (20.0, 10.0), [4.0])
        capped = direction_torsion(softer, shear_building([diagonal(2e8, 1e8, 2e8)], (20.0, 10.0), [4.0])[1], 1, [1e6],
                                   even_edges(softer, 1, [2e-3])).block["stories"][0]
        self.assertAlmostEqual(capped["displacement_ratio"], 6.0, places=12)
        self.assertEqual(capped["amplification_factor"], 3.0)

    def test_two_stories_add_up_story_by_story(self):
        heights = [4.0, 3.0]
        frame, stiffness = shear_building([diagonal(4e8, 3e8, 2e10), diagonal(2e8, 1.5e8, 5e9)], (16.0, 12.0), heights)
        shears = [9e5, 5e5]
        result = direction_torsion(frame, stiffness, 0, shears, even_edges(frame, 0, [1e-3, 2e-3]))
        eccentricity, half = 0.6, 6.0
        sway = [9e5 / 4e8, 9e5 / 4e8 + 5e5 / 2e8]
        twist = [eccentricity * 9e5 / 2e10, eccentricity * 9e5 / 2e10 + eccentricity * 5e5 / 5e9]
        for k, story in enumerate(result.block["stories"]):
            with self.subTest(story=k):
                self.assertAlmostEqual(story["torsional_moment_nm"], eccentricity * shears[k], places=6)
                self.assertAlmostEqual(story["displacement_ratio"], 1 + twist[k] * half / sway[k], places=12)
                self.assertEqual(story["amplification_factor"], 1.0)
        self.assertAlmostEqual(result.drift[0]["accidental_torsion"], twist[0] * half / 4.0, places=15)
        self.assertAlmostEqual(result.drift[1]["accidental_torsion"], (twist[1] - twist[0]) * half / 3.0, places=15)
        self.assertAlmostEqual(result.drift[1]["value"], 2e-3 + (twist[1] - twist[0]) * half / 3.0, places=15)
        self.assertEqual(result.block["largest_ratio"]["story"], "L02")

    def test_amplification_of_each_story_changes_the_floor_torques(self):
        heights = [4.0, 4.0]
        frame, stiffness = shear_building([diagonal(2e8, 2e8, 4e9), diagonal(2e8, 2e8, 1e9)], (20.0, 20.0), heights)
        shears = [8e5, 4e5]
        result = direction_torsion(frame, stiffness, 1, shears, even_edges(frame, 1, [1e-3, 1e-3]))
        sway = [8e5 / 2e8, 8e5 / 2e8 + 4e5 / 2e8]
        twist = [8e5 / 4e9, 8e5 / 4e9 + 4e5 / 1e9]
        ratios = [1 + twist[k] * 10 / sway[k] for k in range(2)]
        self.assertAlmostEqual(ratios[0], 1.5, places=12)
        self.assertAlmostEqual(ratios[1], 2.0, places=12)
        factors = [(ratio / 1.2) ** 2 for ratio in ratios]
        raised = [factors[0] * 8e5 / 4e9, factors[1] * 4e5 / 1e9]
        for k, story in enumerate(result.block["stories"]):
            with self.subTest(story=k):
                self.assertAlmostEqual(story["displacement_ratio"], ratios[k], places=12)
                self.assertAlmostEqual(story["amplification_factor"], factors[k], places=12)
                self.assertAlmostEqual(story["amplified_torsional_moment_nm"], factors[k] * shears[k], places=4)
                self.assertAlmostEqual(story["amplified_drift_ratio"]["accidental_torsion"], raised[k] * 10 / 4.0, places=14)
        load, state = result.cases[2]
        self.assertAlmostEqual(load[2], factors[0] * 8e5 - factors[1] * 4e5, places=4)
        self.assertAlmostEqual(load[5], factors[1] * 4e5, places=4)
        self.assertAlmostEqual(state[5] - state[2], raised[1], places=15)

    def test_offset_stiffness_makes_one_sense_worse_and_one_edge_govern(self):
        ky, kt, offset = 1e8, 6e9, 2.0
        frame, stiffness = shear_building([[[2e8, 0.0, 0.0], [0.0, ky, ky * offset], [0.0, ky * offset, kt]]], (20.0, 10.0), [4.0])
        force, eccentricity, half = 1e6, 1.0, 10.0
        determinant = ky * kt - (ky * offset) ** 2
        sway, turn = force * kt / determinant, -force * ky * offset / determinant
        ratios = []
        for sense in (1, -1):
            moved = sway - sense * eccentricity * force * ky * offset / determinant
            turned = turn + sense * eccentricity * force * ky / determinant
            ends = (moved - turned * half, moved + turned * half)
            ratios.append(max(abs(ends[0]), abs(ends[1])) / abs(moved))
        result = direction_torsion(frame, stiffness, 1, [force], [(-10.0, [3e-3]), (10.0, [1e-3])])
        story = result.block["stories"][0]
        self.assertAlmostEqual(story["displacement_ratio"], max(ratios), places=12)
        self.assertGreater(max(ratios), min(ratios) + 0.1)
        added_turn, added_sway = eccentricity * force * ky / determinant, -eccentricity * force * ky * offset / determinant
        at_first = abs(added_sway - added_turn * half) / 4.0
        at_second = abs(added_sway + added_turn * half) / 4.0
        self.assertNotAlmostEqual(at_first, at_second, places=6)
        self.assertEqual(result.drift[0]["edge_m"], -10.0)
        self.assertAlmostEqual(result.drift[0]["accidental_torsion"], at_first, places=15)
        self.assertAlmostEqual(result.drift[0]["value"], 3e-3 + at_first, places=15)
        swapped = direction_torsion(frame, stiffness, 1, [force], [(-10.0, [1e-3]), (10.0, [3e-3])])
        self.assertEqual(swapped.drift[0]["edge_m"], 10.0)
        self.assertAlmostEqual(swapped.drift[0]["accidental_torsion"], at_second, places=15)

    def test_edges_that_drift_alike_report_the_positive_edge(self):
        frame, stiffness = shear_building([diagonal(2e8, 1e8, 1e10)], (20.0, 10.0), [4.0])
        even = direction_torsion(frame, stiffness, 1, [1e6], even_edges(frame, 1, [2e-3]))
        self.assertEqual(even.drift[0]["edge_m"], 10.0)
        rounded = direction_torsion(frame, stiffness, 1, [1e6], [(-10.0, [2e-3 * (1 + 1e-13)]), (10.0, [2e-3])])
        self.assertEqual((rounded.drift[0]["edge_m"], rounded.drift[0]["combined_modes"]), (10.0, 2e-3))
        larger = direction_torsion(frame, stiffness, 1, [1e6], [(-10.0, [2e-3 * (1 + 1e-6)]), (10.0, [2e-3])])
        self.assertEqual((larger.drift[0]["edge_m"], larger.drift[0]["combined_modes"]), (-10.0, 2e-3 * (1 + 1e-6)))

    def test_shears_scale_the_moments_and_leave_the_ratio(self):
        frame, stiffness = shear_building([diagonal(4e8, 3e8, 2e10), diagonal(2e8, 1.5e8, 5e9)], (16.0, 12.0), [4.0, 3.0])
        once = direction_torsion(frame, stiffness, 1, [9e5, 5e5], even_edges(frame, 1, [1e-3, 2e-3]))
        twice = direction_torsion(frame, stiffness, 1, [1.8e6, 1e6], even_edges(frame, 1, [2e-3, 4e-3]))
        for first, second in zip(once.block["stories"], twice.block["stories"], strict=True):
            self.assertAlmostEqual(second["torsional_moment_nm"], 2 * first["torsional_moment_nm"], places=4)
            self.assertAlmostEqual(second["displacement_ratio"], first["displacement_ratio"], places=12)
        self.assertAlmostEqual(twice.drift[1]["value"], 2 * once.drift[1]["value"], places=15)

    def test_floor_that_only_turns_is_refused(self):
        frame, stiffness = shear_building([[[2e8, 0.0, 0.0], [0.0, 1e8, 5e7], [0.0, 5e7, 5e7]]], (20.0, 10.0), [4.0])
        with self.assertRaisesRegex(ValueError, "cannot be formed"):
            direction_torsion(frame, stiffness, 1, [1e6], even_edges(frame, 1, [1e-3]))
        self.assertEqual(len(direction_torsion(frame, stiffness, 0, [1e6], even_edges(frame, 0, [1e-3])).drift), 1)


class RecordedTorsionTests(unittest.TestCase):
    def test_bundled_record_states_the_moved_force_and_what_it_adds(self):
        twist = RECORD[KEY]
        self.assertEqual({key: twist[key] for key in ("code", "eccentricity_share", "irregular_above", "largest_amplification",
                                                        "irregular")},
                         {"code": "KDS 41 17 00:2022", "eccentricity_share": 0.05, "irregular_above": 1.2,
                          "largest_amplification": 3.0, "irregular": False})
        self.assertEqual(list(twist["directions"]), ["x", "y"])
        plan = RECORD["frame"]["plan_m"]
        self.assertEqual((twist["directions"]["x"]["plan_dimension_m"], twist["directions"]["y"]["plan_dimension_m"]),
                         (plan[1], plan[0]))
        self.assertEqual((twist["directions"]["x"]["eccentricity_m"], twist["directions"]["y"]["eccentricity_m"]), (0.65, 0.6))
        self.assertTrue(RECORD["checks"][KEY])
        self.assertLessEqual(RECORD["errors"]["accidental_torsion_relative"], RECORD["tolerances"]["solver_relative"])
        for axis, direction in twist["directions"].items():
            self.assertFalse(direction["irregular"])
            self.assertEqual(direction["largest_ratio"]["value"], max(row["displacement_ratio"] for row in direction["stories"]))
            for level, story in zip(RECORD["levels"], direction["stories"], strict=True):
                with self.subTest(axis=axis, story=story["id"]):
                    drift = level["drift_ratio"][axis]
                    self.assertEqual(story["id"], level["id"])
                    self.assertEqual(story["story_shear_n"], level["story_shear_n"][axis])
                    self.assertAlmostEqual(story["torsional_moment_nm"], direction["eccentricity_m"] * level["story_shear_n"][axis],
                                           places=6)
                    self.assertTrue(1.0 < story["displacement_ratio"] < 1.2)
                    self.assertEqual(story["amplification_factor"], 1.0)
                    self.assertEqual(story["amplified_torsional_moment_nm"], story["torsional_moment_nm"])
                    self.assertEqual(story["amplified_drift_ratio"], drift)
                    self.assertAlmostEqual(drift["value"], drift["combined_modes"] + drift["accidental_torsion"], places=15)
                    self.assertGreater(drift["accidental_torsion"], 0.0)
                    self.assertLess(drift["accidental_torsion"], 0.1 * drift["combined_modes"])

    def test_bundled_design_values_carry_the_category_and_the_torsional_moments(self):
        block = RECORD[DESIGN_KEY]
        self.assertEqual(block[CATEGORY_KEY], {"short_period": "D", "one_second": "D", "governing": "D"})
        worst = max(({"axis": axis, **direction["largest_ratio"]} for twist in (RECORD[KEY], RECORD[CRACKED][KEY])
                     for axis, direction in twist["directions"].items()), key=lambda row: row["value"])
        self.assertEqual(block[KEY], {"irregular": False, "amplified": False, "drift_amplified": False, "eccentricity_m": {"x": 0.65, "y": 0.6},
                                      "largest_ratio": worst, "largest_amplification": 1.0})
        self.assertIn({"key": KEY, "met": True}, block["conditions"])
        for level, source in zip(block["levels"], RECORD[CRACKED]["levels"], strict=True):
            for axis in AXES:
                self.assertAlmostEqual(level["design_torsional_moment_nm"][axis],
                                       level["design_story_shear_n"][axis] * block[KEY]["eccentricity_m"][axis], places=6)
                self.assertAlmostEqual(level["design_drift_ratio"][axis], source["drift_ratio"][axis]["value"] * 0.9, places=15)

    def test_files_list_the_torsion_of_every_story(self):
        rows = list(csv.DictReader(StringIO(story_csv(RECORD))))
        self.assertEqual(len(rows), 2 * len(RECORD["levels"]))
        first, twist = rows[0], RECORD[KEY]["directions"]["x"]["stories"][0]
        drift = RECORD["levels"][0]["drift_ratio"]["x"]
        self.assertEqual((float(first["drift_ratio"]), float(first["drift_ratio_of_combined_modes"]),
                          float(first["drift_ratio_of_accidental_torsion"])),
                         (drift["value"], drift["combined_modes"], drift["accidental_torsion"]))
        self.assertEqual((float(first["accidental_torsional_moment_nm"]), float(first["end_displacement_ratio"]),
                          float(first["torsional_amplification_factor"])),
                         (twist["torsional_moment_nm"], twist["displacement_ratio"], 1.0))
        design = list(csv.DictReader(StringIO(design_csv(RECORD))))
        self.assertEqual(float(design[0]["design_accidental_torsional_moment_nm"]),
                         RECORD[DESIGN_KEY]["levels"][0]["design_torsional_moment_nm"]["x"])

    def test_record_from_before_the_torsion_still_gives_its_story_file(self):
        older = copy.deepcopy(RECORD)
        del older[KEY]
        for level in older["levels"]:
            for axis in AXES:
                level["drift_ratio"][axis] = {key: level["drift_ratio"][axis][key] for key in ("value", "edge_m")}
        rows = list(csv.DictReader(StringIO(story_csv(older))))
        self.assertEqual((rows[0]["drift_ratio_of_accidental_torsion"], rows[0]["accidental_torsional_moment_nm"]), ("", ""))
        self.assertEqual(float(rows[0]["drift_ratio"]), RECORD["levels"][0]["drift_ratio"]["x"]["value"])

    def test_irregular_record_is_amplified_only_in_categories_c_and_d(self):
        report = copy.deepcopy(RECORD)
        del report[DESIGN_KEY]
        twist, softer = report[KEY], report[CRACKED]
        for frame, levels, factor in ((twist, report["levels"], 1.5625), (softer[KEY], softer["levels"], 1.44)):
            frame["irregular"] = frame["directions"]["y"]["irregular"] = True
            for k, story in enumerate(frame["directions"]["y"]["stories"]):
                story.update(displacement_ratio=1.2 * factor**0.5, amplification_factor=factor,
                             amplified_torsional_moment_nm=factor * story["torsional_moment_nm"])
                plain = levels[k]["drift_ratio"]["y"]
                story["amplified_drift_ratio"] = {**plain, "value": plain["combined_modes"] + factor * plain["accidental_torsion"],
                                                  "accidental_torsion": factor * plain["accidental_torsion"]}
        block = spectrum_design_values(report, SUITE_DESIGN)
        self.assertEqual((block[CATEGORY_KEY]["governing"], block[KEY]["irregular"], block[KEY]["amplified"]), ("D", True, True))
        self.assertEqual(block[KEY]["largest_amplification"], 1.5625)
        for level, source, story in zip(block["levels"], softer["levels"], softer[KEY]["directions"]["y"]["stories"], strict=True):
            self.assertAlmostEqual(level["design_torsional_moment_nm"]["y"], level["design_story_shear_n"]["y"] * 0.6 * 1.5625,
                                   places=6)
            self.assertAlmostEqual(level["design_torsional_moment_nm"]["x"], level["design_story_shear_n"]["x"] * 0.65, places=6)
            self.assertAlmostEqual(level["design_drift_ratio"]["y"], story["amplified_drift_ratio"]["value"] * 0.9, places=15)
            self.assertAlmostEqual(level["design_drift_ratio"]["x"], source["drift_ratio"]["x"]["value"] * 0.9, places=15)
        report["spectrum"].update(MODERATE)
        calm = spectrum_design_values(report, {**SUITE_DESIGN, "seismic_class": "ii"})
        self.assertEqual((calm[CATEGORY_KEY]["governing"], calm[KEY]["irregular"], calm[KEY]["amplified"]), ("B", True, False))
        self.assertEqual(calm[KEY]["largest_amplification"], 1.0)
        for level, source in zip(calm["levels"], softer["levels"], strict=True):
            self.assertAlmostEqual(level["design_torsional_moment_nm"]["y"], level["design_story_shear_n"]["y"] * 0.6, places=6)
            self.assertAlmostEqual(level["design_drift_ratio"]["y"], source["drift_ratio"]["y"]["value"] * 0.9, places=15)


@unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
class OpenSeesTorsionTests(unittest.TestCase):
    def corner_response(self, raw, axis, torques):
        import openseespy.opensees as ops

        frame, _ = building_frame(read_building(raw))
        count = len(frame.zs)
        try:
            frame.build(ops)
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            frame.apply(ops, {"diaphragm": [(0.0, 0.0, float(torque)) for torque in torques],
                              "column_vertical": [[0.0] * frame.per_level for _ in range(count)]})
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            self.assertEqual(ops.analyze(1), 0)
            moved = [0.0, *(ops.nodeDisp(frame.node(level, 0, 0), 1 + AXES.index(axis)) for level in range(1, count + 1))]
            carried = [0.0] * count
            for tag, level, i, j in frame.columns:
                end = ops.eleForce(tag)
                xi, eta = frame.xs[i] - frame.center[0], frame.ys[j] - frame.center[1]
                carried[level - 1] += xi * end[7] - eta * end[6] + end[11]
        finally:
            ops.wipe()
        drift = [abs(upper - lower) / height for lower, upper, height in zip(moved, moved[1:], frame.heights)]
        return drift, carried

    def test_corner_columns_of_a_first_order_frame_move_by_the_reported_drift(self):
        raw = model(**BOTH)
        report = analyze_response_spectrum(raw, SPECTRUM)
        self.assertTrue(report["verified"], report["checks"])
        self.assertLessEqual(report["errors"]["accidental_torsion_relative"], 1e-9)
        for axis, direction in report[KEY]["directions"].items():
            moments = [story["torsional_moment_nm"] for story in direction["stories"]]
            torques = [upper - lower for upper, lower in zip(moments, [*moments[1:], 0.0])]
            drift, carried = self.corner_response(raw, axis, torques)
            for k, level in enumerate(report["levels"]):
                with self.subTest(axis=axis, story=level["id"]):
                    row = level["drift_ratio"][axis]
                    self.assertAlmostEqual(direction["stories"][k]["torsional_moment_nm"],
                                           direction["eccentricity_m"] * level["story_shear_n"][axis], places=6)
                    self.assertAlmostEqual(carried[k] / moments[k], 1.0, places=9)
                    self.assertAlmostEqual(drift[k] / row["accidental_torsion"], 1.0, places=8)
                    self.assertAlmostEqual(row["value"], row["combined_modes"] + row["accidental_torsion"], places=15)

    def test_bundled_frame_reproduces_the_recorded_torsion(self):
        report = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), SPECTRUM, drift_limit_pct="1.5", design=SUITE_DESIGN,
                                           gravity_loads=SPECTRUM_GRAVITY)
        self.assertTrue(report["checks"][KEY])
        for axis, direction in report[KEY]["directions"].items():
            recorded = RECORD[KEY]["directions"][axis]
            self.assertEqual((direction["eccentricity_m"], direction["irregular"]), (recorded["eccentricity_m"], False))
            for story, expected in zip(direction["stories"], recorded["stories"], strict=True):
                for key in ("story_shear_n", "torsional_moment_nm", "displacement_ratio"):
                    self.assertAlmostEqual(story[key] / expected[key], 1.0, places=9)
        self.assertEqual(report[DESIGN_KEY][KEY]["amplified"], False)

    def test_uneven_column_lines_are_irregular_and_amplified_in_category_d(self):
        raw = model(**UNEVEN)
        report = analyze_response_spectrum(raw, SPECTRUM, design=SUITE_DESIGN)
        self.assertTrue(report["verified"], report["checks"])
        twist = report[KEY]
        self.assertTrue(twist["irregular"])
        self.assertFalse(twist["directions"]["x"]["irregular"])
        self.assertTrue(twist["directions"]["y"]["irregular"])
        block = report[DESIGN_KEY]
        self.assertEqual((block[CATEGORY_KEY]["governing"], block[KEY]["amplified"]), ("D", True))
        largest = 0.0
        for k, story in enumerate(twist["directions"]["y"]["stories"]):
            with self.subTest(story=story["id"]):
                level, design = report["levels"][k], block["levels"][k]
                self.assertGreater(story["displacement_ratio"], 1.2)
                self.assertAlmostEqual(story["amplification_factor"], (story["displacement_ratio"] / 1.2) ** 2, places=12)
                self.assertAlmostEqual(story["amplified_torsional_moment_nm"],
                                       story["amplification_factor"] * 1.2 * level["story_shear_n"]["y"], places=4)
                self.assertGreater(story["amplified_drift_ratio"]["value"], level["drift_ratio"]["y"]["value"])
                softer = report[CRACKED][KEY]["directions"]["y"]["stories"][k]
                self.assertGreater(softer["amplified_drift_ratio"]["value"], story["amplified_drift_ratio"]["value"])
                self.assertAlmostEqual(design["design_drift_ratio"]["y"], softer["amplified_drift_ratio"]["value"] * 0.9, places=15)
                self.assertAlmostEqual(design["design_torsional_moment_nm"]["y"],
                                       design["design_story_shear_n"]["y"] * 1.2 * story["amplification_factor"], places=4)
                largest = max(largest, story["amplification_factor"], softer["amplification_factor"])
        self.assertEqual(block[KEY]["largest_amplification"], largest)
        for story in twist["directions"]["x"]["stories"]:
            self.assertEqual(story["amplification_factor"], 1.0)
        calm = analyze_response_spectrum(raw, MODERATE, design={**SUITE_DESIGN, "seismic_class": "ii"})
        self.assertEqual((calm[DESIGN_KEY][CATEGORY_KEY]["governing"], calm[KEY]["irregular"], calm[DESIGN_KEY][KEY]["amplified"]),
                         ("B", True, False))
        for k, level in enumerate(calm[DESIGN_KEY]["levels"]):
            self.assertAlmostEqual(level["design_drift_ratio"]["y"], calm[CRACKED]["levels"][k]["drift_ratio"]["y"]["value"] * 0.9, places=15)

    def test_long_narrow_plan_twists_past_the_limit_across_its_length(self):
        report = analyze_response_spectrum(model(**NARROW), SPECTRUM)
        self.assertTrue(report["verified"], report["checks"])
        across, along = report[KEY]["directions"]["y"], report[KEY]["directions"]["x"]
        self.assertEqual((across["plan_dimension_m"], across["eccentricity_m"]), (56.0, 2.8))
        self.assertEqual((along["plan_dimension_m"], along["eccentricity_m"]), (7.0, 0.35))
        self.assertTrue(across["irregular"])
        self.assertFalse(along["irregular"])
        self.assertTrue(1.2 < across["largest_ratio"]["value"] < 1.24)
        self.assertLess(along["largest_ratio"]["value"], 1.01)

    def test_gravity_is_in_the_twist_and_in_its_check(self):
        raw = model(**BOTH, p_delta_gravity_factor=1.0)
        heavy, light = analyze_response_spectrum(raw, SPECTRUM), analyze_response_spectrum(model(**BOTH), SPECTRUM)
        self.assertTrue(heavy["verified"], heavy["checks"])
        self.assertLessEqual(heavy["errors"]["accidental_torsion_relative"], 1e-9)
        for axis in AXES:
            first, second = (report["levels"][0]["drift_ratio"][axis] for report in (heavy, light))
            self.assertGreater(first["accidental_torsion"] / first["combined_modes"],
                               second["accidental_torsion"] / second["combined_modes"] * 0.999)
            self.assertGreater(first["accidental_torsion"], second["accidental_torsion"])

    def test_one_direction_and_a_scaled_spectrum(self):
        single = analyze_response_spectrum(model(), SPECTRUM)
        self.assertEqual(list(single[KEY]["directions"]), ["x"])
        full = analyze_response_spectrum(model(**BOTH), SPECTRUM)
        half = analyze_response_spectrum(model(record_scale={"x": 0.5, "y": 1.0}), SPECTRUM)
        for first, second in zip(full[KEY]["directions"]["x"]["stories"], half[KEY]["directions"]["x"]["stories"], strict=True):
            self.assertAlmostEqual(second["torsional_moment_nm"] / first["torsional_moment_nm"], 0.5, places=9)
            self.assertAlmostEqual(second["displacement_ratio"] / first["displacement_ratio"], 1.0, places=9)
        for first, second in zip(full["levels"], half["levels"], strict=True):
            self.assertAlmostEqual(second["drift_ratio"]["x"]["accidental_torsion"] / first["drift_ratio"]["x"]["accidental_torsion"],
                                   0.5, places=9)


if __name__ == "__main__":
    unittest.main()


class SuiteTorsionRecordTests(unittest.TestCase):
    def test_suite_moves_its_story_shears_and_adds_the_largest_edge_twist(self):
        twist, levels = SUITE[KEY], SUITE["levels"]
        frame, _ = building_frame(read_building(json.dumps(SUITE["model"]).encode()))
        self.assertTrue(SUITE["checks"][KEY])
        self.assertLessEqual(SUITE["errors"]["accidental_torsion_relative"], SUITE["tolerances"]["solver_relative"])
        self.assertEqual((twist["directions"]["x"]["eccentricity_m"], twist["directions"]["y"]["eccentricity_m"]), (0.65, 0.6))
        self.assertFalse(twist["irregular"])
        for axis, direction in twist["directions"].items():
            for level, story in zip(levels, direction["stories"], strict=True):
                with self.subTest(axis=axis, story=story["id"]):
                    shear = level["peak_story_shear_n"][axis]["design"]
                    drift, records = level[SUITE_DRIFT_KEY][axis], level["peak_drift_ratio"][axis]["design"]
                    self.assertEqual(story["story_shear_n"], shear)
                    self.assertAlmostEqual(story["torsional_moment_nm"], direction["eccentricity_m"] * shear, places=6)
                    self.assertEqual(drift[RECORDS_PART], records)
                    self.assertAlmostEqual(drift["value"], records + drift["accidental_torsion"], places=15)
                    self.assertTrue(0 < drift["accidental_torsion"] < 0.1 * records)
                    self.assertIn(drift["edge_m"], [position for position, _ in plan_edges(frame, axis, [records])])

    def test_suite_design_values_carry_the_torsion_and_leave_the_records_alone(self):
        block = SUITE[DESIGN_KEY]
        reduction = block["force_factor"]
        self.assertEqual(block[CATEGORY_KEY]["governing"], "D")
        self.assertEqual((block[KEY]["irregular"], block[KEY]["amplified"], block[KEY]["largest_amplification"]),
                         (False, False, 1.0))
        self.assertIn({"key": KEY, "met": True}, block["conditions"])
        for level, source, softer in zip(block["levels"], SUITE["levels"], SUITE[CRACKED]["levels"], strict=True):
            for axis in AXES:
                correction = block["directions"][axis]["correction_factor"]
                moment = SUITE[KEY]["directions"][axis]["stories"][SUITE["levels"].index(source)]["torsional_moment_nm"]
                self.assertAlmostEqual(level["design_torsional_moment_nm"][axis], moment * reduction * correction, places=6)
                self.assertAlmostEqual(level["design_drift_ratio"][axis],
                                       softer["drift_ratio"][axis]["value"] * block["displacement_factor"], places=15)
        self.assertGreater(block["drift"]["governing"]["design_drift_ratio"],
                           max(level["peak_drift_ratio"][axis]["design"] for level in SUITE["levels"] for axis in AXES)
                           * block["displacement_factor"])
        rows = list(csv.DictReader(StringIO(design_csv(SUITE))))
        self.assertEqual(float(rows[0]["design_accidental_torsional_moment_nm"]), block["levels"][0]["design_torsional_moment_nm"]["x"])

    def test_suite_from_before_the_torsion_keeps_its_design_values(self):
        older = copy.deepcopy(SUITE)
        del older[KEY], older[DESIGN_KEY], older["checks"][KEY], older["errors"]["accidental_torsion_relative"]
        del older["member_forces"], older["gravity_member_forces"], older[CRACKED]
        for level in older["levels"]:
            del level[SUITE_DRIFT_KEY]
        block = design_values(older, SUITE_DESIGN)
        self.assertNotIn(KEY, block)
        self.assertNotIn("member_forces", block)
        self.assertNotIn("load_combinations", block)
        self.assertNotIn(KEY, [row["key"] for row in block["conditions"]])
        self.assertNotIn("design_torsional_moment_nm", block["levels"][0])
        self.assertEqual(block["levels"][0]["design_drift_ratio"]["x"],
                         older["levels"][0]["peak_drift_ratio"]["x"]["design"] * block["displacement_factor"])


@unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
class SuiteTorsionAnalysisTests(unittest.TestCase):
    def test_narrow_suite_is_irregular_and_amplified_in_category_d(self):
        raw = model(**NARROW)
        suite = analyze_suite(raw, pairs(3), target=TARGET, design=SUITE_DESIGN)
        self.assertTrue(suite["verified"], suite["checks"])
        across, along = suite[KEY]["directions"]["y"], suite[KEY]["directions"]["x"]
        self.assertTrue(across["irregular"])
        self.assertFalse(along["irregular"])
        self.assertTrue(1.2 < across["largest_ratio"]["value"] < 1.24)
        block = suite[DESIGN_KEY]
        self.assertEqual((block[CATEGORY_KEY]["governing"], block[KEY]["amplified"]), ("D", True))
        softer = suite[CRACKED][KEY]["directions"]["y"]["stories"]
        self.assertAlmostEqual(block[KEY]["largest_amplification"], max(row["amplification_factor"] for row in (*across["stories"], *softer)),
                               places=15)
        for k, level in enumerate(block["levels"]):
            row = across["stories"][k]
            self.assertAlmostEqual(row["amplification_factor"], amplification(row["displacement_ratio"]), places=15)
            self.assertAlmostEqual(level["design_torsional_moment_nm"]["y"],
                                   row["amplified_torsional_moment_nm"] * block["force_factor"]
                                   * block["directions"]["y"]["correction_factor"], places=6)
            self.assertAlmostEqual(level["design_drift_ratio"]["y"],
                                   softer[k]["amplified_drift_ratio"]["value"] * block["displacement_factor"], places=15)
            self.assertGreater(row["amplified_drift_ratio"]["accidental_torsion"],
                               suite["levels"][k][SUITE_DRIFT_KEY]["y"]["accidental_torsion"])
        low = analyze_suite(raw, pairs(3), target={**TARGET, **MODERATE}, design={**SUITE_DESIGN, "seismic_class": "ii"})
        self.assertEqual((low[DESIGN_KEY][CATEGORY_KEY]["governing"], low[DESIGN_KEY][KEY]["amplified"]), ("B", False))

