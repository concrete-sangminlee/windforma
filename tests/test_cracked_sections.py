import json
from math import pi, sqrt
import unittest

from windforma import cracked_sections, load_combinations, workspace_seismic_design, workspace_time_history
from windforma.cracked_sections import KEY
from windforma.load_combinations import DEAD
from windforma.seismic_design import KEY as DESIGN_KEY
from windforma.time_history import building_frame, read_building
from windforma.workspace_example import SPECTRUM_RECORD, SUITE_RECORD

from test_rc_bars import LayoutCommandTests
from test_record_suite import TARGET, pairs
from test_rc_columns import HAS_OPENSEES
from test_time_history import model


GRAVITY = 9.80665
HEIGHT, SPAN, DEPTH, COLUMN, BEAM = 4.0, 6.0, 5.0, 0.5, (0.3, 0.6)
MASS, YOUNG = 60000.0, 30e9
PORTAL = {"story_heights_m": [HEIGHT], "story_mass_kg": [MASS], "modes": 3, "column_lines_x_m": [0.0, SPAN], "column_lines_y_m": [0.0, DEPTH],
          "column_width_x_m": COLUMN, "column_depth_y_m": COLUMN, "beam_width_m": BEAM[0], "beam_depth_m": BEAM[1], "youngs_modulus_pa": YOUNG,
          "record_scale": {"x": 1.0, "y": 1.0}}
