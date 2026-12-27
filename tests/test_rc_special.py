import json
from math import sqrt
import unittest
from unittest.mock import patch

from windforma import column_sections, load_combinations, rc_bars, rc_beams, rc_columns, rc_cutoffs, rc_joints, rc_special, seismic_design
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import building_frame

import test_rc_bars
from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, MATERIALS, OPTIONS, RECORDS
from test_rc_joints import SECTION, frame


A25 = 506.7
SYSTEM = "rc_special_moment_frame"
BLOCK = 0.85 * 40 * 400


def placed(bars, depth=635.0):
    return {"steel_mm2": bars * A25, "effective_depth_mm": depth, "layers": [bars], "bars": bars}


def probable(bars, depth=635.0):
    force = bars * A25 * 500
    pressed = max(force - BLOCK * 65, 0.0)
    block = force - pressed
    return (block * (depth - block / BLOCK / 2) + pressed * (depth - 65)) / 1e6


def designed(name="response spectrum", change=None, choices=None, bars=4):
    record = json.loads(json.dumps(RECORDS[name]))
    record[SEISMIC_KEY]["system"]["key"] = SYSTEM
    for key, value in (change or {}).items():
        record["model"][key] = value
    model, built = record["model"], building_frame(record["model"])[0]
    materials = {key: record[rc_beams.KEY]["inputs"][key] for key in MATERIALS}
    state = rc_columns.state_of(built, record[rc_beams.KEY][rc_beams.JOINTS_KEY]["sway_flexibility_per_n"])
    totals = load_combinations.beam_totals(built, record[load_combinations.KEY]["floor_load_n_m2"])
    record[rc_beams.KEY] = seismic_design.beam_design(record, model, materials, totals, state)
    record[rc_columns.KEY] = seismic_design.column_design(record, model, materials, bars, state)
    record[rc_joints.KEY] = seismic_design.joint_design(record, model, state)
    record[rc_bars.KEY], span = seismic_design.bar_layout(record, model, state, choices, built)
    return record, span


