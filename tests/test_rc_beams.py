from contextlib import redirect_stderr, redirect_stdout
import csv
from importlib.util import find_spec
from io import StringIO
import json
from math import sqrt
import unittest

from windforma import load_combinations, member_forces, rc_beams, rc_columns, rc_joints, wind_combinations
from windforma.cli import main
from windforma.frame_analysis import GRAVITY_LIMIT, LIMITS, Frame, analyze_frame
from windforma.load_combinations import DEAD, SEISMIC, WIND
from windforma.rc_beams import (
    CHECK, ERROR, FACES, FILE, INTERMEDIATE, JOINTS_KEY, KEY, LOCATIONS, ROUND_TRIP_LIMIT, RULES_KEY, design, design_csv,
)
from windforma.workspace_example import (
    COLUMN_BARS, FRAME_BEAMS, FRAME_COMBINATION, FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, TOWER,
)

from test_frame_analysis import SMALL, STORIES


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(FRAME_RECORD.read_bytes())
MODEL = {"beam_width_m": 0.4, "beam_depth_m": 0.7, "column_width_x_m": 0.6, "column_depth_y_m": 0.5}
MATERIALS = {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 400.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 65.0}
CRACKING_NM = 0.63 * sqrt(27.0) * 400.0 * 700.0**2 / 6.0 / 1000.0
GRAVITY = [("G", {DEAD: 1.4})]
WINDY = [("G", {DEAD: 1.4}), ("W", {DEAD: 1.2, WIND: 1.0}), ("U", {DEAD: 0.9, WIND: 1.0})]
OPTIONS = ["--live-load", "2.5", "--roof-live-load", "1", "--wind-load-multiplier", "2", "--concrete-strength", "40",
           "--rebar-yield", "400", "--bar-centre", "65"]


def member(direction="x", span=8.0, level="L01"):
    return {"level": level, "direction": direction, "start_xy_m": [0.0, 0.0],
            "end_xy_m": [span, 0.0] if direction == "x" else [0.0, span]}


def forces(direction, shear, start, end, middle):
    sign = 1.0 if direction == "x" else -1.0
    return [shear, sign * start, -sign * end, -sign * middle]


def one(direction, dead, total, combos=GRAVITY, wind=None, seismic=None, span=8.0, materials=MATERIALS, rules=None):
    import numpy as np

    cases = {DEAD: np.array([forces(direction, *dead)])}
    if wind is not None:
        cases[WIND] = np.array([forces(direction, *wind)])
    return design([member(direction, span)], MODEL, materials, cases, {DEAD: np.array([total])}, combos,
                  None if seismic is None else np.array([seismic]), rules)


def moments(row):
    return {(location, face): (row["flexure"][location][face]["moment_nm"], row["flexure"][location][face]["combination"])
            for location in LOCATIONS for face in FACES}


def shears(row):
    return {end: (row["shear"][end]["shear_n"], row["shear"][end]["combination"]) for end in ("start", "end")}


def assert_demands(case, found, expected):
    case.assertEqual({key: by for key, (_, by) in found.items()}, {key: by for key, (_, by) in expected.items()})
    for key, (value, _) in expected.items():
        case.assertAlmostEqual(found[key][0], value, delta=1e-9 * max(1.0, abs(value)), msg=key)


def closed_form_steel(moment_nm, width, effective, concrete, rebar):
    resistance = moment_nm * 1000.0 / (0.85 * width * effective**2)
    stress = 0.85 * concrete
    return stress / rebar * (1.0 - sqrt(1.0 - 2.0 * resistance / stress)) * width * effective


def record_frame():
    return Frame(RECORD["model"], [{"id": level["id"], "node_xyz_m": (0.0, 0.0, level["z_m"])} for level in RECORD["levels"]])