CHOICE = {"system": "rc_intermediate_moment_frame", "seismic_class": "ii"}
STRONG = {"sds_g": 0.5, "sd1_g": 0.05, "long_period_s": 5.0}
OFFICE = {"live_load_kn_m2": 4.0, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
RESPONSE = json.loads(SPECTRUM_RECORD.read_bytes())
SUITE = json.loads(SUITE_RECORD.read_bytes())


def portal_stiffness(column_share, beam_share, span=SPAN):
    column = column_share * COLUMN**4 / 12
    ratio = beam_share * BEAM[0] * BEAM[1]**3 / 12 * HEIGHT / (column * span)
    return 2 * 24 * YOUNG * column / HEIGHT**3 * (1 + 6 * ratio) / (4 + 6 * ratio)


class SectionTests(unittest.TestCase):
    def test_only_the_bending_stiffness_shrinks(self):
        frame = building_frame(read_building(model(**PORTAL)))[0]
        softer = cracked_sections.cracked(frame)
        for kind, share in (("column", 0.7), ("beam", 0.35)):
            for key, value in frame.sections[kind].items():
                self.assertEqual(softer.sections[kind][key], value * (share if key.startswith("inertia") else 1.0), (kind, key))
        self.assertEqual(frame.sections["column"]["inertia_for_x_sway_m4"], COLUMN**4 / 12)


@unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
class PortalTests(unittest.TestCase):
    def analyse(self, gravity=None, choice=CHOICE, **changes):
        from windforma.spectrum_analysis import analyze_response_spectrum

        return analyze_response_spectrum(model(**{**PORTAL, **changes}), STRONG, design=choice, gravity_loads=gravity)

    def test_drift_of_a_portal_with_cracked_sections_by_hand(self):
        report = self.analyse()
        self.assertTrue(report["verified"], report["checks"])
        self.assertTrue(report["checks"]["cracked_frame"])
        for axis, span in (("x", SPAN), ("y", DEPTH)):
            whole, softer = (2 * pi * sqrt(MASS / portal_stiffness(*shares, span)) for shares in ((1.0, 1.0), (0.7, 0.35)))
            self.assertAlmostEqual(report["directions"][axis]["fundamental_period_s"] / whole, 1.0, delta=0.005)
            self.assertAlmostEqual(report[KEY]["fundamental_period_s"][axis] / softer, 1.0, delta=0.005)
            self.assertGreater(softer, 1.25 * whole)
            sway = 0.05 * GRAVITY * softer / (4 * pi**2) / HEIGHT
            drift = report[KEY]["levels"][0]["drift_ratio"][axis]
            self.assertAlmostEqual(drift["combined_modes"] / sway, 1.0, delta=0.005)
            design = report[DESIGN_KEY]["levels"][0]
            self.assertAlmostEqual(design["design_drift_ratio"][axis], drift["value"] * 4.5 / 5, places=15)
            self.assertAlmostEqual(design["design_displacement_m"][axis] / (sway * HEIGHT * 4.5 / 5), 1.0, delta=0.005)
        self.assertGreater(report[DESIGN_KEY]["drift"]["governing"]["design_drift_ratio"], 1.25 * report[DESIGN_KEY][KEY]["uncracked"])

    def test_steel_frame_keeps_its_sections_and_an_open_condition(self):
        report = self.analyse(choice={"system": "steel_ordinary_moment_frame", "seismic_class": "ii"}, youngs_modulus_pa=205e9)
        self.assertNotIn(KEY, report)
        rows = {row["key"]: row["met"] for row in report[DESIGN_KEY]["conditions"]}
        self.assertEqual((rows["solid_sections"], rows["panel_zones"], KEY in rows), (False, False, False))
        banner = workspace_seismic_design.design_banner(report)
        self.assertIn('<span class="status review">Not a design check yet: 3 conditions of KDS open</span>', banner)
        self.assertNotIn("Within", banner)

    def test_stability_counts_the_whole_vertical_load_and_the_cracked_sway(self):
        floor = {"p_delta_gravity_factor": 1.0, "story_heights_m": [HEIGHT, HEIGHT], "story_mass_kg": [MASS, MASS], "modes": 6}
        plain, loaded = (self.analyse(gravity=gravity, **floor) for gravity in (None, OFFICE))
        area = SPAN * DEPTH
        own = 2 * MASS * GRAVITY
        self.assertAlmostEqual(plain["p_delta"]["total_load_n"], own, places=3)
        self.assertAlmostEqual(loaded["p_delta"]["total_load_n"], own + area * (4000.0 + 1000.0), places=3)
        self.assertEqual((plain["p_delta"]["includes_live_load"], loaded["p_delta"]["includes_live_load"]), (False, True))
        share = (own + area * 5000.0) / own
        for axis in "xy":
            first, second = (report[DESIGN_KEY]["stability"]["stories"][0]["coefficient"][axis] for report in (plain, loaded))
            self.assertAlmostEqual(second / first, share, places=9)
            self.assertGreater(first, 1.3 * plain["p_delta"]["stories"][0]["stability_coefficient"][axis])
        portal = self.analyse(p_delta_gravity_factor=1.0)
        theta = portal[DESIGN_KEY]["stability"]["stories"][0]["coefficient"]["x"]
        self.assertAlmostEqual(theta / (MASS * GRAVITY / (portal_stiffness(0.7, 0.35) * HEIGHT)), 1.0, delta=0.01)
        special = self.analyse(p_delta_gravity_factor=1.0, choice={**CHOICE, "seismic_class": "special"})
        self.assertAlmostEqual(special[DESIGN_KEY]["stability"]["stories"][0]["coefficient"]["x"], theta, places=12)

    def test_static_base_shear_is_compared_with_the_floor_forces_alone(self):
        weak = {"column_width_x_m": 0.2, "column_depth_y_m": 0.2, "beam_width_m": 0.15, "beam_depth_m": 0.3}
        light, heavy = (self.analyse(**weak, **extra) for extra in ({}, {"p_delta_gravity_factor": 1.0}))
        theta = heavy["p_delta"]["stories"][0]["stability_coefficient"]["x"]
        self.assertGreater(theta, 0.05)
        row = heavy["directions"]["x"]
        self.assertAlmostEqual(row["floor_force_base_shear_n"] / row["base_shear_n"], 1 - theta, delta=1e-4)
        self.assertAlmostEqual(light["directions"]["x"]["floor_force_base_shear_n"] / light["directions"]["x"]["base_shear_n"], 1.0, places=9)
        block = heavy[DESIGN_KEY]
        first = block["directions"]["x"]
        self.assertGreater(first["correction_factor"], 1.0)
        self.assertAlmostEqual(first["design_base_shear_n"], 0.85 * first["static_base_shear_n"], places=3)
        self.assertAlmostEqual(block["levels"][0]["design_story_shear_n"]["x"] * (1 - theta) / first["design_base_shear_n"], 1.0, delta=1e-4)

    def test_suite_repeats_every_record_on_the_cracked_frame(self):
        from windforma.record_suite import analyze_suite
        from windforma.time_history import oscillator_demand, read_ground_motion
        import numpy as np

        suite = pairs(3)
        summary = analyze_suite(model(**PORTAL, damping_ratio=0.05), suite, target=TARGET, design=CHOICE)
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertTrue(summary["checks"]["cracked_frame"])
        scaling, softer = summary["spectrum_scaling"], summary[KEY]
        self.assertEqual(scaling["cracked_period_s"], softer["fundamental_period_s"])
        self.assertAlmostEqual(scaling["period_range_s"][1], 1.5 * max(softer["fundamental_period_s"].values()), delta=1e-5)
        self.assertAlmostEqual(scaling["period_range_s"][0], 0.2 * min(scaling["fundamental_period_s"].values()), delta=1e-5)
        for axis in "xy":
            period = softer["fundamental_period_s"][axis]
            values = softer["levels"][0]["peak_displacement_m"][axis]["values"]
            for (_, records), factor, value in zip(suite, scaling["factors"], values, strict=True):
                motion = read_ground_motion(records[axis])
                demand = oscillator_demand({axis: np.array(motion["acceleration_m_s2"])}, motion["dt_s"], period, factor)
                self.assertAlmostEqual(value * (2 * pi / period)**2 / demand, 1.0, delta=0.01)
        level = softer["levels"][0]
        self.assertAlmostEqual(summary[DESIGN_KEY]["levels"][0]["design_drift_ratio"]["x"], level["drift_ratio"]["x"]["value"] * 0.9, places=15)


class SeismicWeightTests(unittest.TestCase):
    STORED = {**OFFICE, "live_load_kn_m2": 12.0, "storage": True}
    SNOWY = {**OFFICE, "snow": {"ground_snow_kn_m2": 5.0, "exposure": "c", "heated": False, "importance": "2"}}

    def frame(self, **changes):
        return building_frame(read_building(model(**{**PORTAL, "story_heights_m": [4.0, 4.0], "story_mass_kg": [60000.0, 50000.0], **changes})))[0]

    def test_dead_load_is_the_permanent_mass_alone(self):
        area = SPAN * DEPTH
        frame = self.frame(story_permanent_mass_kg=[50000.0, 50000.0])
        self.assertEqual(frame.masses, [60000.0, 50000.0])
        loads = load_combinations.floor_loads(frame, load_combinations.read_gravity(OFFICE))
        self.assertEqual(loads[DEAD], [50000.0 * GRAVITY / area] * 2)
        for wrong in ([50000.0], [60001.0, 50000.0], [0.0, 1.0], "heavy", [True, 1.0]):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "permanent mass of every story"):
                self.frame(story_permanent_mass_kg=wrong)

    def test_stored_goods_and_heavy_snow_have_to_be_in_the_mass(self):
        area = SPAN * DEPTH
        gravity = load_combinations.read_gravity(self.STORED)
        self.assertIsNone(load_combinations.seismic_weight(self.frame(), load_combinations.read_gravity(OFFICE)))
        short = load_combinations.seismic_weight(self.frame(), gravity)
        self.assertEqual((short["asked_n_m2"], short["counted_n_m2"], short["met"]), ([3000.0, 0.0], [0.0, 0.0], False))
        extra = 3000.0 * area / GRAVITY
        full = self.frame(story_permanent_mass_kg=[60000.0, 50000.0], story_mass_kg=[60000.0 + extra, 50000.0])
        self.assertTrue(load_combinations.seismic_weight(full, gravity)["met"])
        roof = load_combinations.seismic_weight(self.frame(), load_combinations.read_gravity(self.SNOWY))
        self.assertAlmostEqual(roof["asked_n_m2"][1], 0.2 * 0.7 * 1.2 * 5000.0)
        self.assertFalse(roof["met"])

    def test_form_adds_the_counted_share_to_the_mass(self):
        values = {"stories": "3", "story_height": "4", "floor_mass": "200", "roof_mass": "150", "bays_x": "2", "bay_x": "6", "bays_y": "2",
                  "bay_y": "5", "column_width": "0.5", "column_depth": "0.5", "beam_width": "0.3", "beam_depth": "0.6", "youngs_modulus": "30",
                  "damping": "5", "gravity": "include", "gravity_factor": "1", "live_load": "12", "storage": "yes", "ground_snow": "5",
                  "snow_heating": "no", "snow_importance": "2"}
        found = json.loads(workspace_time_history.model_bytes(values, {"x": 1.0}))
        self.assertEqual(found["story_permanent_mass_kg"], [200000.0, 200000.0, 150000.0])
        self.assertAlmostEqual(found["story_mass_kg"][0], 200000.0 + 3000.0 * 120 / GRAVITY)
        self.assertAlmostEqual(found["story_mass_kg"][2], 150000.0 + 840.0 * 120 / GRAVITY)
        read_building(json.dumps(found).encode())
        plain = json.loads(workspace_time_history.model_bytes({**values, "storage": "", "ground_snow": ""}, {"x": 1.0}))
        self.assertNotIn("story_permanent_mass_kg", plain)
        self.assertEqual(plain["story_mass_kg"], [200000.0, 200000.0, 150000.0])

    def test_form_passes_the_use_of_the_roof_and_the_floors_on(self):
        choice = workspace_time_history.gravity_choice
        self.assertEqual(choice({"live_load": "6", "roof_live_load": "5", "storage": "yes", "roof_in_use": "yes"}, ["design"]),
                         ["--live-load", "6.0", "--roof-live-load", "5.0", "--storage", "--roof-in-use"])
        with self.assertRaisesRegex(ValueError, "load of people on the roof"):
            choice({"live_load": "6", "roof_in_use": "yes"}, ["design"])
        with self.assertRaisesRegex(ValueError, "Enter the live load"):
            choice({"roof_in_use": "yes"}, ["design"])
        form = workspace_time_history.setup_form("token", {"roof_in_use": "yes"})
        self.assertIn('name="roof_in_use" value="yes" checked', form)
        self.assertIn('name="storage" value="yes">', form)

    @unittest.skipUnless(HAS_OPENSEES, "requires OpenSeesPy")
    def test_command_line_takes_the_same_choices(self):
        run = LayoutCommandTests.run_command
        design = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i")
        code, output, _ = run(self, *design, "--live-load", "6", "--roof-live-load", "3", "--roof-in-use", "--storage")
        report = json.loads(output)
        inputs = report[load_combinations.KEY]["inputs"]
        self.assertEqual((code, inputs["roof_in_use"], inputs["storage"]), (0, True, True))
        rows = {row["key"]: row for row in report[DESIGN_KEY]["conditions"]}
        self.assertFalse(rows["seismic_weight"]["met"])
        text = workspace_seismic_design.condition_grid(report[DESIGN_KEY])
        self.assertIn("KDS counts 1.50 kN/m² of stored goods or snow on story L01", text)
        for options, message in ((("--roof-in-use",), "need --live-load"), (("--live-load", "3", "--roof-in-use"), "--roof-in-use needs --roof-live-load")):
            code, _, errors = run(self, *design, *options)
            self.assertEqual(code, 1)
            self.assertIn(message, errors)


