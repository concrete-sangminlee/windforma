from contextlib import redirect_stderr, redirect_stdout
import csv
from importlib.util import find_spec
from io import StringIO
import json
from math import sqrt
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma import column_sections, load_combinations, member_forces, rc_beams, rc_columns, rc_joints, rc_sections, seismic_design
from windforma.cli import main
from windforma.column_sections import Section
from windforma.frame_analysis import analyze_frame
from windforma.rc_joints import (
    AXES, BARS_MM, CHECK, ERROR, FILE, KEY, NO_BEAM_STEEL, NO_COLUMN_HEIGHT, OVERSTRENGTH, STRENGTH_LIMIT, SWAYS_TOO_FAR, beam_strengths,
    confined_faces, design, design_csv, face_strength, hook_lengths, hooks, hoop_rules, joint_section, least_column_strength,
    shear_check, shear_from_equilibrium,
)
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import building_frame
from windforma.workspace_example import (
    COLUMN_BARS, FRAME_BEAMS, FRAME_COMBINATION, FRAME_LOADS, FRAME_MODEL, FRAME_SCHEDULE, SEISMIC_MODEL, TOWER,
)

from test_rc_beams import assert_alike
from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, MATERIALS, OPTIONS, RECORDS, layered_strength, loads_of


SECTION = {"width_mm": 400.0, "depth_mm": 700.0, "effective_depth_mm": 635.0}
MODEL = {"column_width_x_m": 0.7, "column_depth_y_m": 0.6, "beam_width_m": 0.4, "beam_depth_m": 0.7}
LINES = (0.0, 6.0, 12.0)
STORIES = ("L01", "L02", "L03", "L04")
HEIGHTS = [5.0, 4.0, 4.0, 3.0]


def members_of(report):
    return report["members"] if "members" in report else report[member_forces.KEY]


def heights_of(report):
    levels = [0.0, *(level["z_m"] for level in report["levels"])]
    return [upper - lower for lower, upper in zip(levels, levels[1:])]


def frame():
    columns = [{"story": story, "x_m": x, "y_m": y} for story in STORIES for x in LINES for y in LINES]
    beams = [{"level": story, "direction": "x", "start_xy_m": [a, y], "end_xy_m": [b, y]}
             for story in STORIES for y in LINES for a, b in zip(LINES, LINES[1:])]
    beams += [{"level": story, "direction": "y", "start_xy_m": [x, a], "end_xy_m": [x, b]}
              for story in STORIES for x in LINES for a, b in zip(LINES, LINES[1:])]
    return columns, beams


def beam_block(beams, top=2000.0, bottom=1000.0, midspan=1200.0, rules=True, materials=MATERIALS):
    places = {"start": (top, bottom), "midspan": (0.0, midspan), "end": (top, bottom)}
    rows = [{"flexure": {place: {"top": {"steel_mm2": up}, "bottom": {"steel_mm2": down}} for place, (up, down) in places.items()}}
            for _ in beams]
    block = {"inputs": dict(materials), "section": dict(SECTION), "beams": rows, rc_beams.JOINTS_KEY: {"beyond_limit": []}}
    if rules:
        block[rc_beams.RULES_KEY] = {"system": rc_beams.INTERMEDIATE}
    return block


def column_block(columns, steel=8400.0, bars=4):
    return {"inputs": {**MATERIALS, "bars_per_face": bars},
            "columns": [{"flexure": {"steel_mm2": steel, "adequate": True}, "stable": True} for _ in columns]}


def by_hand(top, bottom, count, height_m, share, stress, concrete=40.0):
    worst = 0.0
    for areas in ((top, bottom),) if count == 2 else ((top,), (bottom,)):
        pull = sum(area * stress for area in areas)
        moment = sum(area * stress * (635.0 - area * stress / (2 * 0.85 * concrete * 400.0)) for area in areas)
        worst = max(worst, pull - share * moment / (1000.0 * height_m))
    return worst


class JointSectionTests(unittest.TestCase):
    def test_joint_area_is_the_whole_depth_times_a_width_the_beam_can_reach(self):
        self.assertEqual(joint_section(MODEL, "x"), {"depth_mm": 700.0, "width_mm": 600.0, "column_width_mm": 600.0})
        self.assertEqual(joint_section(MODEL, "y"), {"depth_mm": 600.0, "width_mm": 700.0, "column_width_mm": 700.0})
        wall = {**MODEL, "column_width_x_m": 0.4, "column_depth_y_m": 1.5, "beam_width_m": 0.3}
        self.assertEqual(joint_section(wall, "x")["width_mm"], 700.0)

    def test_faces_count_only_where_a_beam_covers_three_quarters(self):
        wide = {**MODEL, "beam_width_m": 0.55}
        for model, beams, expected in (
                (wide, {"x": 2, "y": 2}, (4, 1.7)), (wide, {"x": 2, "y": 1}, (3, 1.25)), (wide, {"x": 1, "y": 1}, (2, 1.0)),
                (wide, {"x": 1, "y": 2}, (3, 1.25)), ({**wide, "beam_width_m": 0.5}, {"x": 2, "y": 2}, (2, 1.25)),
                ({**wide, "beam_width_m": 0.5}, {"x": 1, "y": 2}, (1, 1.0)), (MODEL, {"x": 2, "y": 2}, (0, 1.0)),
                ({**MODEL, "beam_width_m": 0.45}, {"x": 2, "y": 1}, (2, 1.25))):
            with self.subTest(beam=model["beam_width_m"], beams=beams):
                found = confined_faces(model, beams)
                self.assertEqual((found["faces"], found["multiple"]), expected)