def assert_alike(case, fresh, kept, path=""):
    if isinstance(kept, dict):
        case.assertEqual(list(fresh), list(kept), path)
        for key in kept:
            assert_alike(case, fresh[key], kept[key], f"{path}/{key}")
    elif isinstance(kept, list):
        case.assertEqual(len(fresh), len(kept), path)
        for index, (first, second) in enumerate(zip(fresh, kept)):
            assert_alike(case, first, second, f"{path}/{index}")
    elif isinstance(kept, float) and not isinstance(kept, bool) and "strength_relative" not in path:
        case.assertAlmostEqual(fresh, kept, delta=1e-6 * max(1.0, abs(kept)), msg=path)
    elif "strength_relative" in path:
        case.assertLessEqual(fresh, ROUND_TRIP_LIMIT, path)
    else:
        case.assertEqual(fresh, kept, path)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DemandTests(unittest.TestCase):
    def test_gravity_hogs_at_the_columns_and_sags_at_midspan_in_both_directions(self):
        for direction in ("x", "y"):
            block = one(direction, (60e3, -150e3, -150e3, 90e3), 120e3)
            row = block["beams"][0]
            with self.subTest(direction=direction):
                assert_demands(self, moments(row), {
                    ("start", "bottom"): (0.0, None), ("start", "top"): (210e3, "G"), ("end", "bottom"): (0.0, None),
                    ("end", "top"): (210e3, "G"), ("midspan", "bottom"): (126e3, "G"), ("midspan", "top"): (0.0, None)})
                assert_demands(self, shears(row), {"start": (84e3, "G"), "end": (84e3, "G")})
                self.assertEqual(block["combinations"], ["G"])

    def test_wind_adds_where_it_is_worse_and_is_left_off_where_it_helps(self):
        for direction in ("x", "y"):
            for sense, start, end, first, last in ((1.0, (210e3, "G"), (260e3, "W"), (84e3, "G"), (92e3, "W")),
                                                   (-1.0, (260e3, "W"), (210e3, "G"), (92e3, "W"), (84e3, "G"))):
                wind = (sense * 20e3, sense * 80e3, -sense * 80e3, 0.0)
                row = one(direction, (60e3, -150e3, -150e3, 90e3), 120e3, WINDY, wind)["beams"][0]
                with self.subTest(direction=direction, sense=sense):
                    assert_demands(self, moments(row), {
                        ("start", "bottom"): (0.0, None), ("start", "top"): start, ("end", "bottom"): (0.0, None),
                        ("end", "top"): end, ("midspan", "bottom"): (126e3, "G"), ("midspan", "top"): (0.0, None)})
                    assert_demands(self, shears(row), {"start": first, "end": last})

    def test_strong_wind_reverses_the_moment_at_a_column_and_both_faces_get_steel(self):
        row = one("x", (60e3, -150e3, -150e3, 90e3), 120e3, WINDY, (60e3, 240e3, -240e3, 0.0))["beams"][0]
        assert_demands(self, moments(row), {
            ("start", "bottom"): (105e3, "U"), ("start", "top"): (210e3, "G"), ("end", "bottom"): (0.0, None),
            ("end", "top"): (420e3, "W"), ("midspan", "bottom"): (126e3, "G"), ("midspan", "top"): (0.0, None)})
        self.assertGreater(row["flexure"]["start"]["bottom"]["steel_mm2"], 0.0)
        assert_demands(self, shears(row), {"start": (84e3, "G"), "end": (132e3, "W")})

    def test_an_earthquake_acts_with_both_signs_at_every_section(self):
        combos = [("E", {DEAD: 1.2, SEISMIC: 1.0}), ("U", {DEAD: 0.9, SEISMIC: 1.0})]
        for seismic in ([20e3, 200e3, 200e3, 30e3], [-20e3, -200e3, 200e3, -30e3]):
            row = one("y", (60e3, -150e3, -150e3, 90e3), 120e3, combos, seismic=seismic)["beams"][0]
            with self.subTest(seismic=seismic):
                assert_demands(self, moments(row), {
                    ("start", "bottom"): (65e3, "U"), ("start", "top"): (380e3, "E"), ("end", "bottom"): (65e3, "U"),
                    ("end", "top"): (380e3, "E"), ("midspan", "bottom"): (138e3, "E"), ("midspan", "top"): (0.0, None)})
                assert_demands(self, shears(row), {"start": (92e3, "E"), "end": (92e3, "E")})


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DesignTests(unittest.TestCase):
    def test_section_and_material_values_come_from_the_formulas_of_the_code(self):
        block = one("x", (60e3, -150e3, -150e3, 90e3), 120e3)
        self.assertEqual((block["code"], block["flexure"], block["shear"]), ("KDS 14 20", "KDS 14 20 20", "KDS 14 20 22"))
        self.assertEqual((block["sections_checked"], block["shape"]),
                         ("column_centre_lines_and_midspan", "rectangular_singly_reinforced_without_the_slab"))
        self.assertEqual(block["inputs"], MATERIALS)
        self.assertEqual(block["section"], {"width_mm": 400.0, "depth_mm": 700.0, "effective_depth_mm": 635.0})
        values = block["values"]
        self.assertEqual((values["ultimate_strain"], values["eta"], values["beta_1"]), (0.0033, 1.0, 0.8))
        self.assertEqual((values["yield_strain"], values["tension_controlled_strain"], values["flexural_minimum_strain"]),
                         (0.002, 0.005, 0.004))
        self.assertAlmostEqual(values["cracking_moment_nm"], CRACKING_NM, places=6)
        self.assertAlmostEqual(values["rupture_modulus_mpa"], 0.63 * sqrt(27.0), places=12)
        self.assertAlmostEqual(values["elastic_modulus_mpa"], 8500.0 * 31.0 ** (1.0 / 3.0), places=6)
        self.assertAlmostEqual(values["concrete_shear_n"], sqrt(27.0) / 6.0 * 400.0 * 635.0, places=6)
        self.assertAlmostEqual(values["shear_steel_limit_n"], 0.2 * (1.0 - 27.0 / 250.0) * 27.0 * 400.0 * 635.0, places=6)
        self.assertAlmostEqual(values["minimum_stirrups_mm2_per_m"], 350.0, places=9)
        self.assertEqual(values["stirrup_spacing_limit_mm"], 317.5)
        deepest = 635.0 * 0.0033 / 0.0073
        self.assertAlmostEqual(values["largest_steel_mm2"], 0.85 * 27.0 * 400.0 * 0.8 * deepest / 400.0, places=6)
        factor = 0.65 + 0.2 * (0.004 - 0.002) / 0.003
        self.assertAlmostEqual(values["flexural_capacity_nm"],
                               factor * 0.85 * 27.0 * 400.0 * 0.8 * deepest * (635.0 - 0.4 * deepest) / 1000.0, places=3)

    def test_steel_is_at_least_what_the_cracking_moment_needs(self):
        block = one("x", (60e3, -150e3, -150e3, 90e3), 120e3)
        row = block["beams"][0]
        self.assertEqual(row["minimum_rule"], "cracking_moment")
        top, low = row["flexure"]["start"]["top"], row["flexure"]["midspan"]["bottom"]
        self.assertEqual((top["design_moment_nm"], top["governed_by"]), (210e3, "strength"))
        self.assertEqual(low["governed_by"], "cracking_moment")
        self.assertAlmostEqual(low["design_moment_nm"], 1.2 * CRACKING_NM, places=6)
        self.assertGreater(1.2 * CRACKING_NM, 126e3)
        for entry in (top, low):
            steel = closed_form_steel(entry["design_moment_nm"], 400.0, 635.0, 27.0, 400.0)
            self.assertAlmostEqual(entry["steel_mm2"], steel, delta=1e-9 * steel)
            self.assertAlmostEqual(entry["steel_ratio"], steel / (400.0 * 635.0), delta=1e-12)
            self.assertEqual(entry["reduction_factor"], 0.85)
            self.assertGreater(entry["net_tensile_strain"], 0.005)
        idle = row["flexure"]["start"]["bottom"]
        self.assertEqual((idle["design_moment_nm"], idle["governed_by"], idle["steel_mm2"], idle["steel_ratio"],
                          idle["net_tensile_strain"], idle["reduction_factor"], idle["adequate"]),
                         (0.0, "none", 0.0, 0.0, None, None, True))
        self.assertLessEqual(block["strength_relative"], ROUND_TRIP_LIMIT)
        self.assertTrue(block["adequate"])

    def test_one_third_more_steel_replaces_the_cracking_moment_only_where_it_is_lighter_at_every_section(self):
        light = one("x", (30e3, -60e3, -60e3, 30e3), 60e3)["beams"][0]
        self.assertEqual(light["minimum_rule"], "one_third_more")
        self.assertLess(4.0 / 3.0 * 84e3, 1.2 * CRACKING_NM)
        for location, face, moment in (("start", "top", 84e3), ("end", "top", 84e3), ("midspan", "bottom", 42e3)):
            entry = light["flexure"][location][face]
            self.assertEqual((entry["moment_nm"], entry["governed_by"]), (moment, "one_third_more"))
            self.assertAlmostEqual(entry["design_moment_nm"], 4.0 / 3.0 * moment, places=6)
        self.assertEqual(light["flexure"]["start"]["bottom"]["governed_by"], "none")
        mixed = one("x", (30e3, -70e3, -60e3, 30e3), 60e3)["beams"][0]
        self.assertGreater(4.0 / 3.0 * 98e3, 1.2 * CRACKING_NM)
        self.assertEqual(mixed["minimum_rule"], "cracking_moment")
        for location, face in (("start", "top"), ("end", "top"), ("midspan", "bottom")):
            entry = mixed["flexure"][location][face]
            self.assertEqual(entry["governed_by"], "cracking_moment")
            self.assertAlmostEqual(entry["design_moment_nm"], 1.2 * CRACKING_NM, places=6)
        idle = one("x", (0.0, 0.0, 0.0, 0.0), 0.0)["beams"][0]
        self.assertEqual({entry["governed_by"] for faces in idle["flexure"].values() for entry in faces.values()}, {"none"})
        self.assertEqual({entry["steel_mm2"] for faces in idle["flexure"].values() for entry in faces.values()}, {0.0})
        self.assertEqual([idle["shear"][end]["governed_by"] for end in ("start", "end")], ["none", "none"])

    def test_stirrups_follow_the_shear_at_each_end(self):
        concrete = sqrt(27.0) / 6.0 * 400.0 * 635.0
        row = one("x", (300e3, -150e3, -150e3, 90e3), 325e3)["beams"][0]
        start, end = row["shear"]["start"], row["shear"]["end"]
        self.assertEqual((start["shear_n"], end["shear_n"]), (1.4 * 25e3, 1.4 * 300e3))
        self.assertLess(start["shear_n"], 0.5 * 0.75 * concrete)
        self.assertEqual((start["governed_by"], start["stirrups_mm2_per_m"], start["spacing_limit_mm"]), ("none", 0.0, None))
        steel = 420e3 / 0.75 - concrete
        self.assertEqual((end["governed_by"], end["adequate"], end["spacing_limit_mm"]), ("strength", True, 317.5))
        self.assertAlmostEqual(end["steel_n"], steel, places=6)
        self.assertAlmostEqual(end["stirrups_mm2_per_m"], steel / (400.0 * 635.0) * 1000.0, places=9)
        least = one("x", (100e3, -150e3, -150e3, 90e3), 200e3)["beams"][0]["shear"]["end"]
        self.assertEqual((least["governed_by"], least["stirrups_mm2_per_m"]), ("minimum", 350.0))

    def test_a_section_too_small_is_reported_and_not_sized(self):
        bent = one("x", (60e3, -900e3, -150e3, 90e3), 120e3)
        row = bent["beams"][0]
        failed = row["flexure"]["start"]["top"]
        self.assertGreater(failed["moment_nm"], bent["values"]["flexural_capacity_nm"])
        self.assertEqual((failed["adequate"], failed["steel_mm2"], failed["steel_ratio"], failed["net_tensile_strain"],
                          failed["reduction_factor"]), (False, None, None, None, None))
        self.assertTrue(row["flexure"]["end"]["top"]["adequate"])
        self.assertEqual((row["adequate"], bent["adequate"]), (False, False))
        self.assertEqual(bent["counts"], {"beams": 1, "flexure_inadequate": 1, "shear_inadequate": 0, "deep": 0})
        story = bent["stories"][0]
        self.assertEqual((story["inadequate"], story["top_steel_mm2"]["location"]), (1, "end"))
        self.assertLessEqual(bent["strength_relative"], ROUND_TRIP_LIMIT)
        sheared = one("x", (1400e3, -150e3, -150e3, 90e3), 1500e3)
        end = sheared["beams"][0]["shear"]["end"]
        self.assertGreater(end["steel_n"], sheared["values"]["shear_steel_limit_n"])
        self.assertEqual((end["adequate"], sheared["beams"][0]["shear"]["start"]["adequate"]), (False, True))
        self.assertEqual(sheared["counts"], {"beams": 1, "flexure_inadequate": 0, "shear_inadequate": 1, "deep": 0})
        self.assertEqual((sheared["adequate"], sheared["stories"][0]["inadequate"]), (False, 1))
        text = design_csv([member()], bent)
        self.assertEqual([row["adequate"] for row in csv.DictReader(StringIO(text))].count("no"), 1)

    def test_steel_between_the_strain_limits_keeps_the_strength_with_a_smaller_reduction_factor(self):
        values = one("x", (60e3, -150e3, -150e3, 90e3), 120e3)["values"]
        controlled = 635.0 * 0.0033 / 0.0083
        edge = 0.85 * 0.85 * 27.0 * 400.0 * 0.8 * controlled * (635.0 - 0.4 * controlled) / 1000.0
        moment = (edge + values["flexural_capacity_nm"]) / 2.0
        block = one("x", (60e3, -moment / 1.4, -150e3, 90e3), 120e3)
        entry = block["beams"][0]["flexure"]["start"]["top"]
        self.assertTrue(entry["adequate"])
        self.assertTrue(0.004 <= entry["net_tensile_strain"] < 0.005)
        self.assertTrue(0.65 < entry["reduction_factor"] < 0.85)
        self.assertLess(entry["steel_mm2"], values["largest_steel_mm2"])
        self.assertLessEqual(block["strength_relative"], ROUND_TRIP_LIMIT)
        self.assertGreater(block["strength_relative"], 0.0)

    def test_short_beams_are_marked_as_deep(self):
        for direction, span, deep in (("x", 3.3, True), ("x", 3.5, False), ("y", 3.2, True), ("y", 3.4, False)):
            block = one(direction, (60e3, -150e3, -150e3, 90e3), 120e3, span=span)
            row = block["beams"][0]
            with self.subTest(direction=direction, span=span):
                self.assertAlmostEqual(row["clear_span_m"], span - (0.6 if direction == "x" else 0.5), places=12)
                self.assertEqual((row["deep"], block["counts"]["deep"], block["stories"][0]["deep"]), (deep, int(deep), int(deep)))
                self.assertTrue(row["adequate"])
        text = design_csv([member("y", 3.2)], one("y", (60e3, -150e3, -150e3, 90e3), 120e3, span=3.2))
        self.assertEqual({row["deep_beam"] for row in csv.DictReader(StringIO(text))}, {"yes"})

    def test_materials_are_checked_before_any_design(self):
        for wrong, message in (({**MATERIALS, "concrete_strength_mpa": 95.0}, "between 18 and 90 MPa"),
                               ({**MATERIALS, "bar_centre_mm": 350.0}, "below half the beam depth, 350 mm"),
                               ({**MATERIALS, "stirrup_yield_mpa": 600.0}, "at most 500 MPa")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, message):
                one("x", (60e3, -150e3, -150e3, 90e3), 120e3, materials=wrong)

    def test_each_story_lists_its_largest_steel_and_where_it_is(self):
        import numpy as np

        beams = [member("x", level="L01"), member("y", level="L01"), member("x", level="L02")]
        cases = {DEAD: np.array([forces("x", 60e3, -150e3, -200e3, 90e3), forces("y", 300e3, -260e3, -150e3, 160e3),
                                 forces("x", 60e3, -150e3, -150e3, 90e3)])}
        block = design(beams, MODEL, MATERIALS, cases, {DEAD: np.array([120e3, 325e3, 120e3])}, GRAVITY)
        first, second = block["stories"]
        self.assertEqual((first["id"], second["id"]), ("L01", "L02"))
        self.assertEqual({key: (entry["member"], entry["location"], entry["combination"]) for key, entry in first.items()
                          if isinstance(entry, dict)},
                         {"top_steel_mm2": (1, "start", "G"), "bottom_steel_mm2": (1, "midspan", "G"),
                          "stirrups_mm2_per_m": (1, "end", "G")})
        self.assertEqual(first["top_steel_mm2"]["value"], block["beams"][1]["flexure"]["start"]["top"]["steel_mm2"])
        self.assertEqual(first["bottom_steel_mm2"]["value"], block["beams"][1]["flexure"]["midspan"]["bottom"]["steel_mm2"])
        self.assertEqual(first["stirrups_mm2_per_m"]["value"], block["beams"][1]["shear"]["end"]["stirrups_mm2_per_m"])
        self.assertEqual({key: (entry["member"], entry["location"]) for key, entry in second.items() if isinstance(entry, dict)},
                         {"top_steel_mm2": (2, "start"), "bottom_steel_mm2": (2, "midspan"), "stirrups_mm2_per_m": (2, "start")})
        self.assertEqual((first["inadequate"], first["deep"], second["inadequate"], second["deep"]), (0, 0, 0, 0))
        self.assertEqual(block["counts"], {"beams": 3, "flexure_inadequate": 0, "shear_inadequate": 0, "deep": 0})

    def test_table_lists_six_faces_and_two_ends_of_every_beam(self):
        beams = [member("y", 6.5)]
        block = one("y", (300e3, -150e3, -150e3, 90e3), 325e3, span=6.5)
        rows = list(csv.reader(StringIO(design_csv(beams, block))))
        self.assertEqual(rows[0], ["member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "check", "location", "face", "demand",
                                   "sway_raise", "demand_unit", "combination", "design_demand", "governed_by", "required",
                                   "required_unit", "steel_ratio", "net_tensile_strain", "reduction_factor", "stirrup_spacing_limit_mm", "adequate",
                                   "deep_beam"])
        table = [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]
        self.assertEqual([(row["check"], row["location"], row["face"]) for row in table],
                         [("flexure", location, face) for location in LOCATIONS for face in FACES]
                         + [("shear", "start", ""), ("shear", "end", "")])
        self.assertEqual({(row["member"], row["story_id"], row["x_m"], row["y_m"], row["end_x_m"], row["end_y_m"]) for row in table},
                         {tuple(str(value) for value in member_forces.member_place("beams", beams[0]))})
        top = block["beams"][0]["flexure"]["start"]["top"]
        self.assertEqual((float(table[1]["demand"]), table[1]["demand_unit"], table[1]["combination"], float(table[1]["design_demand"]),
                          table[1]["governed_by"], float(table[1]["required"]), table[1]["required_unit"],
                          float(table[1]["steel_ratio"]), float(table[1]["net_tensile_strain"]), float(table[1]["reduction_factor"]),
                          table[1]["stirrup_spacing_limit_mm"], table[1]["adequate"], table[1]["deep_beam"]),
                         (top["moment_nm"], "N·m", "G", top["design_moment_nm"], "strength", top["steel_mm2"], "mm²",
                          top["steel_ratio"], top["net_tensile_strain"], 0.85, "", "yes", "no"))
        self.assertEqual((table[0]["combination"], table[0]["required"], table[0]["net_tensile_strain"], table[0]["governed_by"]),
                         ("", "0.0", "", "none"))
        end = block["beams"][0]["shear"]["end"]
        self.assertEqual((float(table[7]["demand"]), table[7]["demand_unit"], float(table[7]["required"]), table[7]["required_unit"],
                          table[7]["governed_by"], float(table[7]["reduction_factor"]), float(table[7]["stirrup_spacing_limit_mm"])),
                         (end["shear_n"], "N", end["stirrups_mm2_per_m"], "mm²/m", "strength", 0.75, 317.5))
        self.assertEqual((table[6]["governed_by"], table[6]["required"], table[6]["stirrup_spacing_limit_mm"]), ("none", "0.0", ""))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class FrameRuleTests(unittest.TestCase):
    QUAKE = [("G", {DEAD: 1.4}), ("E", {DEAD: 1.2, SEISMIC: 1.0}), ("U", {DEAD: 0.9, SEISMIC: 1.0})]
    DEAD_FORCES = (60e3, -150e3, -150e3, 90e3)

    def test_intermediate_frame_takes_the_shear_with_the_earthquake_doubled(self):
        seismic = [20e3, 260e3, 200e3, 30e3]
        plain = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=seismic)
        ruled = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=seismic, rules=INTERMEDIATE)
        assert_demands(self, shears(plain["beams"][0]), {"start": (1.2 * 60e3 + 20e3, "E"), "end": (1.2 * 60e3 + 20e3, "E")})
        assert_demands(self, shears(ruled["beams"][0]), {"start": (1.2 * 60e3 + 40e3, "E"), "end": (1.2 * 60e3 + 40e3, "E")})
        assert_demands(self, moments(ruled["beams"][0]), moments(plain["beams"][0]))
        self.assertEqual([ruled["beams"][0]["shear"][end]["seismic_multiple"] for end in ("start", "end")], [2.0, 2.0])
        self.assertNotIn("seismic_multiple", plain["beams"][0]["shear"]["start"])
        self.assertNotIn(RULES_KEY, plain)
        calm = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=[2e3, 260e3, 200e3, 30e3], rules=INTERMEDIATE)["beams"][0]
        assert_demands(self, shears(calm), {"start": (1.4 * 60e3, "G"), "end": (1.4 * 60e3, "G")})
        self.assertEqual(calm["shear"]["start"]["seismic_multiple"], 1.0)

    def test_intermediate_frame_keeps_a_third_of_the_top_strength_below_and_a_fifth_of_the_largest_everywhere(self):
        row = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=[20e3, 260e3, 200e3, 30e3], rules=INTERMEDIATE)["beams"][0]
        faces = row["flexure"]
        assert_demands(self, moments(row), {
            ("start", "top"): (440e3, "E"), ("start", "bottom"): (125e3, "U"), ("end", "top"): (380e3, "E"),
            ("end", "bottom"): (65e3, "U"), ("midspan", "bottom"): (138e3, "E"), ("midspan", "top"): (0.0, None)})
        self.assertEqual({(location, face): faces[location][face]["governed_by"] for location in LOCATIONS for face in FACES}, {
            ("start", "top"): "strength", ("start", "bottom"): "one_third_of_top_strength", ("end", "top"): "strength",
            ("end", "bottom"): "cracking_moment", ("midspan", "bottom"): "strength",
            ("midspan", "top"): "one_fifth_of_largest_end_strength"})
        self.assertGreater(440e3 / 3.0, 1.2 * CRACKING_NM)
        self.assertLess(380e3 / 3.0, 1.2 * CRACKING_NM)
        self.assertEqual({faces[end]["top"]["reduction_factor"] for end in ("start", "end")}, {0.85})
        for location, face, target in (("start", "bottom", 440e3 / 3.0), ("midspan", "top", 440e3 / 5.0),
                                       ("end", "bottom", 1.2 * CRACKING_NM)):
            entry = faces[location][face]
            self.assertAlmostEqual(entry["design_moment_nm"], target, delta=1e-9 * target)
            self.assertAlmostEqual(entry["steel_mm2"], closed_form_steel(target, 400.0, 635.0, 27.0, 400.0), delta=1e-6)
        self.assertEqual(row["minimum_rule"], "cracking_moment")
        plain = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=[20e3, 260e3, 200e3, 30e3])["beams"][0]["flexure"]
        self.assertEqual((plain["start"]["bottom"]["governed_by"], plain["midspan"]["top"]["steel_mm2"]), ("cracking_moment", 0.0))

    def test_strength_floors_compare_nominal_strengths_where_the_top_steel_is_past_the_tension_limit(self):
        heavy = [0.0, 850e3, 850e3, 0.0]
        row = one("x", (0.0, 0.0, 0.0, 0.0), 0.0, self.QUAKE, seismic=heavy, rules=INTERMEDIATE)["beams"][0]["flexure"]
        top = row["start"]["top"]
        self.assertTrue(0.65 < top["reduction_factor"] < 0.85, top)
        self.assertEqual(row["start"]["bottom"]["governed_by"], "strength")
        middle = row["midspan"]["top"]
        self.assertEqual(middle["governed_by"], "one_fifth_of_largest_end_strength")
        self.assertAlmostEqual(middle["design_moment_nm"], 0.85 * top["design_moment_nm"] / top["reduction_factor"] / 5.0,
                               delta=1e-6)
        self.assertGreater(middle["design_moment_nm"], top["design_moment_nm"] / 5.0)
        lone = one("x", (0.0, -606e3, -606e3, 0.0), 0.0, self.QUAKE, seismic=[0.0, 1e3, 1e3, 0.0],
                   rules=INTERMEDIATE)["beams"][0]["flexure"]
        top = lone["end"]["top"]
        self.assertEqual((top["moment_nm"], top["combination"]), (1.4 * 606e3, "G"))
        self.assertTrue(0.65 < top["reduction_factor"] < 0.85, top)
        bottom = lone["end"]["bottom"]
        self.assertEqual(bottom["governed_by"], "one_third_of_top_strength")
        self.assertAlmostEqual(bottom["design_moment_nm"], 0.85 * top["design_moment_nm"] / top["reduction_factor"] / 3.0,
                               delta=1e-6)

    def test_intermediate_frame_states_its_hoops_and_closes_the_spacing_at_both_ends(self):
        block = one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=[20e3, 260e3, 200e3, 30e3], rules=INTERMEDIATE)
        self.assertEqual(block[RULES_KEY], {
            "code": "KDS 14 20 80", "system": "intermediate_moment_frame", "shear_clause": "4.3.3 (3)",
            "seismic_shear_multiple": 2.0, "strength_clause": "4.3.4 (1)", "bottom_share_at_joint": 1.0 / 3.0,
            "share_anywhere": 1.0 / 5.0, "hoop_clause": "4.3.4 (2)", "hoop_zone_length_mm": 1400.0,
            "first_hoop_within_mm": 50.0, "hoop_spacing_limit_mm": 635.0 / 4.0, "hoop_spacing_bar_diameters": 8.0,
            "hoop_spacing_hoop_diameters": 24.0, "stirrup_clause": "4.3.4 (3)", "stirrup_spacing_limit_mm": 317.5})
        self.assertEqual(list(block)[-1], RULES_KEY)
        ends = block["beams"][0]["shear"]
        self.assertEqual({ends[end]["governed_by"] for end in ("start", "end")}, {"minimum"})
        self.assertEqual({ends[end]["spacing_limit_mm"] for end in ("start", "end")}, {158.75})
        light = one("y", (30e3, -150e3, -150e3, 90e3), 60e3, self.QUAKE, seismic=[5e3, 260e3, 200e3, 30e3], rules=INTERMEDIATE)
        ends = light["beams"][0]["shear"]
        self.assertLess(1.2 * 30e3 + 2.0 * 5e3, 0.5 * 0.75 * sqrt(27.0) / 6.0 * 400.0 * 635.0)
        self.assertEqual({(ends[end]["governed_by"], ends[end]["stirrups_mm2_per_m"], ends[end]["spacing_limit_mm"])
                          for end in ("start", "end")}, {("none", 0.0, 158.75)})
        deep = {**MODEL, "beam_depth_m": 1.4}
        import numpy as np

        tall = design([member("x", 12.0)], deep, MATERIALS, {DEAD: np.array([forces("x", 600e3, -900e3, -900e3, 500e3)])},
                      {DEAD: np.array([1200e3])}, self.QUAKE, np.array([[10e3, 100e3, 100e3, 0.0]]), INTERMEDIATE)
        self.assertEqual((tall[RULES_KEY]["hoop_spacing_limit_mm"], tall[RULES_KEY]["hoop_zone_length_mm"],
                          tall[RULES_KEY]["stirrup_spacing_limit_mm"]), (300.0, 2800.0, 600.0))
        self.assertEqual(tall["beams"][0]["shear"]["end"]["spacing_limit_mm"], 300.0)
        rows = list(csv.reader(StringIO(design_csv([member("y")], block))))
        self.assertEqual(rows[0][-2:], ["deep_beam", "earthquake_multiple"])
        self.assertEqual([row[-1] for row in rows[1:]], [""] * 6 + ["2.0", "2.0"])
        self.assertEqual([float(row[rows[0].index("stirrup_spacing_limit_mm")]) for row in rows[7:]], [158.75, 158.75])

    def test_frame_rules_need_the_earthquake_and_a_known_name(self):
        with self.assertRaisesRegex(ValueError, "need the earthquake forces"):
            one("y", self.DEAD_FORCES, 120e3, rules=INTERMEDIATE)
        with self.assertRaisesRegex(ValueError, "special moment frame, or none"):
            one("y", self.DEAD_FORCES, 120e3, self.QUAKE, seismic=[20e3, 260e3, 200e3, 30e3], rules="braced_frame")


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedDesignTests(unittest.TestCase):
    def test_bundled_record_holds_the_design_of_its_own_forces(self):
        block = RECORD[KEY]
        self.assertTrue(RECORD["verified"])
        self.assertTrue(RECORD["checks"][CHECK])
        self.assertEqual(list(RECORD["checks"])[-6:], ["gravity_equilibrium", CHECK, rc_columns.CHECK, rc_joints.CHECK,
                                                         "bar_layout_strength", "bar_cutoff_moments"])
        self.assertEqual(RECORD["errors"][ERROR], block["strength_relative"])
        self.assertLessEqual(block["strength_relative"], ROUND_TRIP_LIMIT)
        self.assertEqual(RECORD["tolerances"], {**LIMITS, "gravity_equilibrium_relative": GRAVITY_LIMIT, ERROR: ROUND_TRIP_LIMIT,
                                                rc_columns.ERROR: rc_columns.STRENGTH_LIMIT,
                                                rc_joints.ERROR: rc_joints.STRENGTH_LIMIT, "bar_layout_strength_relative": 1e-6,
                                                "bar_cutoff_moments_relative": 1e-8})
        self.assertEqual(block["inputs"], FRAME_BEAMS)
        self.assertEqual(block["combinations"], [row["equation"] for row in RECORD[load_combinations.DESIGN_KEY]["combinations"]])
        self.assertAlmostEqual(block["values"]["elastic_modulus_mpa"] * 1e6, RECORD["model"]["youngs_modulus_pa"],
                               delta=1e-3 * RECORD["model"]["youngs_modulus_pa"])
        gravity = RECORD[load_combinations.KEY]
        totals = load_combinations.beam_totals(record_frame(), gravity["floor_load_n_m2"])
        again = wind_combinations.beam_design(RECORD["members"], gravity, FRAME_COMBINATION[wind_combinations.MULTIPLIER],
                                              RECORD["model"], FRAME_BEAMS, totals, rc_columns.state_of(
                                                  record_frame(), block[JOINTS_KEY]["sway_flexibility_per_n"]))
        assert_alike(self, json.loads(json.dumps(again)), block)
        self.assertEqual(len(block["beams"]), len(RECORD["members"]["beams"]))
        self.assertEqual([row["id"] for row in block["stories"]], [level["id"] for level in RECORD["levels"]])

    def test_design_moments_and_shears_are_those_of_the_combination_table(self):
        block = RECORD[KEY]
        table = {}
        for row in csv.DictReader(StringIO(wind_combinations.combination_csv(RECORD))):
            if row["member"].startswith("beam"):
                table.setdefault((row["story_id"], row["x_m"], row["y_m"], row["end_x_m"], row["end_y_m"]), {})[row["force"]] = row
        self.assertEqual(len(table), len(block["beams"]))
        swaying, raised = ("L01", "L02", "L03", "L04", "L05"), 0
        totals = load_combinations.beam_totals(record_frame(), RECORD[load_combinations.KEY]["floor_load_n_m2"])
        for index, (beam, row) in enumerate(zip(RECORD["members"]["beams"], block["beams"], strict=True)):
            own = table[tuple(str(value) for value in member_forces.member_place("beams", beam)[1:])]
            if beam["level"] in swaying:
                raised += any(entry["sway_raise_nm"] > 0 for faces in row["flexure"].values() for entry in faces.values())
                continue
            sagging = {"start": 1.0, "end": -1.0, "midspan": -1.0}
            for location, force in (("start", "moment_start_nm"), ("end", "moment_end_nm"), ("midspan", "moment_mid_nm")):
                sign = sagging[location] * (1.0 if beam["direction"] == "x" else -1.0)
                high, low = float(own[force]["largest"]), float(own[force]["smallest"])
                sag, hog = (high, -low) if sign > 0 else (-low, high)
                faces = row["flexure"][location]
                self.assertAlmostEqual(faces["bottom"]["moment_nm"], max(sag, 0.0), delta=1e-6 * max(1.0, abs(sag)))
                self.assertAlmostEqual(faces["top"]["moment_nm"], max(hog, 0.0), delta=1e-6 * max(1.0, abs(hog)))
                if sag > 0:
                    self.assertEqual(faces["bottom"]["combination"], own[force]["largest_by" if sign > 0 else "smallest_by"])
                if hog > 0:
                    self.assertEqual(faces["top"]["combination"], own[force]["smallest_by" if sign > 0 else "largest_by"])
            end = max(float(own["shear_n"]["largest"]), -float(own["shear_n"]["smallest"]))
            self.assertAlmostEqual(row["shear"]["end"]["shear_n"], end, delta=1e-6 * end)
            stored = ("dead", "dead_staged", "live", "roof_live")
            self.assertEqual(float(totals["dead_staged"][index]), float(totals["dead"][index]))
            once, staged, live, roof = (float(totals[case][index]) - float(own["shear_n"][case]) for case in stored)
            recorded = RECORD[load_combinations.KEY]["cases"]
            live, roof = ([float(totals[name][index]) - recorded[name]["beams"][index][0] for name in recorded if name.split("@")[0] == case]
                          for case in ("live", "roof_live"))
            most, least = max(once, staged), min(once, staged)
            wind = -float(own["shear_n"]["wind_design"])
            reduced = RECORD[load_combinations.DESIGN_KEY]["live_load_factor"]
            sets = [(1.2, ((1.6, live), (0.5, roof))), (1.2, ((1.6, roof), (reduced, live))), (1.2, ((1.6, roof), (0.5, [wind]))),
                    (1.2, ((1.0, [wind]), (reduced, live), (0.5, roof))), (0.9, ((1.0, [wind]),)), (1.4, ())]
            start = max(max(factor * most + sum(share * max(*term, 0.0) for share, term in terms) for factor, terms in sets),
                        -min(factor * least + sum(share * min(*term, 0.0) for share, term in terms) for factor, terms in sets))
            self.assertAlmostEqual(row["shear"]["start"]["shear_n"], start, delta=1e-6 * start)
        self.assertGreater(raised, 0)

    def test_recorded_steel_follows_the_formulas_by_hand(self):
        block = RECORD[KEY]
        width, effective, concrete, rebar = 400.0, 635.0, 40.0, 400.0
        cracking = 0.63 * sqrt(concrete) * width * 700.0**2 / 6.0 / 1000.0
        self.assertAlmostEqual(block["values"]["cracking_moment_nm"], cracking, places=6)
        shear_strength = sqrt(concrete) / 6.0 * width * effective
        least = max(0.0625 * sqrt(concrete), 0.35) * width / 400.0 * 1000.0
        rules = {"none": 0, "cracking_moment": 0, "strength": 0}
        for row in block["beams"]:
            self.assertEqual(row["minimum_rule"], "cracking_moment")
            for location in LOCATIONS:
                for face in FACES:
                    entry = row["flexure"][location][face]
                    rules[entry["governed_by"]] += 1
                    if entry["moment_nm"] == 0:
                        self.assertEqual((entry["steel_mm2"], entry["governed_by"]), (0.0, "none"))
                        continue
                    self.assertAlmostEqual(entry["design_moment_nm"], max(entry["moment_nm"], 1.2 * cracking), places=6)
                    self.assertEqual(entry["governed_by"], "strength" if entry["moment_nm"] > 1.2 * cracking else "cracking_moment")
                    steel = closed_form_steel(entry["design_moment_nm"], width, effective, concrete, rebar)
                    self.assertAlmostEqual(entry["steel_mm2"], steel, delta=1e-9 * steel)
                    self.assertEqual(entry["reduction_factor"], 0.85)
                    depth = entry["steel_mm2"] * rebar / (0.85 * concrete * width)
                    self.assertAlmostEqual(entry["net_tensile_strain"], 0.0033 * (effective - depth / 0.8) / (depth / 0.8), places=9)
            for end in ("start", "end"):
                entry = row["shear"][end]
                if entry["shear_n"] <= 0.5 * 0.75 * shear_strength:
                    self.assertEqual((entry["governed_by"], entry["stirrups_mm2_per_m"]), ("none", 0.0))
                    continue
                needed = max(entry["shear_n"] / 0.75 - shear_strength, 0.0) / (400.0 * effective) * 1000.0
                self.assertAlmostEqual(entry["stirrups_mm2_per_m"], max(needed, least), places=6)
                self.assertEqual(entry["governed_by"], "strength" if needed > least else "minimum")
                self.assertEqual(entry["spacing_limit_mm"], effective / 2.0)
        self.assertEqual(sum(rules.values()), 6 * len(block["beams"]))
        self.assertTrue(all(rules.values()), rules)
        self.assertEqual(block["counts"], {"beams": len(block["beams"]), "flexure_inadequate": 0, "shear_inadequate": 0, "deep": 0})
        self.assertTrue(block["adequate"])

    def test_story_rows_and_table_of_the_record_agree_with_its_beams(self):
        block = RECORD[KEY]
        beams = RECORD["members"]["beams"]
        rows = list(csv.DictReader(StringIO(design_csv(beams, block))))
        self.assertEqual(len(rows), 8 * len(beams))
        for story in block["stories"]:
            own = [row for row in rows if row["story_id"] == story["id"]]
            for key, check, face in (("top_steel_mm2", "flexure", "top"), ("bottom_steel_mm2", "flexure", "bottom"),
                                     ("stirrups_mm2_per_m", "shear", "")):
                largest = max(float(row["required"]) for row in own if (row["check"], row["face"]) == (check, face))
                self.assertAlmostEqual(story[key]["value"], largest, delta=1e-9 * max(largest, 1.0))
                kept = block["beams"][story[key]["member"]]
                self.assertEqual(beams[story[key]["member"]]["level"], story["id"])
                found = kept["shear"][story[key]["location"]] if check == "shear" else kept["flexure"][story[key]["location"]][face]
                self.assertEqual((found["stirrups_mm2_per_m"] if check == "shear" else found["steel_mm2"], found["combination"]),
                                 (story[key]["value"], story[key]["combination"]))
        self.assertEqual(FILE, "beam-design.csv")


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesDesignTests(unittest.TestCase):
    def test_moments_and_shears_of_a_loaded_frame_satisfy_statics_with_the_signs_the_design_uses(self):
        import numpy as np
        import openseespy.opensees as ops

        frame = Frame(SMALL, STORIES)
        depths = load_combinations.tributary(frame)
        intensity = load_combinations.intensities(frame, depths, [6000.0, 4000.0])
        try:
            frame.build(ops)
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            for row, (tag, *_) in enumerate(frame.beams):
                for k, load in enumerate(intensity[row]):
                    ops.eleLoad("-ele", tag, "-type", "-beamUniform", 0., -float(load), 0., k / 16, (k + 1) / 16)
            ops.integrator("LoadControl", 1.)
            ops.analysis("Static")
            self.assertEqual(ops.analyze(1), 0)
            _, beams = member_forces.read(ops, frame, intensity)
            start_shear = np.array([ops.eleForce(tag)[2] for tag, *_ in frame.beams])
        finally:
            ops.wipe()
        totals = load_combinations.beam_totals(frame, {case: [6000.0, 4000.0] for case in load_combinations.CASES})[DEAD]
        directions = [direction for *_, direction in frame.beams]
        table = rc_beams.components(beams, totals, directions)
        np.testing.assert_allclose(table[:, 0], start_shear, rtol=1e-9, atol=1e-6)
        np.testing.assert_allclose(table[:, 0] + table[:, 1], totals, rtol=1e-12)
        self.assertTrue((table[:, :2] > 0).all())
        self.assertTrue((table[:, 2:4] < 0).all())
        self.assertTrue((table[:, 4] > 0).all())
        for row, (_, _, i, j, direction) in enumerate(frame.beams):
            length = member_forces.beam_length(frame, i, j, direction)
            step = length / 16
            for column, point in ((3, length), (4, length / 2.0)):
                load = sum(intensity[row][k] * step * (point - (k + 0.5) * step) for k in range(16) if (k + 1) * step <= point + 1e-9)
                expected = table[row, 2] + table[row, 0] * point - load
                self.assertAlmostEqual(table[row, column], expected, delta=1e-6 * abs(table[row, 2]))

    def test_tower_analysis_reproduces_the_recorded_design(self):
        report = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                               combination=FRAME_COMBINATION, beam_materials=FRAME_BEAMS, column_bars=COLUMN_BARS)
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(list(report["checks"]), list(RECORD["checks"]))
        self.assertEqual(report["tolerances"], RECORD["tolerances"])
        self.assertLessEqual(report["errors"][ERROR], ROUND_TRIP_LIMIT)
        assert_alike(self, json.loads(json.dumps(report[KEY])), RECORD[KEY])
        without = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                                combination=FRAME_COMBINATION)
        self.assertNotIn(KEY, without)
        self.assertNotIn(CHECK, without["checks"])
        self.assertNotIn(ERROR, without["errors"])
        self.assertNotIn(ERROR, without["tolerances"])
        self.assertEqual(without["members"], report["members"])
        self.assertEqual(without[load_combinations.DESIGN_KEY], report[load_combinations.DESIGN_KEY])

    def test_analysis_refuses_a_design_without_combinations_or_with_materials_outside_the_code(self):
        inputs = (TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes())
        with self.assertRaisesRegex(ValueError, "A beam design needs the load combinations"):
            analyze_frame(*inputs, beam_materials=FRAME_BEAMS)
        for wrong, message in (({**FRAME_BEAMS, "concrete_strength_mpa": 17.0}, "between 18 and 90 MPa"),
                               ({**FRAME_BEAMS, "rebar_yield_mpa": 700.0}, "at most 600 MPa"),
                               ({**FRAME_BEAMS, "bar_centre_mm": 400.0}, "below half the beam depth, 350 mm"),
                               ({"concrete_strength_mpa": 40.0}, "A beam design needs the concrete strength")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, message):
                analyze_frame(*inputs, combination=FRAME_COMBINATION, beam_materials=wrong)

    def test_command_writes_the_design_and_its_table(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["analyze-frame", *OPTIONS]), 0)
        report = json.loads(output.getvalue())
        self.assertTrue(report["checks"][CHECK])
        self.assertEqual(report[KEY]["inputs"], FRAME_BEAMS)
        assert_alike(self, report[KEY], RECORD[KEY])
        table = StringIO()
        with redirect_stdout(table):
            self.assertEqual(main(["analyze-frame", *OPTIONS, "--format", "beams-csv"]), 0)
        self.assertEqual(table.getvalue(), design_csv(report["members"]["beams"], report[KEY]))
        strong = StringIO()
        with redirect_stdout(strong):
            self.assertEqual(main(["analyze-frame", *OPTIONS[:6], "--concrete-strength", "30", "--rebar-yield", "600",
                                   "--stirrup-yield", "500", "--bar-centre", "70"]), 0)
        self.assertEqual(json.loads(strong.getvalue())[KEY]["inputs"],
                         {"concrete_strength_mpa": 30.0, "rebar_yield_mpa": 600.0, "stirrup_yield_mpa": 500.0, "bar_centre_mm": 70.0})

    def test_command_refuses_half_a_design(self):
        combined = OPTIONS[:6]
        for options, message in (
                ([*combined, "--concrete-strength", "40"], "needs --concrete-strength, --rebar-yield and --bar-centre together"),
                ([*combined, "--rebar-yield", "400", "--bar-centre", "65"], "needs --concrete-strength, --rebar-yield and --bar-centre"),
                ([*combined, "--stirrup-yield", "400"], "needs --concrete-strength, --rebar-yield and --bar-centre together"),
                ([*combined, "--format", "beams-csv"], "--format beams-csv requires --concrete-strength"),
                (OPTIONS[6:], "A beam design needs the load combinations"),
                ([*combined, "--concrete-strength", "40", "--rebar-yield", "600", "--bar-centre", "65"], "Give --stirrup-yield"),
                ([*combined, "--concrete-strength", "17", "--rebar-yield", "400", "--bar-centre", "65"], "between 18 and 90 MPa"),
                ([*combined, "--concrete-strength", "40", "--rebar-yield", "400", "--bar-centre", "350"], "below half the beam depth")):
            errors = StringIO()
            with self.subTest(options=options), redirect_stderr(errors), redirect_stdout(StringIO()):
                self.assertEqual(main(["analyze-frame", *options]), 1)
                self.assertIn(message, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
