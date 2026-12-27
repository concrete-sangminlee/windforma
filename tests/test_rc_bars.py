from contextlib import redirect_stderr, redirect_stdout
import csv
from io import StringIO
import json
from math import ceil, sqrt
import unittest

from windforma import column_sections, load_combinations, member_forces, rc_bars, rc_beams, rc_columns, rc_joints, seismic_design
from windforma.cli import main
from windforma.rc_bars import CHECK, ERROR, KEY, STRENGTH_LIMIT
from windforma.rc_joints import KEY as JOINTS_KEY
from windforma.seismic_design import KEY as SEISMIC_KEY

from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, MATERIALS, OPTIONS, RECORDS
from test_rc_joints import HEIGHTS, MODEL, SECTION, frame, heights_of, members_of


D25, A25 = 25.4, 506.7
EDGE = 65 - D25 / 2 + 3 * 9.53
REACH = 400 - 2 * EDGE


def layer(depth, area, concrete=40.0, width=400.0, rebar=400.0):
    block = area * rebar / (0.85 * concrete * width)
    return 0.85 * area * rebar * (depth - block / 2) / 1e6


def beam_design(beams, steel=None, moments=None, rules=True, shear=0.0, section=None, materials=MATERIALS):
    steel, moments = steel or {}, moments or {}
    section = section or SECTION
    rows = [{"flexure": {place: {face: {"steel_mm2": steel.get((place, face), 0.0), "design_moment_nm": moments.get((place, face), 0.0)}
                                 for face in rc_beams.FACES} for place in rc_beams.LOCATIONS},
             "shear": {end: {"shear_n": shear} for end in rc_beams.ENDS}} for _ in beams]
    values = {"minimum_stirrups_mm2_per_m": 0.0625 * sqrt(40) * 400 / 400 * 1000, "stirrup_spacing_limit_mm": 317.5}
    block = {"inputs": dict(materials), "section": dict(section), "values": values, "beams": rows}
    if rules:
        block[rc_beams.RULES_KEY] = rc_beams.frame_rules(section, values)
    return block


