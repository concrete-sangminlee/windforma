import json
import unittest

from windforma import building_checks, floor_weight, workspace_frame, workspace_seismic_design, workspace_time_history
from windforma.seismic_design import BUILDING_KEY, KEY as DESIGN_KEY
from windforma.time_history import read_building
from windforma.workspace_example import FRAME_RECORD, SPECTRUM_RECORD, SUITE_DESIGN

from test_rc_columns import HAS_OPENSEES
from test_time_history import model


SPECTRUM = {"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5.0}
OFFICE = {"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
MATERIALS = {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 400.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 65.0}
FRAME = {"story_heights_m": [4.0, 4.0], "column_lines_x_m": [0.0, 6.0, 12.0], "column_lines_y_m": [0.0, 6.5, 13.0], "column_width_x_m": 0.7,
         "column_depth_y_m": 0.7, "beam_width_m": 0.4, "beam_depth_m": 0.7, "youngs_modulus_pa": 26.7e9, "modes": 6,
         "record_scale": {"x": 1.0, "y": 1.0}, "story_mass_kg": [150000.0, 120000.0], "p_delta_gravity_factor": 1.0}


class EntryTests(unittest.TestCase):
    def test_a_slip_of_units_is_named(self):
        for change, message in (
                ({"column_width_x_m": 700.0}, r"Column width along X 700 m is outside 0\.1 m to 5 m\. Did you enter millimetres\? That would be 0\.7 m\."),
                ({"beam_depth_m": 70.0}, r"Beam depth 70 m .* Did you enter centimetres\? That would be 0\.7 m\."),
                ({"story_heights_m": [4000.0, 4.0]}, r"Story height 4000 m .* That would be 4 m"),
                ({"youngs_modulus_pa": 30000e9}, r"Young's modulus 30000 GPa is outside 1 GPa to 400 GPa\. Did you enter MPa typed as GPa\?"),
                ({"youngs_modulus_pa": 5e8}, r"Young's modulus 0\.5 GPa is outside"),
                ({"column_width_x_m": 4.9, "column_lines_x_m": [0.0, 4.0, 12.0]}, "narrowest bay there is only 4 m wide"),
                ({"story_mass_kg": [150000.0, 1.2e8]}, r"Floor L02 would weigh 7,544 kN/m² over its 156 m²"),
                ({"story_mass_kg": [150.0, 120000.0]}, r"Floor L01 would weigh 0\.009429 kN/m²")):
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                read_building(model(**{**FRAME, **change}))
        read_building(model(**FRAME))

    def test_beams_and_columns_are_weighed_by_hand(self):
        found = building_checks.frame_masses_kg(json.loads(model(**FRAME)), [4.0, 4.0])
        beams = 0.4 * 0.7 * (3 * (2 * 5.3) + 3 * (2 * 5.8))
        columns = 9 * 0.49 * 4.0
        self.assertAlmostEqual(found[0], 2300.0 * (beams + columns))
        self.assertAlmostEqual(found[1], 2300.0 * (beams + columns / 2))

    def test_floor_lighter_than_its_frame_is_refused_and_a_thin_one_is_named(self):
        building = json.loads(model(**FRAME))
        own = building_checks.frame_masses_kg(building, [4.0, 4.0])
        names = ["L01", "L02"]
        with self.assertRaisesRegex(ValueError, "Floor L01 has a mass of 22.0 t, but its own concrete beams and columns already weigh 83"):
            building_checks.check_floor_weights(building, [4.0, 4.0], [22000.0, 150000.0], names)
        slab = 2300.0 * 0.09 * 156.0
        under = building_checks.frame_masses_kg(building, [4.0, 4.0], slab=0.09)[0]
        self.assertAlmostEqual(own[0] - under, 2300.0 * 0.4 * 0.09 * (3 * (2 * 5.3) + 3 * (2 * 5.8)))
        for mass, light in ((own[0], ["L01"]), (under + 0.99 * slab, ["L01"]), (under + 1.01 * slab, [])):
            found = building_checks.check_floor_weights(building, [4.0, 4.0], [mass, 150000.0], names)
            self.assertEqual((found["too_light"], found["too_heavy"]), (light, []))
        self.assertEqual(building_checks.check_floor_weights(building, [4.0, 4.0], [200000.0, 3010.0 * 156], names)["too_heavy"], ["L02"])

    def test_a_flat_plate_drawn_as_wide_beams_weighs_enough(self):
        plate = json.loads(model(**{**FRAME, "column_lines_x_m": [0.0, 8.0, 16.0], "column_lines_y_m": [0.0, 8.0, 16.0], "beam_width_m": 4.0,
                                    "beam_depth_m": 0.25, "column_width_x_m": 0.6, "column_depth_y_m": 0.6}))
        layers = {"slab_mm": 250.0, "finishes_kn_m2": 0.0, "roof_finishes_kn_m2": 0.0, "partitions_kn_m2": 0.0, "facade_kn_m2": 0.0}
        found = building_checks.check_floor_weights(plate, [4.0, 4.0], floor_weight.masses_kg(plate, layers), ["L01", "L02"])
        self.assertEqual(found["too_light"], [])
        self.assertLess(found["frame_mass_kg"][0], 2300.0 * 0.25 * 16.6 ** 2)

    def test_bays_in_another_unit_are_refused(self):
        for lines, message in (([0.0, 6000.0, 12000.0], r"Bay width along X 6000 m is outside 1 m to 40 m. Did you enter millimetres\? That would be 6 m"),
                               ([0.0, 600.0, 1200.0], "Did you enter centimetres")):
            with self.subTest(lines), self.assertRaisesRegex(ValueError, message):
                read_building(model(**{**FRAME, "column_lines_x_m": lines, "story_mass_kg": [1.5e8, 1.5e8]}))

    def test_modulus_belongs_to_the_material(self):
        code = 8500 * 31 ** (1 / 3) * 1e6
        for share, met in ((0.89, False), (0.91, True), (1.0, True), (1.09, True), (1.11, False), (1.49, False)):
            self.assertEqual(building_checks.check_modulus(share * code, 27.0)["met"], met, share)
        with self.assertRaisesRegex(ValueError, "far above the 26.7 GPa of concrete with f_ck 27 MPa"):
            building_checks.check_modulus(1.51 * code, 27.0)
        for young, met in ((21.9e9, False), (22.1e9, True), (30e9, True), (32.9e9, True), (33.1e9, False)):
            self.assertEqual(building_checks.check_modulus(young, None), {"young_pa": young, "code_pa": None, "ratio": None, "met": met})
        for young in (45.1e9, 205e9):
            with self.assertRaisesRegex(ValueError, "choose a steel system"):
                building_checks.check_modulus(young, None)
        building_checks.check_steel_modulus(205e9)
        for young in (30e9, 300e9):
            with self.assertRaisesRegex(ValueError, "not that of steel"):
                building_checks.check_steel_modulus(young)


@unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
class AnalysisTests(unittest.TestCase):
    def analyse(self, design=SUITE_DESIGN, materials=MATERIALS, gravity=None, **changes):
        from windforma.spectrum_analysis import analyze_response_spectrum

        loads = gravity if gravity or materials is None else OFFICE
        return analyze_response_spectrum(model(**{**FRAME, **changes}), SPECTRUM, design=design, gravity_loads=loads, beam_materials=materials)

    def rows(self, report):
        return {row["key"]: row for row in report[DESIGN_KEY]["conditions"]}

    def test_design_refuses_what_cannot_be_the_building(self):
        with self.assertRaisesRegex(ValueError, "already weigh"):
            self.analyse(story_mass_kg=[80000.0, 120000.0])
        with self.assertRaisesRegex(ValueError, "already weigh"):
            self.analyse(materials=None, story_mass_kg=[80000.0, 120000.0])
        with self.assertRaisesRegex(ValueError, "far above"):
            self.analyse(youngs_modulus_pa=60e9)
        steel = {"system": "steel_special_moment_frame", "seismic_class": "i"}
        with self.assertRaisesRegex(ValueError, "not that of steel"):
            self.analyse(design=steel, materials=None)
        self.analyse(design=None, materials=None, story_mass_kg=[80000.0, 120000.0])

    def test_doubtful_entries_stay_open(self):
        report = self.analyse()
        self.assertTrue(report[BUILDING_KEY]["concrete_modulus"]["met"])
        rows = self.rows(report)
        self.assertEqual((rows["concrete_modulus"]["met"], rows["floor_weight"]["met"]), (True, True))
        self.assertEqual(workspace_seismic_design.drift_state(report[DESIGN_KEY]), "within")
        doubtful = self.analyse(youngs_modulus_pa=20e9, story_mass_kg=[100000.0, 120000.0])
        rows = self.rows(doubtful)
        self.assertEqual((rows["concrete_modulus"]["met"], rows["floor_weight"]["met"], rows["floor_weight"]["stories"]), (False, False, ["L01"]))
        text = workspace_seismic_design.condition_grid(doubtful[DESIGN_KEY])
        self.assertIn("Young's modulus is 20 GPa; KDS 14 20 10, Eq. (4.3-2) gives 26.7 GPa", text)
        self.assertIn("L01: the mass entered is less than that of the beams", text)
        self.assertNotIn("Within the KDS allowable drift", workspace_seismic_design.design_banner(doubtful))

    def test_the_modulus_is_checked_without_a_concrete_strength(self):
        for young in (61e9, 205e9):
            with self.assertRaisesRegex(ValueError, "far above that of concrete"):
                self.analyse(materials=None, youngs_modulus_pa=young)
        for young, met in ((12e9, False), (26.7e9, True), (39e9, False)):
            report = self.analyse(materials=None, youngs_modulus_pa=young)
            self.assertEqual(self.rows(report)["concrete_modulus"]["met"], met)
            text = workspace_seismic_design.condition_grid(report[DESIGN_KEY])
            self.assertIn("No concrete strength was entered" if met else "Enter the concrete strength to have the value checked", text)

    def test_stability_stays_open_without_a_live_load(self):
        report = self.analyse(materials=None)
        row = self.rows(report)["second_order"]
        self.assertEqual((row["met"], row["weight_acts"], row["live_load_acts"]), (False, True, False))
        self.assertIn("counts the weight of the building only", workspace_seismic_design.condition_grid(report[DESIGN_KEY]))
        self.assertNotIn("Within the KDS allowable drift", workspace_seismic_design.design_banner(report))
        none = self.analyse(gravity={**OFFICE, "live_load_kn_m2": 0.0, "roof_live_load_kn_m2": 0.0}, materials=None)
        self.assertTrue(self.rows(none)["second_order"]["met"])

    def test_floors_of_extreme_weight_are_named(self):
        heavy = self.analyse(materials=None, story_mass_kg=[150000.0, 1500000.0])
        self.assertEqual(self.rows(heavy)["floor_weight"]["heavy"], ["L02"])
        self.assertIn("L02: more than 29 kN/m²", workspace_seismic_design.condition_grid(heavy[DESIGN_KEY]))


class RecordTests(unittest.TestCase):
    def test_the_wind_frame_page_names_doubtful_entries(self):
        report = json.loads(FRAME_RECORD.read_bytes())
        self.assertEqual(workspace_frame.building_notice(report), "")
        report["building_checks"] = {"concrete_modulus": building_checks.check_modulus(44e9, 40.0),
                                     "floor_weight": {"too_light": ["L03"], "too_heavy": []}}
        text = workspace_frame.building_notice(report)
        self.assertIn("Young's modulus is 44 GPa; KDS 14 20 10, Eq. (4.3-2) gives 30.0 GPa", text)
        self.assertIn("L03: the mass entered is less than that of the beams", text)
        report["drift_check"] = {**json.loads(SPECTRUM_RECORD.read_bytes())["drift_check"], "exceeded_count": 0, "limit_pct": 0.2, "governing_index": 0,
                                 "intervals": [{"id": "L01", "axis": "x", "utilization_pct": 60.0, "signed_peak_pct": 0.12, "time_s": 1.0}]}
        for multiplier, state, label in ((1.5, "within", "Every story is within the limit"), (2.0, "review", "Within the limit under the CFD loads only")):
            report["load_combinations"]["wind_load_multiplier"] = multiplier
            self.assertIn(f'<span class="status {state}">{label}</span>', workspace_frame.drift_banner(report))

    def test_the_gravity_section_judges_the_frame_with_cracks(self):
        report = json.loads(SPECTRUM_RECORD.read_bytes())
        stability = report[DESIGN_KEY]["stability"]
        section = workspace_time_history.gravity_section(report)
        for expected in (f'θ = {stability["largest"]["value"]:.3f}', "with cracked sections", '<span class="status within">θ is at most 0.10</span>',
                         f'<td>{report["cracked_sections"]["p_delta"]["stories"][0]["stability_coefficient"]["x"]:.4f}</td>'):
            self.assertIn(expected, section)
        stability["largest"]["value"] = 1.01 * stability["limit"]
        self.assertIn('<span class="status exceeded">θ is above its limit</span>', workspace_time_history.gravity_section(report))
        stability["largest"]["value"] = 0.05
        next(row for row in report[DESIGN_KEY]["conditions"] if row["key"] == "second_order")["met"] = False
        self.assertIn('<span class="status review">θ is not complete</span>', workspace_time_history.gravity_section(report))
        del report[DESIGN_KEY]
        self.assertNotIn("with cracked sections", workspace_time_history.gravity_section(report))

    def test_results_from_before_the_checks_never_read_as_a_pass(self):
        report = json.loads(SPECTRUM_RECORD.read_bytes())
        self.assertEqual(workspace_seismic_design.open_conditions(report[DESIGN_KEY]), 0)
        report[DESIGN_KEY]["conditions"] = [row for row in report[DESIGN_KEY]["conditions"] if row["key"] in (
            "modal_mass", "combination", "spectrum_level", "long_period", "accidental_torsion", "second_order")]
        self.assertEqual(workspace_seismic_design.open_conditions(report[DESIGN_KEY]), 1)
        self.assertEqual(workspace_seismic_design.drift_state(report[DESIGN_KEY]), "review")
        self.assertNotIn("Within the KDS allowable drift", workspace_seismic_design.design_banner(report))
        self.assertIn("Older calculation · open", workspace_seismic_design.condition_grid(report[DESIGN_KEY]))

    def test_bundled_building_is_what_it_says(self):
        report = json.loads(SPECTRUM_RECORD.read_bytes())
        found = report[BUILDING_KEY]
        self.assertAlmostEqual(found["concrete_modulus"]["ratio"], 30000 / (8500 * 44 ** (1 / 3)), places=12)
        self.assertEqual(found["floor_weight"]["too_light"], [])


if __name__ == "__main__":
    unittest.main()
