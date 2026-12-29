import json
import unittest

from windforma import building_checks, workspace_seismic_design
from windforma.seismic_design import BUILDING_KEY, KEY as DESIGN_KEY
from windforma.time_history import read_building
from windforma.workspace_example import SPECTRUM_RECORD, SUITE_DESIGN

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
        for extra, light in ((0.0, ["L01"]), (0.99 * slab, ["L01"]), (1.01 * slab, [])):
            found = building_checks.check_floor_weights(building, [4.0, 4.0], [own[0] + extra, 150000.0], names)
            self.assertEqual(found["too_light"], light)

    def test_modulus_belongs_to_the_material(self):
        code = 8500 * 31 ** (1 / 3) * 1e6
        for share, met in ((0.89, False), (0.91, True), (1.0, True), (1.09, True), (1.11, False), (1.49, False)):
            self.assertEqual(building_checks.check_modulus(share * code, 27.0)["met"], met, share)
        with self.assertRaisesRegex(ValueError, "far above the 26.7 GPa of concrete with f_ck 27 MPa"):
            building_checks.check_modulus(1.51 * code, 27.0)
        self.assertIsNone(building_checks.check_modulus(30e9, None))
        with self.assertRaisesRegex(ValueError, "choose a steel system"):
            building_checks.check_modulus(205e9, None)
        building_checks.check_steel_modulus(205e9)
        for young in (30e9, 300e9):
            with self.assertRaisesRegex(ValueError, "not that of steel"):
                building_checks.check_steel_modulus(young)


@unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
class AnalysisTests(unittest.TestCase):
    def analyse(self, design=SUITE_DESIGN, materials=MATERIALS, **changes):
        from windforma.spectrum_analysis import analyze_response_spectrum

        loads = None if materials is None else OFFICE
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


class RecordTests(unittest.TestCase):
    def test_bundled_building_is_what_it_says(self):
        report = json.loads(SPECTRUM_RECORD.read_bytes())
        found = report[BUILDING_KEY]
        self.assertAlmostEqual(found["concrete_modulus"]["ratio"], 30000 / (8500 * 44 ** (1 / 3)), places=12)
        self.assertEqual(found["floor_weight"]["too_light"], [])


if __name__ == "__main__":
    unittest.main()
