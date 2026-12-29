from contextlib import redirect_stderr, redirect_stdout
import csv
from importlib.util import find_spec
from io import StringIO
import itertools
import json
from math import atan2, hypot, pi, sqrt
import unittest

from windforma import load_combinations, member_forces, rc_columns, seismic_design, wind_combinations
from windforma.cli import main
from windforma.column_sections import Section, polygon_strength, read_bars
from windforma.frame_analysis import Frame, analyze_frame
from windforma.load_combinations import DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, SEISMIC, WIND
from windforma.rc_columns import AXES, CHECK, ERROR, FILE, KEY, STRENGTH_LIMIT, design, design_csv, effective_depth, effective_length_factor
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import building_frame
from windforma.workspace_example import (
    COLUMN_BARS, FRAME_BEAMS, FRAME_COMBINATION, FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, SEISMIC_BEAMS, SEISMIC_MODEL,
    SPECTRUM, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN, SUITE_RECORD, TOWER,
)

from test_rc_beams import assert_alike


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORDS = {"wind": json.loads(FRAME_RECORD.read_bytes()), "response spectrum": json.loads(SPECTRUM_RECORD.read_bytes()),
           "record suite": json.loads(SUITE_RECORD.read_bytes())}
MATERIALS = {"concrete_strength_mpa": 40.0, "rebar_yield_mpa": 400.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 65.0}
MODEL = {"column_width_x_m": 0.7, "column_depth_y_m": 0.5, "beam_width_m": 0.4, "beam_depth_m": 0.7}
COLUMN = {"story": "L01", "x_m": 0.0, "y_m": 0.0}
OPTIONS = ("--concrete-strength", "40", "--rebar-yield", "400", "--bar-centre", "65")


def forces(axial, moment_x=(0.0, 0.0), moment_y=(0.0, 0.0), shear=(0.0, 0.0)):
    return [axial, *shear, 0.0, moment_x[0], moment_y[0], moment_x[1], moment_y[1]]


def one(dead, *, combos=(("G", {DEAD: 1.0}),), cases=None, lateral=(), flexibility=(0.0, 0.0), factors=(2.0, 2.0), height=4.0,
        model=MODEL, materials=MATERIALS, bars=4, rules=None):
    import numpy as np

    tables = {DEAD: np.array([dead], dtype=float), **{key: np.array([row], dtype=float) for key, row in (cases or {}).items()}}
    state = {"flexibility": [list(flexibility)], "length_factors": [list(factors)], "stories": [0], "heights_m": [height]}
    return design([COLUMN], model, materials, bars, tables, list(combos), state,
                  [(name, np.array([row], dtype=float)) for name, row in lateral], rules)