class JointShearTests(unittest.TestCase):
    def test_shear_of_an_inner_and_an_edge_joint_by_hand(self):
        steel = {"top": 2000.0, "bottom": 1000.0}
        inner, error = shear_check(steel, 2, 4.0, 1.0, SECTION, MATERIALS, 500.0)
        self.assertEqual(inner["bar_force_n"], 1.5e6)
        self.assertAlmostEqual(inner["beam_moment_nm"], 598235.294 + 308308.824, delta=0.01)
        self.assertAlmostEqual(inner["shear_n"], 1.5e6 - 906544.118 / 4.0, delta=0.01)
        self.assertLess(error, 1e-12)
        edge, _ = shear_check(steel, 1, 4.0, 1.0, SECTION, MATERIALS, 500.0)
        self.assertAlmostEqual(edge["shear_n"], 1e6 - 598235.294 / 4.0, delta=0.01)
        self.assertEqual(shear_check({"top": 500.0, "bottom": 900.0}, 1, 4.0, 0.0, SECTION, MATERIALS, 500.0)[0]["shear_n"], 450000.0)

    def test_the_free_body_finds_an_error_in_the_shear(self):
        pulls = [(1e6, "top"), (5e5, "bottom")]
        shear = shear_check({"top": 2000.0, "bottom": 1000.0}, 2, 4.0, 1.0, SECTION, MATERIALS, 500.0)[0]["shear_n"]
        self.assertAlmostEqual(shear_from_equilibrium(pulls, SECTION, MATERIALS, 4000.0, 1.0) / shear, 1.0, places=12)
        self.assertGreater(abs(shear_from_equilibrium(pulls, SECTION, MATERIALS, 3500.0, 1.0) / shear - 1), 0.01)

    def test_the_free_body_agrees_for_every_concrete_strength(self):
        for concrete in (24.0, 60.0, 90.0):
            materials = {**MATERIALS, "concrete_strength_mpa": concrete}
            self.assertLess(shear_check({"top": 2000.0, "bottom": 1000.0}, 2, 4.0, 1.0, SECTION, materials, 500.0)[1], 1e-9)

    def test_bars_added_within_the_room_never_overload_a_joint(self):
        random = Random(40)
        for _ in range(3000):
            steel = {"top": random.uniform(100, 3000), "bottom": random.uniform(100, 3000)}
            count, height, share = random.randint(1, 2), random.uniform(3.0, 6.0), random.choice((0.0, 0.5, 1.0))
            stress = random.choice((400.0, 500.0))
            before = shear_check(steel, count, height, share, SECTION, MATERIALS, stress)[0]["shear_n"]
            room, split = random.uniform(0, 1500), random.random()
            more = {"top": steel["top"] + split * room, "bottom": steel["bottom"] + (1 - split) * room}
            after = shear_check(more, count, height, share, SECTION, MATERIALS, stress)[0]["shear_n"]
            self.assertLessEqual(after, before + room * stress * (1 + 1e-9))


class BeamStrengthTests(unittest.TestCase):
    def test_compression_steel_counts_only_where_it_helps_the_beam(self):
        light = 0.85 * 1000 * 400 * (635 - 1000 * 400 / (2 * 0.85 * 40 * 400))
        self.assertAlmostEqual(face_strength(1000.0, SECTION, MATERIALS), light, delta=1e-3)
        pulled = 5000 * 400
        block = 0.85 * 40 * 400 * 65.0
        heavy = 0.85 * (block * (635 - 32.5) + (pulled - block) * (635 - 65))
        self.assertAlmostEqual(face_strength(5000.0, SECTION, MATERIALS), heavy, delta=1e-3)
        single = 0.85 * pulled * (635 - pulled / (2 * 0.85 * 40 * 400))
        self.assertGreater(heavy, single)

    def test_high_strength_concrete_takes_the_lower_block_stress(self):
        materials = {**MATERIALS, "concrete_strength_mpa": 90.0}
        eta = rc_sections.stress_block(90.0)["eta"]
        self.assertLess(eta, 0.9)
        self.assertAlmostEqual(face_strength(2000.0, SECTION, materials),
                               0.85 * 800000 * (635 - 800000 / (2 * eta * 0.85 * 90 * 400)), delta=1e-3)

    def test_beam_sum_is_never_below_the_strength_the_beam_design_counts_on(self):
        random = Random(41)
        for _ in range(200):
            materials = {**MATERIALS, "concrete_strength_mpa": random.choice((24.0, 40.0, 60.0, 90.0)),
                         "rebar_yield_mpa": random.choice((400.0, 500.0, 600.0))}
            steel = {"top": random.uniform(300, 4000), "bottom": random.uniform(300, 4000)}
            counted = [rc_sections.strength_of_steel_nmm(area, 400.0, 635.0, materials["concrete_strength_mpa"],
                                                         materials["rebar_yield_mpa"]) / 1000 for area in steel.values()]
            both, error = beam_strengths(steel, 2, SECTION, materials)
            self.assertGreaterEqual(both, sum(counted) * (1 - 1e-9))
            self.assertGreaterEqual(beam_strengths(steel, 1, SECTION, materials)[0], max(counted) * (1 - 1e-9))
            self.assertLess(error, 1e-9)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ColumnStrengthTests(unittest.TestCase):
    def test_the_least_strength_is_found_between_the_ends_of_the_axial_range(self):
        import numpy as np

        section = Section(400.0, 700.0, 65.0, 5, 90.0, 400.0)
        steel = 0.01 * section.gross
        least, error = least_column_strength(section, [3236e3], [5539e3], [steel])
        forces = np.linspace(3236e3, 5539e3, 4001)
        along_y = section.moment_strength(forces, np.full(4001, np.pi / 2), np.full(4001, steel))[0] / 1e3
        self.assertAlmostEqual(float(least[0, 1]) / float(along_y.min()), 1.0, delta=2e-4)
        self.assertLess(float(along_y.min()), 0.98 * min(float(along_y[0]), float(along_y[-1])))
        self.assertLess(error, 1e-9)

    def test_the_least_strength_agrees_with_a_sum_over_the_bar_layers(self):
        section = Section(700.0, 500.0, 65.0, 4, 40.0, 400.0)
        least, _ = least_column_strength(section, [1e6], [4e6], [7000.0])
        for k, (depth, across) in enumerate(((700.0, 500.0), (500.0, 700.0))):
            found = []
            for step in range(61):
                force = 1e6 + step * 5e4
                low, high = 1.0, 3 * depth
                for _ in range(80):
                    middle = (low + high) / 2
                    if layered_strength(depth, across, 4, 7000.0, middle)[0] < force:
                        low = middle
                    else:
                        high = middle
                found.append(layered_strength(depth, across, 4, 7000.0, high)[1] / 1e3)
            self.assertAlmostEqual(float(least[0, k]) / min(found), 1.0, delta=2e-3)