class PageTests(unittest.TestCase):
    def test_pages_say_which_frame_the_drift_comes_from(self):
        for report in (RESPONSE, SUITE):
            section = " ".join(workspace_seismic_design.design_section(report).split())
            for expected in ("the frame with 70 % of the bending stiffness of the columns and 35 % of that of the beams",
                             f'without cracks it would be {report[DESIGN_KEY][KEY]["uncracked"] * 100:.3f} %',
                             "Period with cracked sections", "Both directions · met", "Height of the system · met", "Cracked sections · met"):
                self.assertIn(expected, section)
            self.assertEqual(report[KEY]["column_inertia_share"], 0.7)
            self.assertEqual(report[KEY]["beam_inertia_share"], 0.35)

    def test_open_conditions_are_explained(self):
        block = json.loads(json.dumps(RESPONSE[DESIGN_KEY]))
        rows = {row["key"]: row for row in block["conditions"]}
        rows["both_directions"].update(met=False, directions=["x"])
        rows["system_height"].update(met=False, limit_m=30.0)
        rows[KEY]["met"] = False
        rows["second_order"].update(met=False, weight_acts=False)
        block["conditions"] += [{"key": "damping", "met": False, "damping_ratio": 0.1, "spectrum_damping_ratio": 0.05},
                                {"key": "panel_zones", "met": False},
                                {"key": "seismic_weight", "met": False, "asked_n_m2": [3000.0, 0.0], "counted_n_m2": [1000.0, 0.0]}]
        text = " ".join(workspace_seismic_design.condition_grid(block).split())
        for expected in ("The earthquake acts along X only", "allows this system up to 30 m in seismic design category D; the building is 40 m high",
                         "calculated without cracks", "less than the weight of the building itself", "The frame is damped by 10 %",
                         "KDS asks to consider it for the drift of a steel moment frame", "KDS counts 3.00 kN/m² of stored goods or snow on story L01", "only 1.00 kN/m²"):
            self.assertIn(expected, text)
        self.assertEqual(workspace_seismic_design.open_conditions(block), 7)
        self.assertEqual(workspace_seismic_design.drift_state(block), "review")
        self.assertIn("Not a design check yet: 7 conditions of KDS open", workspace_seismic_design.design_banner({DESIGN_KEY: block}))
        block["drift"]["within"] = False
        self.assertEqual((workspace_seismic_design.drift_state(block), workspace_seismic_design.drift_label(block)),
                         ("exceeded", "Above the KDS allowable drift"))
        self.assertIn('<span class="status within">Within the KDS allowable drift</span>', workspace_seismic_design.design_banner(RESPONSE))


if __name__ == "__main__":
    unittest.main()