class SizeTests(unittest.TestCase):
    def test_cover_bends_and_gaps_follow_the_details_code(self):
        self.assertEqual([rc_bars.least_cover_mm(value) for value in (24.0, 39.9, 40.0, 60.0)], [40.0, 40.0, 30.0, 30.0])
        self.assertAlmostEqual(rc_bars.edge_mm(65.0, D25, 9.53), EDGE)
        self.assertAlmostEqual(rc_bars.edge_mm(80.0, 34.9, 9.53), 80 - 17.45 + 28.59)
        self.assertAlmostEqual(rc_bars.clear_least_mm(D25, False), 100 / 3)
        self.assertAlmostEqual(rc_bars.clear_least_mm(34.9, False), 34.9)
        self.assertAlmostEqual(rc_bars.clear_least_mm(D25, True), 40.0)
        self.assertAlmostEqual(rc_bars.clear_least_mm(34.9, True), 1.5 * 34.9)

    def test_bars_stand_close_enough_to_keep_cracks_fine(self):
        stress = 400 * 2 / 3
        self.assertAlmostEqual(rc_bars.crack_spacing_mm(52.3, 400.0), 375 * 280 / stress - 2.5 * 52.3)
        self.assertAlmostEqual(rc_bars.crack_spacing_mm(20.0, 400.0), 300 * 280 / stress)

    def test_layers_hold_as_many_bars_as_fit(self):
        found = rc_bars.beam_geometry(SECTION, MATERIALS, "D25", "D10")
        self.assertAlmostEqual(found["reach_mm"], REACH)
        self.assertEqual(found["bars_per_layer"], int(REACH // (D25 + 100 / 3)) + 1)
        self.assertEqual((found["bars_per_layer"], found["crack_bars"]), (5, 2))
        self.assertAlmostEqual(found["cover_mm"], 65 - 12.7 - 9.53)
        self.assertTrue(found["cover_adequate"])
        wide = rc_bars.beam_geometry({**SECTION, "width_mm": 900.0}, MATERIALS, "D16", "D13")
        edge = 65 - 15.9 / 2 + 3 * 12.7
        limit = 375 * 1.05 - 2.5 * (65 - 15.9 / 2)
        self.assertEqual(wide["bars_per_layer"], int((900 - 2 * edge) // (15.9 + 100 / 3)) + 1)
        self.assertEqual(wide["crack_bars"], ceil((900 - 2 * edge) / limit) + 1)
        self.assertFalse(rc_bars.beam_geometry(SECTION, {**MATERIALS, "bar_centre_mm": 50.0}, "D25", "D10")["cover_adequate"])
        self.assertEqual(rc_bars.beam_geometry({**SECTION, "width_mm": 150.0}, MATERIALS, "D25", "D10")["bars_per_layer"], 0)

    def test_entered_sizes_are_read_and_wrong_ones_refused(self):
        self.assertEqual(rc_bars.read_choices({"beam_bar": "D22"}), {"beam_bar": "D22", "column_bar": None, "tie_bar": None})
        for values in ({"beam_bar": "D10"}, {"tie_bar": "D25"}, {"bar": "D25"}, "D25"):
            with self.subTest(values=values), self.assertRaises(ValueError):
                rc_bars.read_choices(values)
        with self.assertRaisesRegex(ValueError, "beam design"):
            rc_bars.read_inputs({"beam_bar": "D25"}, None, None)
        with self.assertRaisesRegex(ValueError, "column design"):
            rc_bars.read_inputs({"column_bar": "D25"}, MATERIALS, None)
        self.assertEqual(rc_bars.read_inputs(None, None, None), dict.fromkeys(rc_bars.INPUTS))


class PlacedStrengthTests(unittest.TestCase):
    def test_one_and_two_layers_by_hand(self):
        one = rc_bars.layered_strength([(635.0, 4 * A25)], 400.0, 40.0, 400.0)
        self.assertAlmostEqual(one["strength_nmm"] / 1e6, layer(635.0, 4 * A25), places=6)
        force = 7 * A25 * 400
        block = force / (0.85 * 40 * 400)
        nominal = 5 * A25 * 400 * (635 - block / 2) + 2 * A25 * 400 * (584.6 - block / 2)
        two = rc_bars.layered_strength([(635.0, 5 * A25), (584.6, 2 * A25)], 400.0, 40.0, 400.0)
        self.assertAlmostEqual(two["nominal_nmm"] / nominal, 1.0, places=12)
        self.assertAlmostEqual(two["net_tensile_strain"], 0.0033 * (635 - block / 0.8) / (block / 0.8), places=12)
        self.assertEqual(two["reduction_factor"], 0.85)

    def test_much_steel_lowers_the_strain_and_the_reduction_factor(self):
        axis = 0.0033 * 635 / (0.0033 + 0.0035)
        steel = 0.85 * 40 * 400 * 0.8 * axis / 400
        found = rc_bars.layered_strength([(635.0, steel)], 400.0, 40.0, 400.0)
        self.assertAlmostEqual(found["net_tensile_strain"], 0.0035, places=10)
        self.assertAlmostEqual(found["reduction_factor"], 0.65 + 0.2 * (0.0035 - 0.002) / 0.003, places=7)

    def test_a_layer_that_does_not_yield_counts_with_its_strain(self):
        layers = [(200.0, 6000.0), (90.0, 3000.0)]
        found = rc_bars.layered_strength(layers, 300.0, 30.0, 500.0)
        axis = found["neutral_axis_mm"]
        stress = [min(max(0.0033 * (depth - axis) / axis * 200000, 0), 500) for depth, _ in layers]
        self.assertLess(stress[1], 500)
        self.assertAlmostEqual(sum(value * area for value, (_, area) in zip(stress, layers)) / (0.85 * 30 * 300 * 0.8 * axis), 1.0, places=9)

    def test_the_second_solver_agrees_for_many_sections(self):
        for concrete in (24.0, 40.0, 75.0):
            for rebar in (400.0, 600.0):
                for layers in ([(535.0, 900.0)], [(535.0, 4000.0), (480.0, 4000.0)], [(535.0, 12000.0), (480.0, 9000.0)]):
                    with self.subTest(concrete=concrete, rebar=rebar, layers=layers):
                        first = rc_bars.layered_strength(layers, 350.0, concrete, rebar)["strength_nmm"]
                        self.assertAlmostEqual(rc_bars.checked_strength(layers, 350.0, concrete, rebar) / first, 1.0, places=9)


class AnchorageTests(unittest.TestCase):
    def test_the_shorter_of_the_two_methods_counts(self):
        basic = D25 * 400 / sqrt(40)
        tight = rc_bars.development(D25, MATERIALS, 29.8, True, 34.0, 52.3, True)
        self.assertAlmostEqual(tight["development_mm"], 0.6 * basic * 1.3)
        self.assertAlmostEqual(tight["lap_mm"], 1.3 * 0.6 * basic * 1.3)
        self.assertEqual(tight["method"], "table")
        wide = rc_bars.development(D25, MATERIALS, 90.0, False, 150.0, 52.3, True)
        self.assertAlmostEqual(wide["development_mm"], 0.9 * basic / 2.5)
        self.assertEqual(wide["method"], "general")

    def test_missing_stirrups_or_thin_cover_lengthen_the_table_value(self):
        basic = D25 * 400 / sqrt(40)
        for clear, cover, tied, factor in ((34.0, 52.3, False, 0.9), (51.0, 52.3, False, 0.6), (51.0, 20.0, True, 0.9), (20.0, 52.3, True, 0.9)):
            with self.subTest(clear=clear, cover=cover, tied=tied):
                self.assertAlmostEqual(rc_bars.development(D25, MATERIALS, 12.7, False, clear, cover, tied)["development_mm"], factor * basic)

    def test_small_bars_the_root_limit_and_the_floor(self):
        small = rc_bars.development(15.9, {**MATERIALS, "concrete_strength_mpa": 90.0}, 80.0, False, 200.0, 60.0, True)
        length = 0.9 * 15.9 * 400 / 8.4 * 0.8 / 2.5
        self.assertLess(length, 300)
        self.assertEqual((small["development_mm"], small["lap_mm"]), (300.0, 300.0))
        strong = rc_bars.development(15.9, {**MATERIALS, "rebar_yield_mpa": 600.0}, 80.0, False, 200.0, 60.0, True)
        self.assertAlmostEqual(strong["lap_mm"], 1.3 * 0.9 * 15.9 * 600 / sqrt(40) * 0.8 / 2.5)

    def test_laps_in_compression(self):
        self.assertAlmostEqual(rc_bars.compression_lap_mm(D25, MATERIALS), 0.072 * 400 * D25)
        self.assertAlmostEqual(rc_bars.compression_lap_mm(D25, {**MATERIALS, "rebar_yield_mpa": 500.0}), (0.13 * 500 - 24) * D25)
        self.assertAlmostEqual(rc_bars.compression_lap_mm(D25, {**MATERIALS, "concrete_strength_mpa": 20.0}), 0.072 * 400 * D25 * 4 / 3)
        self.assertAlmostEqual(rc_bars.compression_lap_mm(15.9, {**MATERIALS, "concrete_strength_mpa": 90.0, "rebar_yield_mpa": 400.0}), 300.0)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class BeamArrangementTests(unittest.TestCase):
    def setUp(self):
        self.columns, self.beams = frame()
        self.groups = rc_bars.joint_groups(self.columns, self.beams)

    def arranged(self, steel=None, moments=None, rules=False, main="D25", section=None, only=None):
        block = beam_design(self.beams, steel, moments, rules, section=section)
        if only is not None:
            empty = beam_design(self.beams, {}, {}, rules, section=section)["beams"]
            block["beams"] = [row if index == only else empty[index] for index, row in enumerate(block["beams"])]
        geometry = rc_bars.beam_geometry(block["section"], MATERIALS, main, "D10")
        return rc_bars.arrange(block, self.groups, geometry, block.get(rc_beams.RULES_KEY))[0]

    def test_corners_required_area_and_cracks_set_the_bars(self):
        face = self.arranged()[0]["faces"]["midspan"]["top"]
        self.assertEqual((face["bars"], face["governed_by"], face["utilization"]), (2, rc_bars.CORNERS, 0.0))
        face = self.arranged({("midspan", "bottom"): 3 * A25 + 1})[0]["faces"]["midspan"]["bottom"]
        self.assertEqual((face["bars"], face["governed_by"], face["steel_mm2"]), (4, rc_bars.STRENGTH, 4 * A25))
        self.assertEqual(self.arranged({("midspan", "bottom"): 3 * A25})[0]["faces"]["midspan"]["bottom"]["bars"], 3)
        wide = {**SECTION, "width_mm": 900.0}
        face = self.arranged({}, {("midspan", "bottom"): 1000.0}, section=wide)[0]["faces"]["midspan"]["bottom"]
        limit = 375 * 1.05 - 2.5 * 52.3
        self.assertEqual((face["bars"], face["governed_by"]), (ceil((900 - 2 * EDGE) / limit) + 1, rc_bars.CRACK))

    def test_bars_that_must_run_on_do(self):
        found = self.arranged({("start", "top"): 14 * A25, ("midspan", "bottom"): 9 * A25}, main="D25",
                              section={**SECTION, "width_mm": 900.0}, only=0)[0]["faces"]
        self.assertEqual((found["midspan"]["top"]["bars"], found["midspan"]["top"]["governed_by"]), (3, rc_bars.CONTINUOUS))
        self.assertEqual((found["end"]["top"]["bars"], found["end"]["top"]["governed_by"]), (3, rc_bars.RUN_ON))
        self.assertEqual((found["start"]["bottom"]["bars"], found["start"]["bottom"]["governed_by"]), (3, rc_bars.QUARTER))

    def test_beams_in_line_get_equal_bars_at_their_joint(self):
        rows = self.arranged({("end", "top"): 4 * A25}, only=0)
        self.assertEqual(rows[0]["faces"]["end"]["top"]["bars"], 4)
        partner = next(index for members in self.groups if (0, "end") in members for index, _ in members if index != 0)
        self.assertEqual((rows[partner]["faces"]["start"]["top"]["bars"], rows[partner]["faces"]["start"]["top"]["governed_by"]),
                         (4, rc_bars.THROUGH))
        self.assertEqual(rows[0]["faces"]["start"]["top"]["bars"], 2)

    def test_a_second_layer_is_weaker_and_may_need_one_more_bar(self):
        moment = layer(635.0, 6 * A25 * 0.9999) * 1000
        face = self.arranged({("midspan", "bottom"): 6 * A25 * 0.9999}, {("midspan", "bottom"): moment})[0]["faces"]["midspan"]["bottom"]
        self.assertEqual((face["bars"], face["layers"], face["governed_by"]), (7, [5, 2], rc_bars.DEPTH))
        self.assertAlmostEqual(face["effective_depth_mm"], (5 * 635 + 2 * (635 - 50.4)) / 7)
        self.assertLessEqual(face["utilization"], 1.0)

    def test_the_seismic_strength_shares_hold_for_the_placed_bars(self):
        steel, wide = {("start", "top"): 20 * A25}, {**SECTION, "width_mm": 900.0}
        plain = self.arranged(steel, only=0, section=wide)[0]["faces"]
        first = plain["start"]["top"]["layers"][0]
        self.assertEqual(plain["start"]["bottom"]["bars"], 2)
        faces = self.arranged(steel, rules=True, only=0, section=wide)[0]["faces"]
        force = 20 * A25 * 400
        top = A25 * 400 * (first * 635 + (20 - first) * 584.6) - force**2 / (2 * 0.85 * 40 * 900)

        def fewest(share):
            return next(count for count in range(2, 20) if count * A25 * 400 * (635 - count * A25 * 400 / (2 * 0.85 * 40 * 900)) >= share)

        self.assertGreater(fewest(top / 3), fewest(top / 5))
        self.assertEqual((faces["start"]["bottom"]["bars"], faces["start"]["bottom"]["governed_by"]), (fewest(top / 3), rc_beams.THIRD_OF_TOP))
        self.assertEqual((faces["midspan"]["bottom"]["bars"], faces["midspan"]["bottom"]["governed_by"]), (fewest(top / 5), rc_beams.FIFTH_OF_LARGEST))

    def test_places_that_do_not_work_say_why(self):
        rows = self.arranged({("midspan", "bottom"): 11 * A25})
        self.assertEqual(rows[0]["faces"]["midspan"]["bottom"]["fails"], [rc_bars.DOES_NOT_FIT])
        rows = self.arranged({}, {("midspan", "bottom"): 5e6})
        self.assertEqual(rows[0]["faces"]["midspan"]["bottom"]["fails"], [rc_bars.TOO_WEAK])
        shallow = {"width_mm": 400.0, "depth_mm": 300.0, "effective_depth_mm": 235.0}
        rows = self.arranged({("midspan", "bottom"): 10 * A25}, {("midspan", "bottom"): 1000.0}, section=shallow)
        self.assertIn(rc_bars.TOO_MUCH_STEEL, rows[0]["faces"]["midspan"]["bottom"]["fails"])
        self.assertIsNone(self.arranged({("midspan", "bottom"): None})[0])

    def test_a_seismic_share_that_cannot_be_reached_fails(self):
        narrow = {**SECTION, "width_mm": 250.0}
        floors = rc_bars.strength_floors({(end, face): 9.0 if (end, face) == ("start", "top") else 1.0
                                          for end in rc_beams.ENDS for face in rc_beams.FACES},
                                         {"bottom_share_at_joint": 1 / 3, "share_anywhere": 0.2})
        self.assertEqual((floors["start", "bottom"], floors["end", "bottom"], floors["midspan", "top"]), (3.0, 1.8, 1.8))
        self.assertEqual(set(rc_bars.strength_floors({("start", "top"): 9.0}, None).values()), {0.0})
        self.assertGreater(rc_bars.beam_geometry(narrow, MATERIALS, "D25", "D10")["bars_per_layer"], 0)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class StirrupTests(unittest.TestCase):
    def spaced(self, shear, rules=False, main="D25", stirrup="D10", depths=(635.0, 635.0)):
        block = beam_design([0], shear=shear, rules=rules)
        faces = {end: {"top": {"effective_depth_mm": depth}, "bottom": {"effective_depth_mm": 635.0}}
                 for end, depth in zip(rc_beams.ENDS, depths)}
        return rc_bars.beam_stirrups(block["beams"][0], faces, block, rc_bars.beam_geometry(SECTION, MATERIALS, main, stirrup))

    def test_little_shear_leaves_nominal_stirrups(self):
        found = self.spaced(0.0)
        self.assertEqual((found["ends"]["spacing_mm"], found["ends"]["governed_by"], found["ends"]["limit_mm"]),
                         (300.0, rc_bars.SPACING_NOMINAL, 317.5))
        self.assertEqual(self.spaced(0.0, main="D16")["ends"]["governed_by"], rc_bars.SPACING_MAIN)
        self.assertEqual(self.spaced(0.0, main="D16")["ends"]["spacing_mm"], 250.0)

    def test_shear_sets_the_spacing_with_the_depth_of_the_placed_bars(self):
        concrete = sqrt(40) / 6 * 400
        for depths in ((635.0, 635.0), (600.0, 635.0)):
            least = min(depths)
            required = (500000 / 0.75 - concrete * least) / (400 * least) * 1000
            found = self.spaced(500000.0, depths=depths)
            self.assertAlmostEqual(found["required_mm2_per_m"], required)
            self.assertAlmostEqual(found["ends"]["limit_mm"], 2 * 71.33 * 1000 / required)
            self.assertEqual((found["ends"]["governed_by"], found["ends"]["spacing_mm"] % 25), (rc_bars.SPACING_STRENGTH, 0.0))

    def test_hoops_at_the_ends_of_an_intermediate_frame(self):
        found = self.spaced(0.0, rules=True)
        self.assertEqual((found["ends"]["limit_mm"], found["ends"]["spacing_mm"]), (635 / 4, 150.0))
        self.assertEqual((found["middle"]["limit_mm"], found["middle"]["spacing_mm"]), (317.5, 300.0))
        thin = self.spaced(0.0, rules=True, main="D16")
        self.assertEqual((thin["ends"]["limit_mm"], thin["ends"]["governed_by"]), (8 * 15.9, rc_bars.SPACING_MAIN))

    def test_a_beam_too_small_for_its_shear_is_flagged(self):
        most = 0.2 * (1 - 40 / 250) * 40 * 400 * 635 + sqrt(40) / 6 * 400 * 635
        self.assertTrue(rc_bars.stirrups_adequate(self.spaced(0.0)))
        self.assertTrue(self.spaced(0.75 * most * 0.999)["carries_shear"])
        self.assertFalse(self.spaced(0.75 * most * 1.001)["carries_shear"])
        self.assertFalse(rc_bars.stirrups_adequate(self.spaced(0.75 * most * 0.999)))
        roomy = {zone: {"spacing_mm": 200.0} for zone in rc_bars.ZONES}
        self.assertTrue(rc_bars.stirrups_adequate({**roomy, "carries_shear": True}))
        self.assertFalse(rc_bars.stirrups_adequate({**roomy, "carries_shear": False}))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ColumnArrangementTests(unittest.TestCase):
    def section(self, bars=4, width=700.0, depth=600.0):
        return column_sections.Section(width, depth, 65.0, bars, 40.0, 400.0)

    def test_the_thinnest_bar_that_covers_the_steel_is_chosen(self):
        for needed, bar, covers in ((12 * 387.0, "D22", True), (12 * 387.2, "D25", True), (12 * 957.0, "D35", False)):
            geometry, steel, _, enough = rc_bars.column_choice(self.section(), needed, None, "D10", None, 40.0)
            with self.subTest(needed=needed):
                self.assertEqual((geometry["bar"], steel, enough), (bar, 12 * rc_bars.BARS[bar][1], covers))
        geometry, _, chosen, enough = rc_bars.column_choice(self.section(), 12 * 387.2, "D22", "D10", None, 40.0)
        self.assertEqual((geometry["bar"], chosen, enough), ("D22", rc_bars.ENTERED, False))

    def test_gaps_ties_and_cover_of_the_column_bars(self):
        found = rc_bars.column_geometry(self.section(), "D25", "D10", 4, 40.0)
        self.assertAlmostEqual(found["clear_spacing_mm"]["x"], (700 - 2 * EDGE) / 3 - D25)
        self.assertAlmostEqual(found["clear_spacing_mm"]["y"], (600 - 2 * EDGE) / 3 - D25)
        self.assertEqual((found["fits"], found["laps_fit"]), (True, True))
        self.assertFalse(rc_bars.column_geometry(self.section(12, 600.0), "D25", "D10", 12, 40.0)["fits"])
        self.assertEqual([rc_bars.least_tie(*pair) for pair in (("D32", None), ("D35", None), ("D35", "D10"), ("D25", "D16"))],
                         ["D10", "D13", "D13", "D16"])

    def test_ties_hold_every_other_bar_or_every_bar_in_wide_gaps(self):
        self.assertEqual([rc_bars.supported_inner_bars(100.0, bars) for bars in (2, 3, 4, 5, 6)], [0, 0, 1, 1, 2])
        self.assertEqual([rc_bars.supported_inner_bars(150.0, bars) for bars in (2, 3, 4)], [0, 1, 2])

    def ties(self, frame_rules=False, weaker=False, shear=0.0, bars=4):
        section = self.section(bars)
        geometry = rc_bars.column_geometry(section, "D25", "D10", bars, 40.0)
        system = rc_beams.INTERMEDIATE if frame_rules else None
        design = {"shear": {axis: {"ties_mm2_per_m": shear if axis == "x" else 0.0, "spacing_limit_mm": None} for axis in "xy"}}
        return rc_bars.column_ties(design, geometry, rc_columns.tie_rules(section, [3.3], system),
                                   rc_joints.hoop_rules(MODEL, MATERIALS, system), bars, weaker, {"x": 571.7, "y": 480.0})

    def test_tie_spacing_of_an_ordinary_and_an_intermediate_frame(self):
        plain = self.ties()
        self.assertEqual(plain["legs"], {"x": 3, "y": 4})
        self.assertEqual((plain["ends"], plain["middle"]["limit_mm"], plain["middle"]["spacing_mm"]), (plain["middle"], 300.0, 300.0))
        seismic = self.ties(True)
        self.assertEqual((seismic["ends"]["limit_mm"], seismic["ends"]["spacing_mm"]), (8 * D25, 200.0))
        self.assertEqual((seismic["middle"]["limit_mm"], seismic["middle"]["spacing_mm"]), (240.0, 225.0))
        self.assertEqual(seismic["joint"]["spacing_mm"], 200.0)
        self.assertAlmostEqual(self.ties(shear=2000.0)["middle"]["limit_mm"], 3 * 71.33 * 1000 / 2000)

    def test_a_narrow_column_keeps_its_hoops_at_half_its_width(self):
        section = self.section(3, 350.0, 350.0)
        rules = rc_columns.tie_rules(section, [3.3], rc_beams.INTERMEDIATE)
        hoops = rc_joints.hoop_rules({**MODEL, "column_width_x_m": 0.35, "column_depth_y_m": 0.35}, MATERIALS, rc_beams.INTERMEDIATE)
        design = {"shear": {axis: {"ties_mm2_per_m": 0.0, "spacing_limit_mm": None} for axis in "xy"}}
        found = rc_bars.column_ties(design, rc_bars.column_geometry(section, "D25", "D10", 3, 40.0), rules, hoops, 3, False,
                                    {"x": 400.0, "y": 400.0})
        self.assertEqual((found["ends"]["limit_mm"], found["ends"]["governed_by"]), (175.0, rc_bars.SPACING_WIDTH))

    def test_columns_weaker_than_the_beams_get_a_crosstie(self):
        self.assertEqual(self.ties(True, True, bars=3)["legs"], {"x": 3, "y": 3})
        self.assertEqual(self.ties(True, False, bars=3)["legs"], {"x": 3, "y": 3})
        self.assertEqual(self.ties(True, False, bars=2)["legs"], {"x": 2, "y": 2})


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedLayoutTests(unittest.TestCase):
    def rebuilt(self, name, choices=None, change=None):
        record = RECORDS[name] if change is None else change(json.loads(json.dumps(RECORDS[name])))
        members, axial, shaken = members_of(record), None, None
        if SEISMIC_KEY in record:
            cases, lateral = seismic_design.column_forces(record)
            combos = load_combinations.factors(record[SEISMIC_KEY][load_combinations.DESIGN_KEY]["live_load_factor"])
            axial, shaken = rc_columns.axial_range(cases, combos, lateral), record[SEISMIC_KEY]["directions"]
        return record, members, rc_bars.design(members["columns"], members["beams"], record["model"], record[rc_beams.KEY],
                                               record[JOINTS_KEY], heights_of(record), record.get(rc_columns.KEY), axial, shaken, choices)

    def test_bundled_records_state_the_check_of_the_arrangement(self):
        for name, record in RECORDS.items():
            with self.subTest(record=name):
                self.assertEqual(list(record["checks"])[-2], CHECK)
                self.assertTrue(record["checks"][CHECK] and record["verified"])
                self.assertEqual((record["errors"][ERROR], record["tolerances"][ERROR]), (record[KEY]["strength_relative"], STRENGTH_LIMIT))
                self.assertTrue(record[KEY]["adequate"])

    def test_a_layout_without_the_span_keeps_to_the_design_sections(self):
        _, _, found = self.rebuilt("response spectrum")
        self.assertNotIn("cutoffs", found["beams"])
        self.assertTrue(found["adequate"])

    def test_every_recorded_beam_carries_its_moments_by_hand(self):
        for name, record in RECORDS.items():
            seismic = SEISMIC_KEY in record
            for design, row in zip(record[rc_beams.KEY]["beams"], record[KEY]["beams"]["beams"], strict=True):
                nominal = {}
                for place in rc_beams.LOCATIONS:
                    for face in rc_beams.FACES:
                        entry, asked = row["faces"][place][face], design["flexure"][place][face]
                        layers = entry["layers"] + [0] * (2 - len(entry["layers"]))
                        self.assertTrue(layers[1] <= layers[0] <= 5 and layers[0] * (D25 + 100 / 3) - 100 / 3 <= REACH + D25)
                        force = sum(layers) * A25 * 400
                        nominal[place, face] = A25 * 400 * (layers[0] * 635 + layers[1] * 584.6) - force**2 / (2 * 0.85 * 40 * 400)
                        self.assertAlmostEqual(entry["strength_nm"] * 1000 / (0.85 * nominal[place, face]), 1.0, places=9)
                        self.assertGreaterEqual(0.85 * nominal[place, face] / 1000, asked["design_moment_nm"] * (1 - 1e-9))
                        self.assertGreaterEqual(entry["steel_mm2"], asked["steel_mm2"] * (1 - 1e-9))
                if seismic:
                    largest = max(nominal[end, face] for end in rc_beams.ENDS for face in rc_beams.FACES)
                    self.assertGreaterEqual(min(nominal.values()), largest / 5 * (1 - 1e-9), name)
                    for end in rc_beams.ENDS:
                        self.assertGreaterEqual(nominal[end, "bottom"], nominal[end, "top"] / 3 * (1 - 1e-9))

    def test_entered_sizes_are_kept_and_thick_bars_that_do_not_hook_fail(self):
        _, _, found = self.rebuilt("response spectrum", {"beam_bar": "D22", "column_bar": "D29", "tie_bar": "D13"})
        self.assertEqual((found["beams"]["bar"], found["beams"]["chosen_by"], found["beams"]["stirrup"]), ("D22", rc_bars.ENTERED, "D13"))
        self.assertEqual({(row["bar"], row["tie"]) for row in found["columns"]["stories"]}, {("D29", "D13")})
        record, _, found = self.rebuilt("response spectrum", {"beam_bar": "D35"})
        self.assertEqual(record[JOINTS_KEY]["hooks"]["x"]["largest_bar"], "D25")
        self.assertEqual((found["beams"]["hook_fits"], found["adequate"]), (False, False))
        _, _, found = self.rebuilt("response spectrum", {"column_bar": "D16"})
        self.assertEqual((found["columns"]["counts"]["steel_short"], found["columns"]["adequate"], found["adequate"]), (90, False, False))
        self.assertLess(found["strength_relative"], STRENGTH_LIMIT)

    def test_a_column_overloaded_by_its_axial_force_keeps_the_check_sound(self):
        def pressed(record):
            for row in record[rc_columns.KEY]["columns"]:
                row["flexure"]["axial_n"] = 9e7
            return record

        _, _, found = self.rebuilt("wind", None, pressed)
        self.assertGreater(found["columns"]["columns"][0]["utilization"], 1.0)
        self.assertFalse(found["columns"]["adequate"])
        self.assertLess(found["strength_relative"], STRENGTH_LIMIT)

    def test_a_story_takes_the_bars_of_its_hardest_worked_column(self):
        def heavier(record):
            record[rc_columns.KEY]["columns"][4]["flexure"]["steel_mm2"] = 12 * 700.0
            return record

        _, _, found = self.rebuilt("wind", None, heavier)
        self.assertEqual([row["bar"] for row in found["columns"]["stories"][:2]], ["D32", "D25"])
        self.assertTrue(found["columns"]["adequate"])

    def test_joints_overloaded_by_the_placed_bars_fail_the_arrangement(self):
        def narrower(record):
            record["model"].update(column_width_x_m=0.45, column_depth_y_m=0.45)
            record.pop(rc_columns.KEY)
            return record

        _, _, found = self.rebuilt("record suite", None, narrower)
        self.assertGreater(found["joints"]["counts"]["inadequate"], 0)
        self.assertEqual((found["beams"]["adequate"], found["adequate"]), (True, False))

    def test_a_second_layer_shortens_the_lever_in_the_joint(self):
        block = {**SECTION}
        rows = [{"flexure": {"end": {"top": {"effective_depth_mm": 620.0}, "bottom": {}}}},
                {"flexure": {"start": {"top": {"effective_depth_mm": 610.0}, "bottom": {}}}}]
        found = rc_joints.beam_sections(rows, [(0, 1), (1, 0)], block)
        self.assertEqual((found["top"]["effective_depth_mm"], found["bottom"]["effective_depth_mm"]), (610.0, 635.0))

    def test_the_joint_check_stays_sound_with_more_steel_than_the_beam_can_use(self):
        section = {"width_mm": 600.0, "depth_mm": 400.0, "effective_depth_mm": 330.0}
        materials = {**MATERIALS, "concrete_strength_mpa": 18.0, "rebar_yield_mpa": 600.0}
        for count in (1, 2):
            self.assertLess(rc_joints.shear_check({"top": 15000.0, "bottom": 9000.0}, count, 4.0, 1.0, section, materials, 750.0)[1], 1e-9)

    def test_an_unknown_beam_stays_without_bars(self):
        def unknown(record):
            record[rc_beams.KEY]["beams"][0]["flexure"]["start"]["top"]["steel_mm2"] = None
            return record

        record, members, found = self.rebuilt("wind", None, unknown)
        self.assertIsNone(found["beams"]["beams"][0])
        self.assertEqual((found["beams"]["counts"]["not_arranged"], found["adequate"]), (1, False))
        self.assertGreater(found["joints"]["counts"][rc_joints.NO_BEAM_STEEL], 0)
        lines = list(csv.DictReader(StringIO(rc_bars.beam_csv(members["beams"], record[rc_beams.KEY], found))))
        self.assertEqual((lines[0]["item"], lines[0]["adequate"], len(lines)), ("not_arranged", "no", 1 + 119 * 8))

    def test_joints_are_checked_again_with_the_placed_bars(self):
        record = RECORDS["response spectrum"]
        for before, after in zip(record[JOINTS_KEY]["joints"], record[KEY]["joints"]["joints"], strict=True):
            for axis in rc_joints.AXES:
                self.assertGreaterEqual(after[axis]["top_steel_mm2"], before[axis]["top_steel_mm2"])
                self.assertAlmostEqual(after[axis]["top_steel_mm2"] / A25 % 1, 0.0, places=9)
                self.assertEqual(after[axis]["strength_n"], before[axis]["strength_n"])
        roof = record[KEY]["joints"]["joints"][-1]["x"]
        self.assertAlmostEqual(roof["shear_n"], max(roof["top_steel_mm2"], roof["bottom_steel_mm2"]) * 500, places=3)

    def test_tables_hold_the_values_of_the_record(self):
        for name, record in RECORDS.items():
            members, block = members_of(record), record[KEY]
            lines = list(csv.DictReader(StringIO(rc_bars.beam_csv(members["beams"], record[rc_beams.KEY], block))))
            self.assertEqual(len(lines), 8 * len(members["beams"]), name)
            entry, line = block["beams"]["beams"][0]["faces"]["start"]["top"], next(row for row in lines if row["face"] == "top")
            self.assertEqual((line["bar"], int(line["bars"]), line["location"], line["face"]), ("D25", entry["bars"], "start", "top"))
            self.assertAlmostEqual(float(line["placed"]), entry["bars"] * A25)
            self.assertAlmostEqual(float(line["clear_spacing_mm"]), REACH / (entry["layers"][0] - 1) - D25)
            self.assertAlmostEqual(float(line["design_moment_nm"]) / float(line["design_strength_nm"]), float(line["utilization"]))
            spacing = block["beams"]["beams"][0]["stirrups"]["ends"]["spacing_mm"]
            self.assertEqual(float(lines[6]["spacing_mm"]), spacing)
            self.assertAlmostEqual(float(lines[6]["placed"]), 2 * 71.33 * 1000 / spacing)
            columns = list(csv.DictReader(StringIO(rc_bars.column_csv(members["columns"], record[rc_columns.KEY], block))))
            self.assertEqual((len(columns), columns[0]["bars"], columns[0]["adequate"]), (len(members["columns"]), "12", "yes"))
            self.assertAlmostEqual(float(columns[0]["placed_mm2"]), 12 * rc_bars.BARS[columns[0]["bar"]][1])

    def test_a_design_without_columns_places_the_beams_only(self):
        def bare(record):
            record.pop(rc_columns.KEY)
            return record

        _, _, found = self.rebuilt("record suite", None, bare)
        self.assertNotIn("columns", found)
        self.assertTrue(found["adequate"])


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class LayoutCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(list(options))
        return code, output.getvalue(), messages.getvalue()

    def test_commands_write_the_bars(self):
        wind = ("analyze-frame", "--live-load", "2.5", "--roof-live-load", "1", "--wind-load-multiplier", "2", *OPTIONS)
        code, output, _ = self.run_command(*wind, "--beam-bar", "D22", "--tie-bar", "D13", "--format", "beam-bars-csv")
        lines = list(csv.DictReader(StringIO(output)))
        self.assertEqual((code, len(lines), {line["bar"] for line in lines}), (0, 960, {"D22", "D13"}))
        spectrum = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i",
                    "--live-load", "2.5", "--roof-live-load", "1", *OPTIONS, "--column-bars", "4")
        code, output, _ = self.run_command(*spectrum, "--format", "column-bars-csv")
        self.assertEqual((code, output.splitlines()[0]), (0, rc_bars.column_csv(
            *(RECORDS["response spectrum"][key] if key != member_forces.KEY else RECORDS["response spectrum"][key]["columns"]
              for key in (member_forces.KEY, rc_columns.KEY, KEY))).splitlines()[0]))

    def test_commands_refuse_bars_without_their_design(self):
        spectrum = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i",
                    "--live-load", "2.5")
        for options, message in ((("analyze-frame", "--beam-bar", "D25"), "Bar sizes belong"),
                                 ((*spectrum, "--format", "beam-bars-csv"), "requires"),
                                 ((*spectrum, *OPTIONS, "--column-bar", "D25"), "column bars belongs"),
                                 ((*spectrum, *OPTIONS, "--format", "column-bars-csv"), "requires --column-bars")):
            with self.subTest(options=options):
                code, output, errors = self.run_command(*options)
                self.assertEqual((code, output), (1, ""))
                self.assertIn(message, errors)


if __name__ == "__main__":
    unittest.main()