def layered_strength(depth, across, bars, steel, axis, concrete=40.0, rebar=400.0, centre=65.0):
    strain = 0.0033
    layers = [centre + (depth - 2 * centre) * k / (bars - 1) for k in range(bars)]
    counts = [bars if k in (0, bars - 1) else 2 for k in range(bars)]
    each = steel / (4 * (bars - 1))
    block = min(0.8 * axis, depth)
    force = 0.85 * concrete * block * across
    moment = force * (depth - block) / 2
    for place, count in zip(layers, counts, strict=True):
        stress = max(-rebar, min(rebar, 200000.0 * strain * (axis - place) / axis))
        if stress > 0:
            stress = max(stress - 0.85 * concrete, 0.0)
        force += count * each * stress
        moment += count * each * stress * (depth / 2 - place)
    net = strain * (layers[-1] - axis) / axis
    yielded, controlled = rebar / 200000.0, 0.005
    factor = 0.65 + 0.20 * min(max((net - yielded) / (controlled - yielded), 0.0), 1.0)
    return factor * force, factor * moment


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class SectionTests(unittest.TestCase):
    SECTIONS = ((700.0, 700.0, 65.0, 4, 40.0, 400.0), (900.0, 500.0, 60.0, 5, 27.0, 500.0), (600.0, 800.0, 70.0, 2, 90.0, 600.0))

    def test_bending_about_one_axis_agrees_with_a_sum_over_the_bar_layers(self):
        section = Section(700.0, 500.0, 65.0, 4, 40.0, 400.0)
        for steel in (3500.0, 14000.0):
            for axis in (90.0, 200.0, 330.0, 520.0):
                for angle, depth, across, pick in ((0.0, 700.0, 500.0, 1), (pi / 2, 500.0, 700.0, 2)):
                    with self.subTest(steel=steel, axis=axis, angle=angle):
                        found = [float(value) for value in section.forces(angle, axis, steel)]
                        force, moment = layered_strength(depth, across, 4, steel, axis)
                        self.assertAlmostEqual(found[0], force, delta=1e-9 * 14e6)
                        self.assertAlmostEqual(found[pick], moment, delta=1e-9 * 14e9)
                        self.assertAlmostEqual(found[3 - pick], 0.0, delta=1e-9 * 14e9)

    def test_a_tilted_neutral_axis_agrees_with_the_polygon_of_the_compressed_concrete(self):
        for values in self.SECTIONS:
            section = Section(*values)
            for tilt, axis, ratio in itertools.product((0.05, 0.5, 0.9, 1.4), (120.0, 420.0, 900.0), (0.01, 0.05)):
                with self.subTest(section=values, tilt=tilt, axis=axis, ratio=ratio):
                    steel = ratio * section.gross
                    for one_way, other in zip(section.forces(tilt, axis, steel), polygon_strength(section, tilt, axis, steel), strict=True):
                        self.assertAlmostEqual(float(one_way), float(other), delta=1e-10 * section.gross * section.concrete * 900)

    def test_axial_strength_is_the_equation_for_a_tied_column(self):
        section = Section(700.0, 700.0, 65.0, 4, 40.0, 400.0)
        self.assertAlmostEqual(float(section.axial_limit(4900.0)), 0.80 * 0.65 * (0.85 * 40 * (490000 - 4900) + 400 * 4900), delta=1e-6)

    def test_required_steel_just_carries_its_load_and_less_steel_does_not(self):
        import numpy as np

        for values in self.SECTIONS:
            section = Section(*values)
            stress = section.gross * section.concrete
            axial = np.array([-0.02, 0.05, 0.2, 0.4, 0.45]) * stress
            moment = np.array([0.08, 0.13, 0.15, 0.10, 0.09]) * stress * section.depth
            direction = np.array([0.1, 0.7, 1.5, 0.4, 1.0])
            found = section.required_steel(axial, moment, direction)
            for index in range(len(axial)):
                if not found["adequate"][index] or found["minimum"][index]:
                    continue
                with self.subTest(section=values, index=index):
                    steel = float(found["steel"][index])
                    strength = [float(section.moment_strength(axial[index:index + 1], direction[index:index + 1],
                                                              np.array([steel * share]))[0][0]) for share in (1.0, 0.98)]
                    if found["axial"][index]:
                        self.assertAlmostEqual(float(section.axial_limit(steel)), axial[index], delta=1e-9 * stress)
                    else:
                        self.assertAlmostEqual(strength[0] / moment[index], 1.0, delta=1e-8)
                    self.assertLess(strength[1], strength[0])
            self.assertTrue(any(found["adequate"] & ~found["minimum"]))

    def test_bars_along_a_face_are_a_whole_number_in_range(self):
        self.assertEqual((read_bars(2), read_bars(12)), (2, 12))
        for wrong in (1, 13, 4.0, "4", True, None):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                read_bars(wrong)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class SlendernessTests(unittest.TestCase):
    def test_effective_length_factors_match_the_values_of_the_alignment_chart(self):
        for bottom, top, expected in ((0.0, 0.0, 1.0), (1.0, 1.0, 1.32), (10.0, 10.0, 3.01), (1.0, 2.0, 1.46), (1.0, 0.0, 1.16)):
            with self.subTest(bottom=bottom, top=top):
                self.assertAlmostEqual(effective_length_factor(bottom, top), expected, delta=0.02)
                self.assertAlmostEqual(effective_length_factor(top, bottom), effective_length_factor(bottom, top), places=9)

    def test_a_story_that_does_not_sway_leaves_a_stocky_column_alone(self):
        block = one(forces(-2e6, (100e3, -80e3), (-60e3, 90e3)), flexibility=(2.4e-8, 2.4e-8))
        row, slender = block["columns"][0], block["columns"][0]["slenderness"]
        self.assertAlmostEqual(slender["x"]["ratio"], 3.3 / (0.3 * 0.7), places=9)
        self.assertAlmostEqual(slender["y"]["ratio"], 3.3 / (0.3 * 0.5), places=9)
        self.assertEqual((slender["x"]["slender"], slender["y"]["slender"], slender["y"]["length_factor"]), (False, False, 1.0))
        end = 0 if row["flexure"]["location"] == "bottom" else 1
        self.assertEqual(row["flexure"]["design_moment_along_x_nm"], (60e3, 90e3)[end])
        self.assertEqual(row["flexure"]["design_moment_along_y_nm"], (100e3, 80e3)[end])
        self.assertAlmostEqual(block["stories"][0]["stability_index"]["x"], 0.048, places=12)
        self.assertEqual(block["counts"]["slender"], 0)

    def test_moments_of_a_slender_column_in_a_story_that_sways_follow_the_code_by_hand(self):
        block = one(forces(-2e6, (30e3, 20e3), (10e3, 40e3)), combos=(("Q", {DEAD: 1.2, SEISMIC: 1.0}),),
                    lateral=[("x", forces(300e3, (0.0, 0.0), (200e3, 150e3)))], flexibility=(4e-8, 1e-8), factors=(1.8, 1.8))
        row = block["columns"][0]
        sustained = 2.4e6
        axial = row["flexure"]["axial_n"]
        self.assertIn(round(axial), (2700000, 2100000))
        index = sustained * 4e-8
        sway = 1 / (1 - index)
        inertia = 0.5 * 0.7**3 / 12
        modulus = 8500 * (40 + 4) ** (1 / 3) * 1e6
        lasting = min(sustained / axial, 1.0)
        buckling = pi**2 * 0.4 * modulus * inertia / (1 + lasting) / 3.3**2
        curved = max(1 / (1 - axial / (0.75 * buckling)), 1.0)
        self.assertAlmostEqual(block["stories"][0]["stability_index"]["x"], index, places=12)
        self.assertTrue(row["slenderness"]["x"]["slender"])
        self.assertAlmostEqual(row["slenderness"]["x"]["ratio"], 1.8 * 3.3 / 0.21, places=9)
        self.assertAlmostEqual(row["slenderness"]["x"]["sway_factor"], sway, places=12)
        self.assertAlmostEqual(row["slenderness"]["x"]["curvature_factor"], curved, delta=1e-6)
        self.assertEqual(row["slenderness"]["y"]["slender"], False)
        larger = max(1.2 * 10e3 + sway * 200e3, 1.2 * 40e3 + sway * 150e3)
        self.assertAlmostEqual(row["flexure"]["design_moment_along_x_nm"], curved * larger, delta=1e-3)
        self.assertAlmostEqual(row["flexure"]["design_moment_along_y_nm"], 1.2 * 30e3, delta=1e-6)

    def test_a_slender_column_without_moments_takes_the_least_eccentricity_about_one_axis_at_a_time(self):
        block = one(forces(-6.7e6), height=6.0)
        entry, slender = block["columns"][0]["flexure"], block["columns"][0]["slenderness"]
        self.assertTrue(slender["x"]["slender"] and slender["y"]["slender"])
        self.assertEqual((entry["governed_by"], entry["design_moment_along_x_nm"]), ("strength", 0.0))
        self.assertAlmostEqual(entry["design_moment_along_y_nm"], slender["y"]["curvature_factor"] * 6.7e6 * (0.015 + 0.03 * 0.5), delta=1e-3)

    def test_too_much_magnification_marks_the_column_unstable(self):
        for changes in ({"flexibility": (3.5e-7, 0.0)}, {"flexibility": (1e-6, 0.0)}, {"height": 14.0}):
            with self.subTest(changes=changes):
                block = one(forces(-3e6, (50e3, 50e3), (50e3, 50e3)), **changes)
                self.assertFalse(block["columns"][0]["stable"])
                self.assertFalse(block["adequate"])
                self.assertEqual(block["counts"]["unstable"], 1)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ColumnTests(unittest.TestCase):
    def test_effective_depth_reaches_the_centre_of_the_bars_in_the_far_half(self):
        self.assertAlmostEqual(effective_depth(700.0, 65.0, 4), (4 * 635 + 2 * 445) / 6, places=9)
        self.assertAlmostEqual(effective_depth(700.0, 65.0, 3), 635.0, places=9)
        self.assertAlmostEqual(effective_depth(700.0, 65.0, 2), 635.0, places=9)

    def test_ties_follow_the_axial_force_of_the_same_load_by_hand(self):
        depth, root = (4 * 635 + 2 * 445) / 6, sqrt(40.0)
        for axial, shear in ((-1.5e6, 700e3), (400e3, 350e3), (0.0, 120e3)):
            with self.subTest(axial=axial, shear=shear):
                entry = one(forces(axial, shear=(-shear, 0.0)))["columns"][0]["shear"]["x"]
                stress = -axial / (700 * 500)
                carried = (1 + stress / (14 if stress >= 0 else 3.5)) * root / 6 * 500 * depth
                needed = max(shear / 0.75 - carried, 0.0) / (400 * depth) * 1000
                least = max(0.0625 * root, 0.35) * 500 / 400 * 1000
                self.assertAlmostEqual(entry["concrete_n"], carried, delta=1e-6 * carried)
                self.assertEqual(entry["shear_n"], shear)
                if shear <= 0.375 * carried:
                    self.assertEqual((entry["ties_mm2_per_m"], entry["governed_by"]), (0.0, "none"))
                else:
                    self.assertAlmostEqual(entry["ties_mm2_per_m"], max(needed, least), delta=1e-6 * least)
                    self.assertEqual(entry["governed_by"], "strength" if needed > least else "minimum")
        pulled = one(forces(3e6, shear=(100e3, 0.0)))["columns"][0]["shear"]["x"]
        self.assertEqual(pulled["concrete_n"], 0.0)
        self.assertFalse(one(forces(-1e6, shear=(2.5e6, 0.0)))["columns"][0]["shear"]["x"]["adequate"])

    def test_the_intermediate_frame_doubles_the_earthquake_in_shear_and_adds_hoops(self):
        settings = {"combos": (("Q", {DEAD: 1.0, SEISMIC: 1.0}), ("G", {DEAD: 1.4})),
                    "lateral": [("x", forces(100e3, shear=(150e3, 0.0)))]}
        plain = one(forces(-1e6, shear=(40e3, 0.0)), **settings)
        strict = one(forces(-1e6, shear=(40e3, 0.0)), rules="intermediate_moment_frame", **settings)
        self.assertEqual(plain["columns"][0]["shear"]["x"]["shear_n"], 190e3)
        self.assertNotIn("frame_rules", plain["ties"])
        entry, rules = strict["columns"][0]["shear"]["x"], strict["ties"]["frame_rules"]
        self.assertEqual((entry["shear_n"], entry["seismic_multiple"], entry["axial_n"]), (340e3, 2.0, 800e3))
        self.assertEqual(strict["columns"][0]["flexure"], plain["columns"][0]["flexure"])
        self.assertEqual((rules["hoop_spacing_limit_mm"], rules["hoop_zone_length_mm"]), (250.0, 700.0))
        self.assertEqual(strict["ties"]["spacing_limit_mm"], 250.0)

    def test_an_overloaded_column_is_reported_without_a_steel_area(self):
        block = one(forces(-20e6))
        entry = block["columns"][0]["flexure"]
        self.assertEqual((entry["adequate"], entry["steel_mm2"], entry["governed_by"]), (False, None, None))
        self.assertEqual((block["counts"]["flexure_inadequate"], block["stories"][0]["steel_mm2"], block["stories"][0]["inadequate"]),
                         (1, None, 1))
        squeezed = one(forces(-9e6))["columns"][0]["flexure"]
        self.assertEqual(squeezed["governed_by"], "axial_limit")
        self.assertAlmostEqual(0.52 * (0.85 * 40 * (350000 - squeezed["steel_mm2"]) + 400 * squeezed["steel_mm2"]), 9e6, delta=1.0)

    def test_wind_keeps_its_sign_and_the_live_load_may_be_absent(self):
        block = one(forces(-1e6, (0.0, 0.0), (100e3, 0.0)), combos=(("W", {DEAD: 0.9, LIVE: 0.5, WIND: 1.0}),),
                    cases={LIVE: forces(-800e3, (0.0, 0.0), (40e3, 0.0)), WIND: forces(900e3, (0.0, 0.0), (700e3, 0.0))})
        entry = block["columns"][0]["flexure"]
        self.assertAlmostEqual(entry["axial_n"], 0.0, delta=1e-6)
        self.assertAlmostEqual(entry["moment_along_x_nm"], 790e3, delta=1e-6)
        against = one(forces(-1e6, (0.0, 0.0), (100e3, 0.0)), combos=(("W", {DEAD: 1.0, WIND: 1.0}),),
                      cases={WIND: forces(0.0, (0.0, 0.0), (-150e3, 0.0))})
        self.assertAlmostEqual(against["columns"][0]["flexure"]["moment_along_x_nm"], 100e3, delta=1e-6)

    def test_design_refuses_columns_without_room(self):
        with self.assertRaisesRegex(ValueError, "no clear length"):
            one(forces(-1e6), height=0.7)
        with self.assertRaisesRegex(ValueError, "uses the materials of the beam design"):
            rc_columns.read_inputs(MODEL, None, 4)
        with self.assertRaisesRegex(ValueError, "below half the smaller column width"):
            rc_columns.read_inputs({**MODEL, "column_width_x_m": 0.13}, MATERIALS, 4)