class LimitTests(unittest.TestCase):
    def test_the_steel_and_strength_shares_of_the_system(self):
        self.assertAlmostEqual(rc_special.least_steel_mm2(SECTION, MATERIALS), 1.4 * 400 * 635 / 400)
        self.assertEqual(rc_beams.STRENGTH_SHARES[rc_beams.SPECIAL], (0.5, 0.25))
        floors = rc_bars.strength_floors({("start", "top"): 8.0, ("end", "top"): 4.0}, {"bottom_share_at_joint": 0.5, "share_anywhere": 0.25})
        self.assertEqual((floors["start", "bottom"], floors["end", "bottom"], floors["midspan", "top"]), (4.0, 2.0, 2.0))
        self.assertEqual(seismic_design.beam_rules(SYSTEM), rc_beams.SPECIAL)

    def test_hooks_follow_the_special_formula(self):
        hook, straight = rc_joints.hook_lengths(25.4, MATERIALS, rc_beams.SPECIAL)
        self.assertAlmostEqual(hook, 400 * 25.4 / (5.4 * sqrt(40)))
        self.assertEqual(straight, rc_joints.hook_lengths(25.4, MATERIALS)[1])
        self.assertEqual(rc_joints.hook_lengths(9.53, MATERIALS, rc_beams.SPECIAL)[0], 150.0)

    def test_columns_have_to_be_a_fifth_stronger_once_they_are_pressed(self):
        model = {"column_width_x_m": 0.5, "column_depth_y_m": 0.4}
        limit = 0.1 * 200000 * 40
        for rules, axial, asked in ((rc_beams.SPECIAL, [limit * 1.01, 0.0], 1.2), (rc_beams.SPECIAL, [limit, 0.0], 1.0),
                                    (rc_beams.INTERMEDIATE, [limit * 5], 1.0)):
            self.assertEqual(rc_joints.strength_asked(rules, axial, model, MATERIALS), asked)

    def test_spacing_by_the_distance_of_the_held_bars(self):
        self.assertEqual([rc_special.spacing_x_mm(apart) for apart in (150.0, 200.0, 275.0, 350.0, 500.0)], [150.0, 150.0, 125.0, 100.0, 100.0])
        self.assertEqual(rc_special.leg_layout(100.0, 25.4, 4), (1, 250.8))
        self.assertEqual(rc_special.leg_layout(149.0, 27.0, 4), (2, 176.0))
        self.assertEqual(rc_special.leg_layout(160.0, 25.0, 4), (2, 185.0))
        self.assertEqual([rc_special.legs(count, 238.0, 25.4) for count in (2, 3, 4, 5)], [2, 2, 3, 3])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ShearTests(unittest.TestCase):
    def test_beam_shear_comes_from_the_bars_and_the_weight(self):
        faces = {"start": {"top": placed(5), "bottom": placed(3)}, "end": {"top": placed(4), "bottom": placed(2)}}
        sway = max(probable(5) + probable(2), probable(3) + probable(4)) / 5.3
        gravity = {"ends": [90e3, 100e3], "middle": [40e3, 45e3]}
        found = rc_special.beam_shear(faces, gravity, SECTION, MATERIALS, 5.3, 635.0)
        self.assertAlmostEqual(found["sway_shear_n"] / 1000, sway, places=6)
        self.assertAlmostEqual(found["ends"]["shear_n"] / 1000, sway + 100, places=6)
        self.assertEqual(found["ends"]["concrete_n"], 0.0)
        self.assertAlmostEqual(found["ends"]["mm2_per_m"], (sway + 100) * 1000 / 0.75 / (400 * 635) * 1000)
        concrete = sqrt(40) / 6 * 400 * 635
        self.assertAlmostEqual(found["middle"]["concrete_n"], concrete)
        heavy = rc_special.beam_shear(faces, {"ends": [sway * 1001, 0.0], "middle": [0.0, 0.0]}, SECTION, MATERIALS, 5.3, 635.0)
        self.assertAlmostEqual(heavy["ends"]["concrete_n"], concrete)
        self.assertTrue(heavy["ends"]["carries_shear"])
        crushed = rc_special.beam_shear(faces, {"ends": [2e6, 0.0], "middle": [0.0, 0.0]}, SECTION, MATERIALS, 5.3, 635.0)
        self.assertFalse(crushed["ends"]["carries_shear"])

    def test_weight_on_a_beam_between_its_columns(self):
        import numpy as np

        dead, live = np.full((1, 16), 20e3), np.full((1, 16), 10e3)
        combos = [("a", {"dead": 1.4}), ("b", {"dead": 1.2, "seismic": 1.0, "live": 0.5}), ("c", {"dead": 0.9, "seismic": 1.0})]
        self.assertIn(load_combinations.SEISMIC, combos[1][1])
        found = rc_special.gravity_shears({"dead": dead, "live": live, "roof_live": 0 * live}, combos, np.array([6.0]), np.array([0.7]), 1.4)
        load = 1.2 * 20 + 0.5 * 10
        self.assertTrue(np.allclose(found["ends"], load * 5.3 / 2 * 1000))
        self.assertTrue(np.allclose(found["middle"], load * (5.3 / 2 - 1.4) * 1000))
        slanted = np.zeros((1, 16))
        slanted[0, :8] = 10e3
        found = rc_special.gravity_shears({"dead": slanted, "live": 0 * live, "roof_live": 0 * live}, combos, np.array([6.0]), np.array([0.6]), 1.4)
        near = 1.2 * 10 * 2.7 * (5.4 - 1.35) / 5.4
        self.assertTrue(np.allclose(found["ends"], [[near * 1000, (1.2 * 27 - near) * 1000]]))

    def test_column_moments_match_a_sum_over_strips(self):
        import numpy as np

        section = column_sections.Section(700.0, 600.0, 65.0, 4, 40.0, 400.0)
        found, error = rc_special.column_moments([0], section, [12 * A25], ([1e6], [3e6]))
        self.assertLess(error, 1e-9)

        def by_strips(axial, size, across):
            places = [65 + (size - 130) * step / 3 for step in range(4)]
            counts = [4, 2, 2, 4]
            low, high = 1.0, 3 * size
            for _ in range(80):
                axis = (low + high) / 2
                strain = [0.0033 * (axis - place) / axis for place in places]
                stress = [min(max(value * 200000, -500), 500) - (0.85 * 40 if place < 0.8 * axis else 0) for value, place in zip(strain, places)]
                stress = [value if value < 0 or place < 0.8 * axis else value for value, place in zip(stress, places)]
                block = min(0.8 * axis, size)
                force = 0.85 * 40 * across * block + sum(count * A25 * value for count, value in zip(counts, stress))
                low, high = (low, axis) if force > axial else (axis, high)
            return (0.85 * 40 * across * block * (size - block) / 2 + sum(
                count * A25 * value * (size / 2 - place) for count, value, place in zip(counts, stress, places))) / 1e6

        for k, (size, across) in enumerate(((700.0, 600.0), (600.0, 700.0))):
            most = max(by_strips(axial, size, across) for axial in np.linspace(1e6, 3e6, 41))
            self.assertAlmostEqual(float(found[0][k]) / 1000 / most, 1.0, delta=2e-3)

    def test_column_shear_stops_at_what_the_beams_can_pass_on(self):
        columns = [{"story": story, "x_m": 0.0, "y_m": 0.0} for story in ("L01", "L02")]
        design = {"columns": [{"shear": {axis: {"shear_n": force} for axis in "xy"}} for force in (50e3, 900e3)]}
        found = rc_special.column_shears(columns, [[1e6, 2e6], [1e6, 2e6]], [{"x": 6e5, "y": 9e6}, {"x": 3e5, "y": None}], [4.0, 3.0], design)
        self.assertEqual(found[0]["x"]["capacity_shear_n"], (6e5 + 1e6) / 4)
        self.assertEqual(found[0]["y"]["capacity_shear_n"], 1e6)
        self.assertEqual((found[1]["x"]["capacity_shear_n"], found[1]["x"]["shear_n"]), ((3e5 + 6e5) / 3, 900e3))
        self.assertEqual(found[1]["y"]["capacity_shear_n"], 4e6 / 3)

    def test_beams_pass_their_moments_on_in_the_worse_sense(self):
        columns, beams = frame()
        rows = [{"faces": {"start": {"top": placed(5), "bottom": placed(2)}, "end": {"top": placed(4), "bottom": placed(3)}}} for _ in beams]
        rows[-1] = None
        found = rc_special.joint_moments(columns, beams, rows, {"section": SECTION, "inputs": MATERIALS})
        place = {(column["story"], column["x_m"], column["y_m"]): index for index, column in enumerate(columns)}
        inner = max(probable(4) + probable(2), probable(3) + probable(5))
        self.assertAlmostEqual(found[place["L01", 6.0, 0.0]]["x"] / 1000, inner, places=6)
        self.assertAlmostEqual(found[place["L01", 0.0, 0.0]]["x"] / 1000, probable(5), places=6)
        self.assertIsNone(found[place["L04", 12.0, 12.0]]["y"])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ColumnTieTests(unittest.TestCase):
    def ties(self, shear, low, tie="D13", bars=4):
        section = column_sections.Section(700.0, 600.0, 65.0, bars, 40.0, 400.0)
        geometry = rc_bars.column_geometry(section, "D25", tie, bars, 40.0)
        rules = rc_columns.tie_rules(section, [3.3], rc_beams.SPECIAL)
        shears = {axis: {"shear_n": force} for axis, force in zip("xy", shear)}
        return rc_special.column_ties(shears, low, geometry, section, MATERIALS, rules, bars, {"x": 570.0, "y": 480.0}), geometry

    def test_ties_hold_the_core_together(self):
        found, _ = self.ties((0.0, 0.0), 5e6)
        cover = 65 - 12.7 - 12.7
        inner = (700 - 2 * cover) * (600 - 2 * cover)
        factor = max(0.3 * (420000 / inner - 1), 0.09)
        self.assertAlmostEqual(found["needs"]["x"]["confinement_mm2_per_m"], factor * (600 - 2 * cover - 12.7) * 0.1 * 1000)
        self.assertAlmostEqual(found["needs"]["y"]["confinement_mm2_per_m"], factor * (700 - 2 * cover - 12.7) * 0.1 * 1000)
        self.assertEqual(found["ends"]["governed_by"], rc_bars.SPACING_CORE)
        self.assertAlmostEqual(found["ends"]["limit_mm"], min(found["legs"][axis] * 126.7 * 1000 / found["needs"][axis]["confinement_mm2_per_m"]
                                                              for axis in "xy"))
        self.assertEqual((found["joint"], found["middle"]["limit_mm"], found["middle"]["spacing_mm"]), (found["ends"], 150.0, 150.0))

    def test_shear_needs_more_ties_where_the_column_carries_little(self):
        low = 0.05 * 420000 * 40
        pressed, _ = self.ties((900e3, 0.0), low * 1.001)
        light, _ = self.ties((900e3, 0.0), low * 0.999)
        carried = (1 + low / 420000 / 14) * sqrt(40) * 600 * 570 / 6
        self.assertAlmostEqual(light["needs"]["x"]["shear_ends_mm2_per_m"], 1.2e6 / (400 * 570) * 1000)
        self.assertAlmostEqual(pressed["needs"]["x"]["shear_ends_mm2_per_m"], (1.2e6 - carried) / (400 * 570) * 1000, delta=1.0)
        self.assertAlmostEqual(light["needs"]["x"]["shear_middle_mm2_per_m"], (1.2e6 - carried) / (400 * 570) * 1000, delta=1.0)
        self.assertTrue(light["carries_shear"])
        self.assertFalse(self.ties((9e6, 0.0), low)[0]["carries_shear"])

    def test_bars_too_far_apart_are_flagged(self):
        self.assertFalse(self.ties((0.0, 0.0), 5e6, bars=2)[0]["legs_close"])
        self.assertTrue(self.ties((0.0, 0.0), 5e6, bars=3)[0]["legs_close"])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class SpecialFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {name: designed(name) for name in ("response spectrum", "record suite")}

    def test_every_beam_can_yield_before_it_fails_in_shear(self):
        for name, (record, span) in self.records.items():
            block = record[rc_bars.KEY]
            self.assertTrue(block["adequate"], name)
            self.assertLess(block["strength_relative"], 1e-9)
            tie = rc_bars.BARS[block["beams"]["stirrup"]][1]
            for index, row in enumerate(block["beams"]["beams"]):
                faces, stirrups, clear = row["faces"], row["stirrups"], span["clear_mm"][index] / 1000
                steel = {(end, face): probable(faces[end][face]["bars"], faces[end][face]["effective_depth_mm"])
                         for end in ("start", "end") for face in ("top", "bottom")}
                sway = max(steel["start", "top"] + steel["end", "bottom"], steel["start", "bottom"] + steel["end", "top"]) / clear
                depth = min(faces[end][face]["effective_depth_mm"] for end in ("start", "end") for face in ("top", "bottom"))
                for zone in ("ends", "middle"):
                    total = sway + span["gravity_shear_n"][zone][index].max() / 1000
                    concrete = 0.0 if zone == "ends" and sway >= total / 2 else sqrt(40) / 6 * 400 * depth / 1000
                    held = 0.75 * (concrete + stirrups["legs"] * tie * 400 * depth / stirrups[zone]["spacing_mm"] / 1000)
                    self.assertGreaterEqual(held * (1 + 1e-9), total, (name, index, zone))
                self.assertLessEqual(stirrups["ends"]["spacing_mm"], min(depth / 4, 8 * 25.4, 24 * 9.53, 300))
                self.assertLessEqual(stirrups["middle"]["spacing_mm"], depth / 2)
                nominal = {(place, face): faces[place][face]["strength_nm"] for place in faces for face in ("top", "bottom")}
                largest = max(nominal[end, face] for end in ("start", "end") for face in ("top", "bottom"))
                self.assertGreaterEqual(min(nominal.values()), largest / 4 * (1 - 1e-6))
                for end in ("start", "end"):
                    self.assertGreaterEqual(nominal[end, "bottom"], nominal[end, "top"] / 2 * (1 - 1e-6))
                for entry in faces.values():
                    for face in entry.values():
                        self.assertTrue(1.4 * 400 * 635 / 400 <= face["steel_mm2"] <= 0.025 * 400 * face["effective_depth_mm"])

    def test_columns_are_stronger_and_well_tied(self):
        for name, (record, _) in self.records.items():
            block, joints = record[rc_bars.KEY], record[rc_bars.KEY]["joints"]
            for row in joints["joints"]:
                self.assertTrue(row["x"]["columns_stronger"] and row["y"]["columns_stronger"])
            area = rc_bars.BARS[block["columns"]["stories"][0]["tie"]][1]
            for row in block["columns"]["columns"]:
                ties, part = row["ties"], row["capacity"]
                self.assertLessEqual(ties["ends"]["spacing_mm"], min(700 / 4, 6 * 25.4, 150))
                self.assertLessEqual(ties["ends"]["limit_mm"], 100 + (350 - ties["leg_distance_mm"]) / 3 + 1e-9)
                self.assertLessEqual(ties["middle"]["spacing_mm"], 150)
                self.assertEqual(ties["joint"], ties["ends"])
                for axis in ("x", "y"):
                    self.assertGreaterEqual(ties["legs"][axis] * area / ties["ends"]["spacing_mm"] * 1000 * (1 + 1e-9),
                                            ties["needs"][axis]["confinement_mm2_per_m"])
                    self.assertGreaterEqual(part[axis]["shear_n"], part[axis]["capacity_shear_n"])

    def test_small_columns_fail_with_the_reason(self):
        record, _ = designed(change={"column_width_x_m": 0.45, "column_depth_y_m": 0.45})
        found = record[rc_bars.KEY]
        self.assertFalse(found["adequate"])
        self.assertGreater(found["joints"]["counts"]["weaker_columns"], 0)
        self.assertGreaterEqual(found["joints"]["counts"]["inadequate"], found["joints"]["counts"]["weaker_columns"] - 9)
        self.assertAlmostEqual(record[rc_columns.KEY]["values"]["most_steel_mm2"], 0.06 * 450**2)

    def test_size_limits_of_the_system(self):
        record, _ = designed(change={"beam_width_m": 0.2, "column_width_x_m": 1.2, "column_depth_y_m": 0.4})
        rows = {row["name"]: row for row in record[rc_bars.KEY][rc_special.KEY]["limits"]}
        self.assertEqual({name for name, row in rows.items() if not row["adequate"]},
                         {"beam_width_mm", "beam_width_by_depth", "column_width_by_depth"})
        self.assertEqual((rows["column_width_mm"]["value"], rows["beam_width_by_column"]["limit"]), (400.0, 400 + 1.5 * 700))
        self.assertAlmostEqual(rows["clear_span_by_depth"]["value"], (6.0 - 1.2) / 0.635)
        self.assertFalse(record[rc_bars.KEY]["adequate"])

    def test_bars_too_thick_for_the_joint_are_refused(self):
        record, _ = designed(choices={"beam_bar": "D32"})
        self.assertFalse(record[rc_bars.KEY]["beams"]["hook_fits"])

    def arranged(self, system, main, section=SECTION, materials=MATERIALS, steel=0.0):
        _, beams = frame()
        block = test_rc_bars.beam_design(beams, {("midspan", "bottom"): steel}, section=section, materials=materials)
        block[rc_beams.RULES_KEY] = rc_beams.frame_rules(section, block["values"], system)
        geometry = rc_bars.beam_geometry(section, materials, main, "D10")
        return rc_bars.arrange(block, [], geometry, block[rc_beams.RULES_KEY])[0][0]["faces"]["midspan"]

    def test_every_section_has_the_least_and_not_more_than_the_most_steel(self):
        face = self.arranged(rc_beams.SPECIAL, "D16")["top"]
        self.assertEqual((face["bars"], face["governed_by"]), (5, rc_bars.LEAST_STEEL))
        self.assertGreaterEqual(5 * 198.6, 889)
        self.assertEqual(self.arranged(rc_beams.INTERMEDIATE, "D16")["top"]["bars"], 2)
        strong = {**MATERIALS, "concrete_strength_mpa": 90.0}
        face = self.arranged(rc_beams.SPECIAL, "D16", materials=strong)["top"]
        cracking = 1.2 * 0.63 * sqrt(90) * 400 * 700**2 / 6
        self.assertGreater(face["bars"], 5)
        self.assertGreaterEqual(face["strength_nm"] * 1000, cracking)
        self.assertLess(0.85 * 5 * 198.6 * 400 * 635, cracking)
        flat = {"width_mm": 900.0, "depth_mm": 300.0, "effective_depth_mm": 235.0}
        self.assertEqual(self.arranged(rc_beams.SPECIAL, "D25", flat, steel=11 * A25)["bottom"]["fails"], [rc_bars.TOO_MUCH_STEEL])
        self.assertNotIn("fails", self.arranged(rc_beams.INTERMEDIATE, "D25", flat, steel=11 * A25)["bottom"])

    def test_bars_through_the_joint_limit_the_size_too(self):
        hooks = {axis: {"largest_bar": "D29", "through_bar": bar} for axis, bar in (("x", "D25"), ("y", "D35"))}
        self.assertEqual(rc_bars.hook_limit_mm({"system": rc_beams.SPECIAL, "hooks": hooks}), 25.4)
        self.assertEqual(rc_bars.hook_limit_mm({"system": rc_beams.INTERMEDIATE, "hooks": hooks}), 28.6)

    def relayout(self):
        record, _ = self.records["response spectrum"]
        built = building_frame(record["model"])[0]
        state = rc_columns.state_of(built, record[rc_beams.KEY][rc_beams.JOINTS_KEY]["sway_flexibility_per_n"])
        return seismic_design.bar_layout(record, record["model"], state, None, built)[0]

    def test_each_failed_check_fails_the_arrangement(self):
        with patch.object(rc_special, "LEAST_CONCRETE_MPA", 50.0):
            found = self.relayout()
        self.assertEqual((found["beams"]["adequate"], found["columns"]["adequate"], found["joints"]["adequate"], found["adequate"]),
                         (True, True, True, False))
        with patch.object(rc_joints, "STRONGER", 50.0):
            found = self.relayout()
        self.assertGreater(found["joints"]["counts"]["weaker_columns"], 0)
        self.assertEqual((found["joints"]["counts"]["inadequate"], found["joints"]["adequate"], found["adequate"]),
                         (found["joints"]["counts"]["weaker_columns"], False, False))
        original = rc_special.column_ties
        for key in ("carries_shear", "legs_close"):
            with patch.object(rc_special, "column_ties", lambda *values: {**original(*values), key: False}):
                self.assertFalse(self.relayout()["columns"]["adequate"], key)

    def test_the_layout_needs_the_loads_along_the_beams(self):
        record, _ = self.records["response spectrum"]
        block = record[rc_beams.KEY]
        with self.assertRaisesRegex(ValueError, "loads along its beams"):
            rc_bars.with_stirrups([None] * len(block["beams"]), block, {}, None)

    def test_cutoffs_and_tables_know_the_legs(self):
        record, span = self.records["response spectrum"]
        block, members = record[rc_bars.KEY], record["member_forces"]
        index = next(index for index, row in enumerate(block["beams"]["beams"]) if row["stirrups"]["legs"] == 3)
        geometry = rc_bars.beam_geometry(record[rc_beams.KEY]["section"], MATERIALS, "D25", block["beams"]["stirrup"])
        beam = rc_cutoffs.Beam(span, index, record[rc_beams.KEY], geometry, block["beams"]["beams"][index]["stirrups"], {})
        spacing = block["beams"]["beams"][index]["stirrups"]["ends"]["spacing_mm"]
        self.assertAlmostEqual(beam.shear_strength(100.0, 600.0), 0.75 * (sqrt(40) / 6 * 400 * 600 + 3 * geometry_area(geometry) * 400 * 600 / spacing))
        lines = rc_bars.beam_csv(members["beams"], record[rc_beams.KEY], block).splitlines()
        ends = lines[1 + 8 * index + 6].split(",")
        self.assertEqual((ends[21], float(ends[22])), ("3", spacing))
        self.assertAlmostEqual(float(ends[12]), 3 * geometry_area(geometry) * 1000 / spacing)


def geometry_area(geometry):
    return rc_bars.BARS[geometry["stirrup"]][1]


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class SpecialCommandTests(unittest.TestCase):
    run_command = test_rc_bars.LayoutCommandTests.run_command

    def test_the_command_designs_the_frame_and_asks_for_the_columns(self):
        base = ("analyze-response-spectrum", "--design-system", "rc-special-moment-frame", "--seismic-class", "i", "--live-load", "2.5", *OPTIONS)
        code, _, errors = self.run_command(*base)
        self.assertEqual(code, 1)
        self.assertIn("give the number of main bars along each column face", errors)
        code, output, _ = self.run_command(*base, "--column-bars", "4")
        report = json.loads(output)
        self.assertEqual((code, report["verified"], report[rc_bars.KEY]["adequate"]), (0, True, True))
        self.assertEqual(report[rc_beams.KEY][rc_beams.RULES_KEY]["system"], rc_beams.SPECIAL)


if __name__ == "__main__":
    unittest.main()