class DetailTests(unittest.TestCase):
    def test_hook_and_straight_lengths_follow_the_code_by_hand(self):
        hook, straight = hook_lengths(25.4, MATERIALS)
        self.assertAlmostEqual(hook, 0.24 * 25.4 * 400 / sqrt(40), places=9)
        self.assertAlmostEqual(straight, 0.043 * 25.4 * 400 + 3 * 25.4 + 25.4, places=9)
        strong = {**MATERIALS, "concrete_strength_mpa": 90.0}
        self.assertAlmostEqual(hook_lengths(25.4, strong)[0], 0.24 * 25.4 * 400 / 8.4, places=9)
        self.assertAlmostEqual(hook_lengths(34.9, MATERIALS)[1], 0.043 * 34.9 * 400 + 5 * 34.9, places=9)
        self.assertEqual(hook_lengths(9.53, strong)[0], 150.0)
        weak = {**MATERIALS, "concrete_strength_mpa": 24.0}
        self.assertAlmostEqual(hook_lengths(25.4, weak)[1], 0.25 * 25.4 * 400 / sqrt(24) + 4 * 25.4, places=9)
        self.assertEqual(hook_lengths(9.53, {**MATERIALS, "rebar_yield_mpa": 300.0})[1], 200.0 + 4 * 9.53)

    def test_the_largest_hooked_bar_fits_and_the_next_does_not(self):
        shape = {"depth_mm": 700.0, "column_width_mm": 700.0}
        for rules, expected in ((None, "D35"), (rc_beams.INTERMEDIATE, "D25")):
            found = hooks(shape, 400.0, MATERIALS, rules)
            self.assertEqual((found["available_mm"], found["largest_bar"], found["through_bar"]), (615.0, expected, "D35"))
            self.assertLessEqual(found["length_mm"], 615.0)
        self.assertGreater(max(hook_lengths(BARS_MM["D29"], MATERIALS)), 615.0)
        small = hooks({"depth_mm": 250.0, "column_width_mm": 250.0}, 200.0, {**MATERIALS, "rebar_yield_mpa": 500.0}, None)
        self.assertEqual((small["largest_bar"], small["length_mm"], small["roof_ties_mm"]), (None, None, None))
        self.assertEqual(hooks(shape, 400.0, {**MATERIALS, "rebar_yield_mpa": 500.0}, None)["through_bar"], "D25")

    def test_thin_cover_at_the_roof_asks_for_close_ties_only_beside_a_wide_beam(self):
        shape = {"depth_mm": 700.0, "column_width_mm": 420.0}
        self.assertAlmostEqual(hooks(shape, 400.0, MATERIALS, rc_beams.INTERMEDIATE)["roof_ties_mm"], 3 * 25.4)
        self.assertIsNone(hooks({**shape, "column_width_mm": 500.0}, 400.0, MATERIALS, rc_beams.INTERMEDIATE)["roof_ties_mm"])
        self.assertIsNone(hooks(shape, 400.0, {**MATERIALS, "bar_centre_mm": 90.0}, rc_beams.INTERMEDIATE)["roof_ties_mm"])
        thin = hooks({**shape, "depth_mm": 400.0}, 400.0, MATERIALS, rc_beams.INTERMEDIATE)
        self.assertEqual(thin["roof_ties_mm"], 3 * BARS_MM[thin["largest_bar"]])
        self.assertLess(BARS_MM[thin["largest_bar"]], 25.4)

    def test_hoops_are_the_least_area_and_the_spacing_of_the_column(self):
        found = hoop_rules(MODEL, MATERIALS, None)
        root = max(0.0625 * sqrt(40), 0.35)
        self.assertAlmostEqual(found["mm2_per_m"]["x"], root * 600 / 400 * 1000)
        self.assertAlmostEqual(found["mm2_per_m"]["y"], root * 700 / 400 * 1000)
        self.assertEqual((found["spacing_limit_mm"], found["spacing_bar_diameters"], found["never_below_mm"]), (300.0, 16.0, 200.0))
        self.assertNotIn("weak_column_rule", found)
        wall = {**MODEL, "column_width_x_m": 0.4, "column_depth_y_m": 1.5, "beam_width_m": 0.3}
        weaker_ties = hoop_rules(wall, {**MATERIALS, "stirrup_yield_mpa": 300.0}, None)["mm2_per_m"]
        self.assertAlmostEqual(weaker_ties["x"], root * 1500 / 300 * 1000)
        self.assertAlmostEqual(weaker_ties["y"], root * 400 / 300 * 1000)
        small = {**MODEL, "column_width_x_m": 0.3, "column_depth_y_m": 0.3}
        self.assertEqual(hoop_rules(small, MATERIALS, None)["spacing_limit_mm"], 200.0)
        frame_rules = hoop_rules(small, MATERIALS, rc_beams.INTERMEDIATE)
        self.assertEqual((frame_rules["spacing_limit_mm"], frame_rules["spacing_bar_diameters"], frame_rules["never_below_mm"]),
                         (150.0, 8.0, None))
        self.assertEqual(frame_rules["weak_column_rule"]["spacing_limit_mm"], 150.0)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DesignTests(unittest.TestCase):
    def setUp(self):
        self.columns, self.beams = frame()

    def place(self, story, x, y):
        return self.columns.index({"story": story, "x_m": x, "y_m": y})

    def meeting(self, story, x, y, axis):
        return [(index, end) for index, beam in enumerate(self.beams) if beam["level"] == story and beam["direction"] == axis
                for end, key in (("start", "start_xy_m"), ("end", "end_xy_m")) if beam[key] == [x, y]]

    def test_every_joint_takes_its_beams_its_height_and_its_share_of_the_column_shear(self):
        block = design(self.columns, self.beams, MODEL, beam_block(self.beams), HEIGHTS)
        self.assertEqual((block["bar_stress_mpa"], block["counts"]["joints"], block["adequate"]), (500.0, 36, True))
        for story, height, inner, edge in (("L01", 4.5, 1.0, 1.0), ("L02", 4.0, 1.0, 1.0), ("L03", 3.5, 0.5, 0.0), ("L04", 3.0, 0.0, 0.0)):
            for x, y, counts in ((0.0, 0.0, (1, 1)), (6.0, 0.0, (2, 1)), (6.0, 6.0, (2, 2)), (12.0, 6.0, (1, 2))):
                row = block["joints"][self.place(story, x, y)]
                self.assertEqual((row["height_m"], row["roof"]), (height, story == "L04"))
                for axis, count, area in zip(AXES, counts, (700.0 * 600.0,) * 2):
                    with self.subTest(story=story, x=x, y=y, axis=axis):
                        part = row[axis]
                        share = inner if count == 2 else edge
                        self.assertEqual((part["beams"], part["column_shear_share"]), (count, share))
                        self.assertAlmostEqual(part["shear_n"], by_hand(2000.0, 1000.0, count, height, share, 500.0), delta=1e-3)
                        self.assertAlmostEqual(part["strength_n"], 0.75 * sqrt(40) * area, delta=1e-3)
                        self.assertAlmostEqual(part["utilization"], part["shear_n"] / part["strength_n"], places=12)
                        self.assertAlmostEqual(part["spare_steel_mm2"], (part["strength_n"] - part["shear_n"]) / 500.0, places=6)

    def test_a_joint_takes_the_largest_steel_around_it_and_a_quarter_of_the_midspan(self):
        block = beam_block(self.beams)
        around = self.meeting("L02", 6.0, 6.0, "x")
        self.assertEqual(len(around), 2)
        first, second = around
        block["beams"][first[0]]["flexure"][first[1]]["top"]["steel_mm2"] = 2600.0
        block["beams"][second[0]] = {"flexure": {**block["beams"][second[0]]["flexure"],
                                                 "midspan": {"top": {"steel_mm2": 0.0}, "bottom": {"steel_mm2": 4800.0}}}}
        found = design(self.columns, self.beams, MODEL, block, HEIGHTS)["joints"]
        part = found[self.place("L02", 6.0, 6.0)]["x"]
        self.assertEqual((part["top_steel_mm2"], part["bottom_steel_mm2"]), (2600.0, 1200.0))
        self.assertEqual(found[self.place("L02", 6.0, 6.0)]["y"]["top_steel_mm2"], 2000.0)
        self.assertEqual(found[self.place("L03", 6.0, 6.0)]["x"]["bottom_steel_mm2"], 1000.0)

    def test_an_overloaded_joint_is_counted_and_an_ordinary_frame_takes_the_yield_strength(self):
        heavy = design(self.columns, self.beams, MODEL, beam_block(self.beams, top=3600.0, bottom=2400.0), HEIGHTS)
        weak = [row for row in heavy["joints"] if not row["adequate"]]
        self.assertEqual((heavy["adequate"], heavy["counts"]["inadequate"]), (False, len(weak)))
        self.assertTrue(weak and all(max(row[axis]["utilization"] for axis in AXES) > 1 for row in weak))
        self.assertEqual(min(row[axis]["spare_steel_mm2"] for row in weak for axis in AXES), 0.0)
        self.assertEqual(sum(row["inadequate"] for row in heavy["stories"]), len(weak))
        plain = design(self.columns, self.beams, MODEL, beam_block(self.beams, rules=False), HEIGHTS)
        self.assertEqual((plain["bar_stress_mpa"], plain["system"], plain["overstrength"]), (400.0, None, 1.0))
        self.assertNotIn("weaker_columns", plain["counts"])
        self.assertNotIn("strength_ratio", plain["stories"][0])

    def test_one_overloaded_direction_fails_the_joint(self):
        for top, bottom, expected in ((6500.0, 1000.0, None), (None, 2000.0, 1.01)):
            block = beam_block(self.beams, bottom=bottom, midspan=0.0)
            strength = 0.75 * sqrt(40) * 700 * 600
            if top is None:
                low, high = 0.0, 9000.0
                for _ in range(100):
                    top = (low + high) / 2
                    low, high = (top, high) if by_hand(top, bottom, 2, 4.0, 1.0, 500.0) < expected * strength else (low, top)
            for index, end in self.meeting("L02", 6.0, 6.0, "x"):
                block["beams"][index]["flexure"][end]["top"]["steel_mm2"] = top
            found = design(self.columns, self.beams, MODEL, block, HEIGHTS)
            row = found["joints"][self.place("L02", 6.0, 6.0)]
            with self.subTest(top=top):
                self.assertAlmostEqual(row["x"]["utilization"], by_hand(top, bottom, 2, 4.0, 1.0, 500.0) / strength, places=9)
                self.assertGreater(row["x"]["utilization"], 1.0)
                self.assertLess(row["y"]["utilization"], 1.0)
                self.assertEqual((row["x"]["adequate"], row["y"]["adequate"], row["adequate"]), (False, True, False))
                over = sum(max(joint[axis]["utilization"] for axis in AXES) > 1 for joint in found["joints"])
                self.assertEqual((found["counts"]["inadequate"], found["adequate"]), (over, False))
        self.assertAlmostEqual(row["x"]["utilization"], 1.01, places=9)

    def test_strength_takes_the_faces_the_joint_width_and_the_capped_root(self):
        wall = {**MODEL, "column_width_x_m": 0.5, "column_depth_y_m": 1.5, "beam_width_m": 0.45}
        for concrete in (24.0, 80.0):
            block = beam_block(self.beams, materials={**MATERIALS, "concrete_strength_mpa": concrete})
            found = design(self.columns, self.beams, wall, {**block, "section": {**SECTION, "width_mm": 450.0}}, HEIGHTS)["joints"]
            for x, y, multiple in ((6.0, 6.0, 1.25), (0.0, 6.0, 1.25), (6.0, 0.0, 1.0)):
                row = found[self.place("L02", x, y)]
                stress = 0.75 * multiple * min(sqrt(concrete), 8.4)
                with self.subTest(concrete=concrete, x=x, y=y):
                    self.assertAlmostEqual(row["x"]["strength_n"], stress * 950 * 500, delta=1e-3)
                    self.assertAlmostEqual(row["y"]["strength_n"], stress * 500 * 1500, delta=1e-3)

    def test_a_wrong_result_shows_in_the_joint_check(self):
        count = len(self.columns)
        arguments = (self.columns, self.beams, MODEL, beam_block(self.beams), HEIGHTS, column_block(self.columns),
                     ([1e6] * count, [2e6] * count))
        self.assertLess(design(*arguments)["strength_relative"], 1e-9)
        polygon, calls = column_sections.polygon_strength, []

        def wrong_once(*values):
            calls.append(values)
            force, *moments = polygon(*values)
            return (force * 1.01 if len(calls) == 1 else force, *moments)

        for target, name, wrong in ((rc_joints, "shear_from_equilibrium", lambda *values: 0.0),
                                    (rc_joints, "searched_strength", lambda *values: 1.0),
                                    (column_sections, "polygon_strength", wrong_once)):
            with self.subTest(name=name), patch.object(target, name, wrong):
                self.assertGreater(design(*arguments)["strength_relative"], STRENGTH_LIMIT)

    def test_joints_that_cannot_be_judged_never_pass(self):
        block = beam_block(self.beams)
        index, end = self.meeting("L01", 0.0, 0.0, "x")[0]
        block["beams"][index]["flexure"][end]["top"]["steel_mm2"] = None
        found = design(self.columns, self.beams, MODEL, block, HEIGHTS)
        row = found["joints"][self.place("L01", 0.0, 0.0)]
        self.assertEqual((row["not_checked"], row["adequate"], row["x"]["utilization"]), (NO_BEAM_STEEL, False, None))
        self.assertEqual((found["counts"][NO_BEAM_STEEL], found["counts"]["inadequate"], found["adequate"]), (1, 0, False))
        self.assertEqual([(story["inadequate"], story["not_checked"]) for story in found["stories"]], [(0, 1), (0, 0), (0, 0), (0, 0)])
        block = beam_block(self.beams)
        block["beams"][index]["flexure"]["midspan"]["bottom"]["steel_mm2"] = None
        self.assertEqual(design(self.columns, self.beams, MODEL, block, HEIGHTS)["counts"][NO_BEAM_STEEL], 2)
        block = beam_block(self.beams)
        block[rc_beams.JOINTS_KEY]["beyond_limit"] = ["L02"]
        swaying = design(self.columns, self.beams, MODEL, block, HEIGHTS)
        self.assertEqual({column["story"] for column, row in zip(self.columns, swaying["joints"]) if row["not_checked"] == SWAYS_TOO_FAR},
                         {"L01", "L02"})
        self.assertEqual((swaying["counts"][SWAYS_TOO_FAR], swaying["adequate"]), (18, False))
        deep = design(self.columns, self.beams, {**MODEL, "beam_depth_m": 3.0}, beam_block(self.beams), HEIGHTS)
        self.assertEqual((deep["counts"][NO_COLUMN_HEIGHT], deep["adequate"]), (18, False))
        block[rc_beams.JOINTS_KEY]["beyond_limit"] = ["L04"]
        both = design(self.columns, self.beams, {**MODEL, "beam_depth_m": 3.0}, block, HEIGHTS)["counts"]
        self.assertEqual((both[NO_COLUMN_HEIGHT], both[SWAYS_TOO_FAR]), (18, 0))

    def test_a_column_no_hook_fits_in_fails_the_check(self):
        small = {**MODEL, "column_width_x_m": 0.3, "column_depth_y_m": 0.3}
        found = design(self.columns, self.beams, small, beam_block(self.beams, top=300.0, bottom=150.0, midspan=200.0), HEIGHTS)
        self.assertEqual((found["counts"]["inadequate"], found["hooks"]["x"]["largest_bar"], found["adequate"]), (0, None, False))
        self.assertEqual(found["beam_wider_than_column"], {"x": True, "y": True})
        flat = {**MODEL, "column_width_x_m": 0.2, "column_depth_y_m": 1.0, "beam_width_m": 0.2}
        block = {**beam_block(self.beams, top=300.0, bottom=150.0, midspan=200.0), "section": {**SECTION, "width_mm": 200.0}}
        found = design(self.columns, self.beams, flat, block, HEIGHTS)
        self.assertEqual((found["counts"]["inadequate"], found["hooks"]["x"]["largest_bar"], found["adequate"]), (0, None, False))
        self.assertIsNotNone(found["hooks"]["y"]["largest_bar"])
        self.assertEqual(found["beam_wider_than_column"], {"x": False, "y": False})

    def test_columns_are_compared_with_the_beams_above_and_below_a_joint(self):
        block, count = beam_block(self.beams, top=2200.0, bottom=1700.0), len(self.columns)
        columns = column_block(self.columns, steel=4300.0)
        axial = ([1e6] * count, [2e6] * count)
        found = design(self.columns, self.beams, MODEL, block, HEIGHTS, columns, axial)
        section = Section(700.0, 600.0, 65.0, 4, 40.0, 400.0)
        least = least_column_strength(section, [1e6], [2e6], [4300.0])[0][0]
        for story, stacked in (("L02", 2), ("L04", 1)):
            for x, meeting in ((0.0, 1), (6.0, 2)):
                part = found["joints"][self.place(story, x, 6.0)]["x"]
                faces = [0.85 * area * 400 * (635 - area * 400 / 27200) / 1000 for area in (2200.0, 1700.0)]
                beams = sum(faces) if meeting == 2 else max(faces)
                self.assertAlmostEqual(part["columns_nm"], stacked * float(least[0]), delta=1e-3)
                self.assertAlmostEqual(part["beams_nm"], beams, delta=1e-3)
                self.assertEqual(part["columns_stronger"], stacked * float(least[0]) > beams)
                self.assertAlmostEqual(part["strength_ratio"], stacked * float(least[0]) / beams, places=9)
        roof = found["joints"][self.place("L04", 6.0, 6.0)]
        self.assertFalse(roof["y"]["columns_stronger"])
        self.assertTrue(roof["adequate"])
        weaker = sum(1 for row in found["joints"] if False in (row["x"]["columns_stronger"], row["y"]["columns_stronger"]))
        self.assertEqual(found["counts"]["weaker_columns"], weaker)
        self.assertEqual(sum(row["weaker_columns"] for row in found["stories"]), weaker)
        self.assertGreater(weaker, 0)

    def test_steel_added_within_the_room_keeps_the_columns_stronger(self):
        count = len(self.columns)
        arguments = (HEIGHTS, column_block(self.columns), ([1e6] * count, [2e6] * count))
        part = design(self.columns, self.beams, MODEL, beam_block(self.beams), *arguments)["joints"][self.place("L02", 6.0, 6.0)]["x"]
        for share in (0.0, 0.5, 1.0):
            more = {"top": 2000.0 + share * part["spare_beam_steel_mm2"], "bottom": 1200.0 + (1 - share) * part["spare_beam_steel_mm2"]}
            self.assertLessEqual(beam_strengths(more, 2, SECTION, MATERIALS)[0], part["columns_nm"] * (1 + 1e-9))

    def test_a_column_without_a_strength_is_not_compared(self):
        count, columns = len(self.columns), column_block(self.columns)
        columns["columns"][self.place("L03", 6.0, 6.0)]["stable"] = False
        columns["columns"][self.place("L01", 0.0, 0.0)]["flexure"] = {"steel_mm2": None, "adequate": False}
        low, high = [1e6] * count, [2e6] * count
        high[self.place("L04", 12.0, 12.0)] = 9e7
        low[self.place("L04", 0.0, 12.0)] = -9e7
        found = design(self.columns, self.beams, MODEL, beam_block(self.beams), HEIGHTS, columns, (low, high))
        without = {(column["story"], column["x_m"], column["y_m"]) for column, row in zip(self.columns, found["joints"])
                   if row["x"]["columns_stronger"] is None}
        self.assertEqual(without, {("L02", 6.0, 6.0), ("L03", 6.0, 6.0), ("L01", 0.0, 0.0), ("L03", 12.0, 12.0), ("L04", 12.0, 12.0),
                                   ("L03", 0.0, 12.0), ("L04", 0.0, 12.0)})
        self.assertEqual((found["counts"]["not_compared"], found["counts"]["weaker_columns"]), (7, 0))
        self.assertTrue(found["adequate"])


    def test_every_column_of_the_table_holds_its_value(self):
        count = len(self.columns)
        block = design(self.columns, self.beams, MODEL, beam_block(self.beams), HEIGHTS, column_block(self.columns),
                       ([1e6] * count, [2e6] * count))
        rows = list(csv.DictReader(StringIO(design_csv(self.columns, block))))
        place = self.place("L03", 6.0, 0.0)
        joint = block["joints"][place]
        for axis, row, size in zip(AXES, rows[2 * place:2 * place + 2], ((600.0, 700.0), (700.0, 600.0)), strict=True):
            part = joint[axis]
            expected = {
                "x_m": 6.0, "y_m": 0.0, "beams_meeting": part["beams"], "top_steel_mm2": 2000.0, "bottom_steel_mm2": 1000.0,
                "bar_stress_mpa": 500.0, "bar_force_n": part["bar_force_n"], "beam_moment_nm": part["beam_moment_nm"],
                "story_height_m": 3.5, "column_shear_share": 0.5 if axis == "x" else 0.0, "column_shear_n": part["column_shear_n"],
                "joint_shear_n": part["shear_n"], "confined_faces": 0, "strength_multiple": 1.0, "joint_width_mm": size[0],
                "joint_depth_mm": size[1], "design_strength_n": part["strength_n"], "utilization": part["utilization"],
                "spare_steel_mm2": part["spare_steel_mm2"], "hoops_mm2_per_m": max(0.0625 * sqrt(40), 0.35) * size[0] / 400 * 1000,
                "column_strength_nm": part["columns_nm"], "beam_strength_nm": part["beams_nm"], "strength_ratio": part["strength_ratio"],
                "spare_beam_steel_mm2": part["spare_beam_steel_mm2"]}
            words = {"story_id": "L03", "direction": axis, "adequate": "yes", "not_checked": "", "columns_stronger": "yes"}
            self.assertEqual(set(row), {*expected, *words})
            self.assertEqual({key: row[key] for key in words}, words)
            for key, value in expected.items():
                self.assertAlmostEqual(float(row[key]), value, delta=1e-9 * max(abs(value), 1.0), msg=(axis, key))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedJointCheckTests(unittest.TestCase):
    def test_bundled_records_hold_the_check_of_every_joint(self):
        for name, report in RECORDS.items():
            block, wind = report[KEY], name == "wind"
            with self.subTest(record=name):
                self.assertTrue(report["verified"] and report["checks"][CHECK] and block["adequate"])
                self.assertEqual(list(report["checks"])[-3], CHECK)
                self.assertEqual((report["errors"][ERROR], report["tolerances"][ERROR]), (block["strength_relative"], STRENGTH_LIMIT))
                self.assertLessEqual(block["strength_relative"], 1e-9)
                self.assertEqual(block["inputs"], report[rc_beams.KEY]["inputs"])
                self.assertEqual(len(block["joints"]), len(members_of(report)["columns"]))
                self.assertEqual((block["system"], block["overstrength"]),
                                 (None, 1.0) if wind else (rc_beams.INTERMEDIATE, OVERSTRENGTH))
                self.assertEqual("weaker_columns" in block["counts"], not wind)
                self.assertEqual(block["directions_shaken"], None if wind else ["x", "y"])

    def test_every_recorded_shear_follows_from_the_beams_that_meet_there(self):
        for name, report in RECORDS.items():
            members, rows = members_of(report), report[rc_beams.KEY]["beams"]
            heights, names = heights_of(report), [level["id"] for level in report["levels"]]
            stress = 400.0 if name == "wind" else 500.0
            around = {}
            for beam, row in zip(members["beams"], rows, strict=True):
                for end, key in (("start", "start_xy_m"), ("end", "end_xy_m")):
                    flexure = row["flexure"]
                    around.setdefault((beam["level"], *beam[key], beam["direction"]), []).append(
                        (flexure[end]["top"]["steel_mm2"],
                         max(flexure[end]["bottom"]["steel_mm2"], flexure["midspan"]["bottom"]["steel_mm2"] / 4)))
            most = 0.0
            for column, joint in zip(members["columns"], report[KEY]["joints"], strict=True):
                level = names.index(column["story"])
                near = len(names) - 1 - level
                for axis in AXES:
                    ends = around[column["story"], column["x_m"], column["y_m"], axis]
                    top, bottom = (max(values) for values in zip(*ends))
                    share = {0: 0.0, 1: 0.5 if len(ends) == 2 else 0.0}.get(near, 1.0)
                    height = heights[level] if near == 0 else (heights[level] + heights[level + 1]) / 2
                    shear = by_hand(top, bottom, len(ends), height, share, stress)
                    self.assertAlmostEqual(joint[axis]["shear_n"], shear, delta=1e-6 * shear, msg=(name, column, axis))
                    self.assertAlmostEqual(joint[axis]["utilization"], shear / (0.75 * sqrt(40) * 490000), places=9)
                    most = max(most, joint[axis]["utilization"])
            self.assertAlmostEqual(max(row["utilization"]["value"] for row in report[KEY]["stories"]) / most, 1.0, places=9)

    def test_recorded_columns_are_weakest_within_the_axial_forces_of_the_earthquake(self):
        import numpy as np

        section = Section(700.0, 700.0, 65.0, COLUMN_BARS, 40.0, 400.0)
        for name in ("response spectrum", "record suite"):
            report = RECORDS[name]
            columns, joints = members_of(report)["columns"], report[KEY]["joints"]
            shaken = {row["equation"] for row in report[SEISMIC_KEY][load_combinations.DESIGN_KEY]["combinations"]
                      if load_combinations.SEISMIC in row["factors"]}
            for index in (0, 13, 85):
                stack = [k for k, column in enumerate(columns) if (column["x_m"], column["y_m"]) == (columns[index]["x_m"], columns[index]["y_m"])
                         and k in (index, index + 9)]
                total = np.zeros(2)
                for k in stack:
                    pressed = [-(steady[0] + (sign or 0.0) * push[0]) for equation, steady, push, sign in loads_of(report, k)
                               if equation in shaken]
                    forces = np.linspace(min(pressed), max(pressed), 2001)
                    steel = np.full(2001, report[rc_columns.KEY]["columns"][k]["flexure"]["steel_mm2"])
                    total += [section.moment_strength(forces, np.full(2001, toward), steel)[0].min() / 1e3 for toward in (0.0, np.pi / 2)]
                for value, axis in zip(total, AXES, strict=True):
                    with self.subTest(record=name, column=index, axis=axis):
                        self.assertAlmostEqual(joints[index][axis]["columns_nm"] / float(value), 1.0, delta=1e-5)

    def test_table_lists_both_directions_of_every_joint(self):
        report = RECORDS["response spectrum"]
        rows = list(csv.DictReader(StringIO(seismic_design.joint_csv(report))))
        self.assertEqual(len(rows), 2 * len(report[KEY]["joints"]))
        part = report[KEY]["joints"][13]["y"]
        row = rows[27]
        self.assertEqual((row["story_id"], row["direction"], row["beams_meeting"], row["adequate"], row["not_checked"]),
                         ("L02", "y", "2", "yes", ""))
        for key, value in (("joint_shear_n", part["shear_n"]), ("design_strength_n", part["strength_n"]), ("top_steel_mm2", part["top_steel_mm2"]),
                           ("spare_steel_mm2", part["spare_steel_mm2"]), ("strength_ratio", part["strength_ratio"])):
            self.assertEqual(float(row[key]), value)
        wind = RECORDS["wind"]
        self.assertNotIn("strength_ratio", design_csv(wind["members"]["columns"], wind[KEY]).splitlines()[0])
        columns, beams = frame()
        block = beam_block(beams)
        block["beams"][0]["flexure"]["start"]["top"]["steel_mm2"] = None
        count = len(columns)
        open_joint = next(csv.DictReader(StringIO(design_csv(columns, design(
            columns, beams, MODEL, block, HEIGHTS, column_block(columns), ([1e6] * count, [2e6] * count))))))
        self.assertEqual((open_joint["top_steel_mm2"], open_joint["utilization"], open_joint["adequate"], open_joint["not_checked"],
                          open_joint["columns_stronger"]), ("", "", "no", NO_BEAM_STEEL, ""))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesJointTests(unittest.TestCase):
    def test_fresh_analyses_reproduce_the_recorded_joints(self):
        import openseespy.opensees as ops

        report = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                               combination=FRAME_COMBINATION, beam_materials=FRAME_BEAMS)
        self.assertTrue(report["verified"], report["checks"])
        assert_alike(self, json.loads(json.dumps(report[KEY])), RECORDS["wind"][KEY])
        for name in ("response spectrum", "record suite"):
            record = RECORDS[name]
            state = rc_columns.stability(ops, building_frame(record["model"])[0], 40.0)
            again = seismic_design.joint_design(record, record["model"], state)
            assert_alike(self, json.loads(json.dumps(again)), record[KEY])
            without = {key: value for key, value in record.items() if key != rc_columns.KEY}
            plain = seismic_design.joint_design(without, record["model"], state)
            self.assertNotIn("weaker_columns", plain["counts"])
            self.assertEqual([row["x"]["shear_n"] for row in plain["joints"]], [row["x"]["shear_n"] for row in again["joints"]])


    def test_unequal_stories_reach_the_joints_in_order(self):
        import openseespy.opensees as ops

        record = RECORDS["response spectrum"]
        model = {**record["model"], "story_heights_m": [5.0, *[4.0] * 8, 3.0]}
        state = rc_columns.stability(ops, building_frame(model)[0], 40.0)
        joints = seismic_design.joint_design(record, model, state)["joints"]
        self.assertEqual([joints[index]["height_m"] for index in (0, 9, 72, 81)], [4.5, 4.0, 3.5, 3.0])
        heights, original, stability = [], rc_joints.design, rc_columns.stability

        def seen(*values, **options):
            heights.append(list(values[4]))
            return original(*values, **options)

        def unequal(*values, **options):
            return {**stability(*values, **options), "heights_m": model["story_heights_m"]}

        with patch.object(rc_joints, "design", seen), patch.object(rc_columns, "stability", unequal):
            analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                          combination=FRAME_COMBINATION, beam_materials=FRAME_BEAMS)
        self.assertEqual(heights, [model["story_heights_m"]] * 2)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class JointCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(list(options))
        return code, output.getvalue(), messages.getvalue()

    def test_commands_write_the_joint_table(self):
        self.assertEqual(FILE, "joint-design.csv")
        wind = RECORDS["wind"]
        code, output, _ = self.run_command("analyze-frame", "--live-load", "2.5", "--roof-live-load", "1", "--wind-load-multiplier", "2",
                                           *OPTIONS, "--format", "joints-csv")
        self.assertEqual((code, output.splitlines()[0]), (0, design_csv(wind["members"]["columns"], wind[KEY]).splitlines()[0]))
        self.assertEqual(output.count("\n"), 1 + 2 * len(wind[KEY]["joints"]))
        code, output, _ = self.run_command("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class",
                                           "i", "--live-load", "2.5", "--roof-live-load", "1", *OPTIONS, "--column-bars", "4",
                                           "--format", "joints-csv")
        self.assertEqual((code, output.splitlines()[0]), (0, seismic_design.joint_csv(RECORDS["response spectrum"]).splitlines()[0]))

    def test_a_suite_writes_the_joint_table_of_its_summary(self):
        summary = json.dumps(RECORDS["record suite"])
        with patch("windforma.record_suite.analyze_suite", lambda *values, **options: json.loads(summary)):
            code, output, _ = self.run_command("analyze-ground-motion-suite", "--design-sds", "0.5", "--design-sd1", "0.3",
                                               "--design-long-period", "5", "--design-system", "rc-intermediate-moment-frame",
                                               "--seismic-class", "i", "--live-load", "2.5", "--roof-live-load", "1", *OPTIONS,
                                               "--column-bars", "4", "--format", "joints-csv")
        self.assertEqual((code, output), (0, seismic_design.joint_csv(RECORDS["record suite"])))

    def test_an_earthquake_along_one_direction_is_named(self):
        model = {**json.loads(SEISMIC_MODEL.read_bytes()), "record_scale": {"x": 1.0}}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "building.json"
            path.write_text(json.dumps(model))
            code, output, _ = self.run_command("analyze-response-spectrum", "--model", str(path), "--design-sds", "0.5", "--design-sd1", "0.3",
                                               "--design-long-period", "5", "--design-system", "rc-intermediate-moment-frame",
                                               "--seismic-class", "i", "--live-load", "2.5", "--roof-live-load", "1", *OPTIONS)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)[KEY]["directions_shaken"], ["x"])

    def test_commands_refuse_a_joint_table_without_a_beam_design(self):
        for options, message in ((("analyze-frame", "--live-load", "2.5", "--wind-load-multiplier", "2", "--format", "joints-csv"),
                                  "requires"),
                                 (("analyze-response-spectrum", "--format", "joints-csv"), "requires --design-system")):
            with self.subTest(options=options):
                code, output, errors = self.run_command(*options)
                self.assertEqual((code, output), (1, ""))
                self.assertIn(message, errors)


if __name__ == "__main__":
    unittest.main()