def seismic_sets(report):
    members = report[SEISMIC_KEY][member_forces.KEY]
    result = member_forces.design_forces(report[member_forces.KEY], members["force_factor"],
                                         members["torsion"] == member_forces.AMPLIFIED_PART, members[seismic_design.CATEGORY_KEY])
    if result["governing"] == member_forces.SIMULTANEOUS:
        return [result["rules"]["columns"][member_forces.SIMULTANEOUS][0]]
    x, y = (result["effects"][axis]["columns"] for axis in AXES)
    return [x + 0.3 * y, 0.3 * x + y] if result["governing"] == member_forces.HUNDRED_THIRTY else [x, y]


def loads_of(report, index):
    gravity = (report[load_combinations.KEY])["cases"]
    wind = load_combinations.DESIGN_KEY in report
    combos = (report if wind else report[SEISMIC_KEY])[load_combinations.DESIGN_KEY]["combinations"]
    lateral = [] if wind else [values[index] for values in seismic_sets(report)]
    blown = wind_combinations.wind_forces(report["members"])[0][index] * FRAME_COMBINATION["wind_load_multiplier"] if wind else None
    for row in combos:
        factors = row["factors"]
        places = ["", *(name.removeprefix(LIVE) for name in gravity if name.startswith(f"{LIVE}@") and "alternate" in name and "columns" in gravity[name])]
        for dead, live, roof, place, pressed in itertools.product((DEAD, DEAD_STAGED), (0, 1), (0, 1), places, (False, True)):
            crowd = [[gravity[f"{case}{'' if pressed and k == 0 else place}"]["columns"][index][k] for k in range(8)] for case in (LIVE, ROOF_LIVE)]
            steady = [factors[DEAD] * gravity[dead]["columns"][index][k] + live * factors.get(LIVE, 0.0) * crowd[0][k]
                      + roof * factors.get(ROOF_LIVE, 0.0) * crowd[1][k] for k in range(8)]
            if SEISMIC in factors:
                for push in lateral:
                    for sign in (1.0, -1.0):
                        yield row["equation"], steady, [abs(float(value)) for value in push], sign
            elif WIND in factors:
                yield row["equation"], steady, [factors[WIND] * float(value) for value in blown], None
                yield row["equation"], steady, [0.0] * 8, None
            else:
                yield row["equation"], steady, [0.0] * 8, None


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedColumnTests(unittest.TestCase):
    def test_bundled_records_hold_the_column_design_of_every_column(self):
        for name, report in RECORDS.items():
            block, rows = report[KEY], (report["members"] if "members" in report else report[member_forces.KEY])["columns"]
            with self.subTest(record=name):
                self.assertTrue(report["verified"] and report["checks"][CHECK] and block["adequate"])
                self.assertEqual(list(report["checks"])[-4:], [CHECK, "joint_design_strength", "bar_layout_strength", "bar_cutoff_moments"])
                self.assertEqual((report["errors"][ERROR], report["tolerances"][ERROR]), (block["strength_relative"], STRENGTH_LIMIT))
                self.assertLessEqual(block["strength_relative"], 1e-9)
                self.assertEqual(block["inputs"], {**FRAME_BEAMS, "bars_per_face": COLUMN_BARS})
                self.assertEqual((len(block["columns"]), block["counts"]["columns"]), (len(rows), len(rows)))
                self.assertEqual("frame_rules" in block["ties"], name != "wind")
                self.assertEqual([row["id"] for row in block["stories"]], [level["id"] for level in report["levels"]])

    def test_no_load_of_a_stocky_story_asks_more_of_a_column_than_its_record_says(self):
        import numpy as np

        section = Section(700.0, 700.0, 65.0, COLUMN_BARS, 40.0, 400.0)
        steel = section.gross * 0.01
        for name, report in RECORDS.items():
            for index in (0, 4, 7, 63, 85):
                row = report[KEY]["columns"][index]
                self.assertFalse(any(part["slender"] for part in row["slenderness"].values()))
                axial, moment, direction = [], [], []
                for _, steady, push, sign in loads_of(report, index):
                    for along_y, along_x in ((4, 5), (6, 7)):
                        if sign is None:
                            pressed = -(steady[0] + push[0])
                            pair = [abs(steady[k] + push[k]) for k in (along_x, along_y)]
                        else:
                            pressed = -(steady[0] + sign * push[0])
                            pair = [abs(steady[k]) + push[k] for k in (along_x, along_y)]
                        axial.append(pressed)
                        moment.append(1000 * hypot(*pair))
                        direction.append(atan2(pair[1], pair[0]))
                axial, moment = np.array(axial), np.array(moment)
                strength = section.moment_strength(axial, np.array(direction), np.full(len(axial), steel))[0]
                used = np.maximum(np.where(moment > 1.0, moment / strength, 0.0), axial / section.axial_limit(steel)).max()
                with self.subTest(record=name, column=index):
                    self.assertEqual((row["flexure"]["governed_by"], row["flexure"]["steel_mm2"]), ("minimum", steel))
                    self.assertAlmostEqual(row["flexure"]["utilization"], float(used), delta=1e-8)

    def test_ties_are_the_most_any_load_asks_for(self):
        depth = (4 * 635 + 2 * 445) / 6
        least = max(0.0625 * sqrt(40), 0.35) * 700 / 400 * 1000
        for name, report in RECORDS.items():
            for index, row in enumerate(report[KEY]["columns"][:12]):
                for force, axis in ((1, "x"), (2, "y")):
                    most = 0.0
                    for _, steady, push, sign in loads_of(report, index):
                        twice = 2.0 if sign is not None else 1.0
                        shear = abs(steady[force] + push[force]) if sign is None else abs(steady[force]) + twice * push[force]
                        pressed = -(steady[0] + push[0]) if sign is None else -(steady[0] + sign * twice * push[0])
                        carried = max(1 + pressed / 490000 / (14 if pressed >= 0 else 3.5), 0.0) * sqrt(40) / 6 * 700 * depth
                        if shear > 0.375 * carried:
                            most = max(most, least, (shear / 0.75 - carried) / (400 * depth) * 1000)
                    with self.subTest(record=name, column=index, axis=axis):
                        self.assertAlmostEqual(row["shear"][axis]["ties_mm2_per_m"], most, delta=1e-6 * least)

    def test_table_lists_every_check_of_every_column(self):
        report = RECORDS["response spectrum"]
        rows = list(csv.DictReader(StringIO(seismic_design.column_csv(report))))
        self.assertEqual(len(rows), 3 * len(report[KEY]["columns"]))
        self.assertEqual([row["check"] for row in rows[:3]], ["axial_and_bending", "shear", "shear"])
        first, block = rows[0], report[KEY]["columns"][0]
        self.assertEqual((float(first["required"]), first["required_unit"], first["governed_by"], first["adequate"], first["stable"]),
                         (block["flexure"]["steel_mm2"], "mm²", "minimum", "yes", "yes"))
        self.assertEqual([(row["direction"], float(row["shear_n"]), float(row["required"])) for row in rows[1:3]],
                         [(axis, block["shear"][axis]["shear_n"], block["shear"][axis]["ties_mm2_per_m"]) for axis in AXES])
        weak = list(csv.DictReader(StringIO(design_csv([COLUMN], one(forces(-20e6))))))
        self.assertEqual((weak[0]["required"], weak[0]["adequate"]), ("", "no"))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesColumnTests(unittest.TestCase):
    def test_sway_of_a_portal_agrees_with_the_closed_form_for_cracked_members(self):
        import openseespy.opensees as ops

        model = {"column_lines_x_m": [0.0, 8.0], "column_lines_y_m": [0.0, 6.0], "youngs_modulus_pa": 20e9, "poisson_ratio": 0.2,
                 "column_width_x_m": 0.4, "column_depth_y_m": 0.5, "beam_width_m": 0.3, "beam_depth_m": 0.6,
                 "mass_kg_by_story": {"L01": 50000.0}, "first_mode_damping_ratio": 0.02}
        frame = Frame(model, [{"id": "L01", "node_xyz_m": (0.0, 0.0, 5.0)}])
        flexibility = rc_columns.sway_flexibility(ops, frame, 30.0)[0]
        modulus = 8500 * (30 + 4) ** (1 / 3) * 1e6
        beam = 0.35 * 0.3 * 0.6**3 / 12
        for value, inertia, span in zip(flexibility, (0.5 * 0.4**3 / 12, 0.4 * 0.5**3 / 12), (8.0, 6.0), strict=True):
            column = 0.7 * inertia
            share = beam * 5.0 / (column * span)
            moved = 0.5 * 5.0**3 * (2 + 3 * share) / (12 * modulus * column * (1 + 6 * share))
            self.assertAlmostEqual(value * 5.0 / moved, 1.0, delta=0.01)
        factors = rc_columns.sway_factors(frame)
        top = 0.7 * 0.5 * 0.4**3 / 12 / 5.0 / (beam / 8.0)
        self.assertAlmostEqual(factors[0][0], effective_length_factor(1.0, top), places=9)

    def test_fresh_analyses_reproduce_the_recorded_columns_and_leave_the_rest_alone(self):
        report = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                               combination=FRAME_COMBINATION, beam_materials=FRAME_BEAMS, column_bars=COLUMN_BARS)
        self.assertTrue(report["verified"], report["checks"])
        assert_alike(self, json.loads(json.dumps(report[KEY])), RECORDS["wind"][KEY])
        spectrum = RECORDS["response spectrum"]
        state = rc_columns.stability(__import__("openseespy.opensees", fromlist=["opensees"]), building_frame(spectrum["model"])[0], 40.0)
        for name in ("response spectrum", "record suite"):
            again = seismic_design.column_design(RECORDS[name], RECORDS[name]["model"], SEISMIC_BEAMS, COLUMN_BARS, state)
            assert_alike(self, json.loads(json.dumps(again)), RECORDS[name][KEY])

    def test_a_smaller_column_needs_more_steel_for_its_worst_load(self):
        import numpy as np
        import openseespy.opensees as ops

        report = RECORDS["response spectrum"]
        model = {**report["model"], "column_width_x_m": 0.55, "column_depth_y_m": 0.6}
        materials = {**SEISMIC_BEAMS, "concrete_strength_mpa": 30.0}
        state = rc_columns.stability(ops, building_frame(model)[0], 30.0)
        block = seismic_design.column_design(report, model, materials, 4, state)
        self.assertGreater(block["counts"]["slender"], 0)
        self.assertLessEqual(block["strength_relative"], 1e-9)
        section = Section(550.0, 600.0, 65.0, 4, 30.0, 400.0)
        raised = 0
        for row in block["columns"]:
            entry = row["flexure"]
            if entry["governed_by"] != "strength":
                continue
            raised += 1
            moment = 1000 * hypot(entry["design_moment_along_x_nm"], entry["design_moment_along_y_nm"])
            toward = atan2(entry["design_moment_along_y_nm"], entry["design_moment_along_x_nm"])
            strength = section.moment_strength(np.array([entry["axial_n"]]), np.array([toward]), np.array([entry["steel_mm2"]]))[0][0]
            self.assertAlmostEqual(float(strength) / moment, 1.0, delta=1e-8)
        self.assertGreater(raised, 5)
        stocky = next(index for index, row in enumerate(block["columns"]) if row["flexure"]["governed_by"] == "strength"
                      and not any(part["slender"] for part in row["slenderness"].values()))
        needs = []
        for _, steady, push, sign in loads_of(report, stocky):
            for along_y, along_x in ((4, 5), (6, 7)):
                pair = [abs(steady[k]) + push[k] for k in (along_x, along_y)]
                needs.append((-(steady[0] + (sign or 0.0) * push[0]), 1000 * hypot(*pair), atan2(pair[1], pair[0])))
        found = section.required_steel(*(np.array(column) for column in zip(*needs, strict=True)))
        self.assertTrue(found["adequate"].all())
        self.assertAlmostEqual(block["columns"][stocky]["flexure"]["steel_mm2"], float(found["steel"].max()), delta=1e-3)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class ColumnCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(list(options))
        return code, output.getvalue(), messages.getvalue()

    def test_commands_write_the_column_table(self):
        frame = ("analyze-frame", "--live-load", "2.5", "--roof-live-load", "1", "--wind-load-multiplier", "2", *OPTIONS)
        code, output, _ = self.run_command(*frame, "--column-bars", "4", "--format", "columns-csv")
        self.assertEqual((code, output.count("\n")), (0, 1 + 3 * len(RECORDS["wind"][KEY]["columns"])))
        spectrum = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i",
                    "--live-load", "2.5", "--roof-live-load", "1", *OPTIONS)
        code, output, _ = self.run_command(*spectrum, "--column-bars", "4", "--format", "columns-csv")
        self.assertEqual((code, output.splitlines()[0]), (0, seismic_design.column_csv(RECORDS["response spectrum"]).splitlines()[0]))

    def test_commands_refuse_an_incomplete_column_design(self):
        frame = ("analyze-frame", "--live-load", "2.5", "--wind-load-multiplier", "2")
        for options, message in (((*frame, "--column-bars", "4"), "needs the options of the beam design"),
                                 ((*frame, *OPTIONS, "--format", "columns-csv"), "requires --column-bars"),
                                 ((*frame, *OPTIONS, "--column-bars", "1"), "2 to 12"),
                                 (("analyze-response-spectrum", "--format", "columns-csv"), "requires --design-system")):
            with self.subTest(options=options):
                code, output, errors = self.run_command(*options)
                self.assertEqual((code, output), (1, ""))
                self.assertIn(message, errors)


if __name__ == "__main__":
    unittest.main()
