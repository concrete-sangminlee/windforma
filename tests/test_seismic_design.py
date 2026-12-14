import copy
from importlib.util import find_spec
import json
import unittest

from windforma.accidental_torsion import SUITE_DRIFT_KEY
from windforma.design_spectrum import design_spectrum
from windforma.seismic_design import (CLASSES, KEY, RESPONSE_SPECTRUM, SYSTEMS, TIME_HISTORY, approximate_period, design_csv,
                                      design_values, period_limit_coefficient, response_coefficient, spectrum_design_values)
from windforma.workspace_example import SPECTRUM_RECORD, SUITE_DESIGN, SUITE_RECORD


CHOICE = {"system": "rc_intermediate_moment_frame", "seismic_class": "i"}
HAS_NUMPY = find_spec("numpy") is not None


class ResponseCoefficientTests(unittest.TestCase):
    def test_short_period_takes_the_plateau(self):
        value, equation = response_coefficient(0.5, 0.3, 5.0, 0.3, 5 / 1.2, 1.2)
        self.assertAlmostEqual(value, 0.12, places=12)
        self.assertEqual(equation, "7.2-2")

    def test_intermediate_period_falls_with_the_period(self):
        value, equation = response_coefficient(0.5, 0.3, 5.0, 1.5, 5 / 1.2, 1.2)
        self.assertAlmostEqual(value, 0.048, places=12)
        self.assertEqual(equation, "7.2-3")

    def test_period_beyond_the_long_period_transition_falls_with_its_square(self):
        value, equation = response_coefficient(0.5, 0.6, 5.0, 5.5, 3.0, 1.0)
        self.assertAlmostEqual(value, 0.6 * 5 / (3 * 5.5 ** 2), places=12)
        self.assertEqual(equation, "7.2-4")

    def test_coefficient_does_not_fall_below_the_floor(self):
        value, equation = response_coefficient(0.5, 0.3, 5.0, 6.0, 5 / 1.2, 1.2)
        self.assertAlmostEqual(value, 0.044 * 0.5 * 1.2, places=12)
        self.assertEqual(equation, "7.2-5")
        self.assertEqual(response_coefficient(0.1, 0.05, 5.0, 4.0, 8.0, 1.0), (0.01, "7.2-5"))

    @unittest.skipUnless(HAS_NUMPY, "requires numpy")
    def test_coefficient_is_the_design_spectrum_over_the_reduction_above_its_floor(self):
        floor = 0.044 * 0.5 * 1.5
        for period in (0.15, 0.3, 0.6, 0.61, 1.0, 2.5, 5.0, 5.01, 6.0, 9.0):
            with self.subTest(period=period):
                value, equation = response_coefficient(0.5, 0.3, 5.0, period, 4.5 / 1.5, 1.5)
                ordinate = float(design_spectrum([period], 0.5, 0.3, 5.0)[0]) / (4.5 / 1.5)
                self.assertAlmostEqual(value, max(ordinate, floor), places=12)
                self.assertEqual(equation == "7.2-5", ordinate < floor)


class PeriodTests(unittest.TestCase):
    def test_approximate_period_follows_the_system(self):
        self.assertAlmostEqual(approximate_period(SYSTEMS["rc_ordinary_moment_frame"], 40.0), 0.0466 * 40 ** 0.9, places=12)
        self.assertAlmostEqual(approximate_period(SYSTEMS["steel_special_moment_frame"], 40.0), 0.0724 * 40 ** 0.8, places=12)

    def test_period_limit_coefficient_interpolates_between_table_rows(self):
        expected = {0.05: 1.7, 0.1: 1.7, 0.125: 1.65, 0.15: 1.6, 0.2: 1.5, 0.25: 1.45, 0.3: 1.4, 0.35: 1.4, 0.4: 1.4, 0.6: 1.4}
        for sd1, coefficient in expected.items():
            self.assertAlmostEqual(period_limit_coefficient(sd1), coefficient, places=12)

    def test_table_values_as_printed(self):
        factors = {key: (row["response_modification"], row["deflection_amplification"]) for key, row in SYSTEMS.items()}
        self.assertEqual(factors, {
            "rc_special_moment_frame": (8.0, 5.5), "rc_intermediate_moment_frame": (5.0, 4.5), "rc_ordinary_moment_frame": (3.0, 2.5),
            "steel_special_moment_frame": (8.0, 5.5), "steel_intermediate_moment_frame": (4.5, 4.0),
            "steel_ordinary_moment_frame": (3.5, 3.0)})
        self.assertEqual({key: (row["importance_factor"], row["allowable_drift_ratio"]) for key, row in CLASSES.items()},
                         {"special": (1.5, 0.010), "i": (1.2, 0.015), "ii": (1.0, 0.020)})


class DesignValueTests(unittest.TestCase):
    def setUp(self):
        self.summary = json.loads(SUITE_RECORD.read_bytes())

    def test_bundled_suite_by_hand(self):
        block = design_values(self.summary, CHOICE)
        weight = 9.80665 * sum(self.summary["model"]["story_mass_kg"])
        self.assertAlmostEqual(block["effective_weight_n"], weight, places=3)
        self.assertAlmostEqual(block["approximate_period_s"], 0.0466 * 40 ** 0.9, places=12)
        self.assertAlmostEqual(block["period_limit_s"], 1.4 * 0.0466 * 40 ** 0.9, places=12)
        x = block["directions"]["x"]
        period = self.summary["spectrum_scaling"]["fundamental_period_s"]["x"]
        coefficient = 0.3 / (5 / 1.2 * period)
        self.assertEqual((x["design_period_s"], x["period_limited"], x["governing_equation"]), (period, False, "7.2-3"))
        self.assertAlmostEqual(x["seismic_response_coefficient"], coefficient, places=12)
        self.assertAlmostEqual(x["static_base_shear_n"], coefficient * weight, places=3)
        elastic = self.summary["base_shear_n"]["x"]["design"]
        self.assertAlmostEqual(x["reduced_base_shear_n"], elastic * 1.2 / 5, places=3)
        self.assertAlmostEqual(x["correction_factor"], 0.85 * coefficient * weight / (elastic * 1.2 / 5), places=12)
        self.assertAlmostEqual(x["design_base_shear_n"], 0.85 * coefficient * weight, places=3)
        self.assertAlmostEqual(x["design_base_shear_n"] / 1000, 960.84, places=2)
        first = block["levels"][0]
        self.assertAlmostEqual(first["design_story_shear_n"]["x"], x["design_base_shear_n"], places=3)
        drift = self.summary["levels"][2][SUITE_DRIFT_KEY]["x"]["value"] * 4.5 / 5
        self.assertEqual((block["drift"]["governing"]["id"], block["drift"]["governing"]["axis"]), ("L03", "x"))
        self.assertAlmostEqual(block["drift"]["governing"]["design_drift_ratio"], drift, places=15)
        self.assertAlmostEqual(block["levels"][2]["drift_utilization"]["x"], drift / 0.015, places=12)
        self.assertTrue(block["drift"]["within"])
        self.assertAlmostEqual(block["stability"]["limit"], 0.5 / 4.5, places=12)
        self.assertTrue(block["stability"]["within"])

    def test_bundled_suite_records_the_design_values_it_was_built_with(self):
        summary = dict(self.summary)
        block = summary.pop(KEY)
        self.assertEqual(block, design_values(summary, SUITE_DESIGN))
        self.assertEqual(SUITE_DESIGN, CHOICE)
        self.assertEqual((block["method"], block["statistic"], block["record_count"]), (TIME_HISTORY, "mean", 7))
        self.assertNotIn("combination", block)
        y = block["directions"]["y"]
        self.assertAlmostEqual(y["design_overturning_moment_nm"],
                               summary["overturning_moment_nm"]["y"]["design"] * 1.2 / 5 * y["correction_factor"], places=3)
        self.assertEqual({row["key"]: row["met"] for row in block["conditions"]},
                         {"scaling_level": False, "scaling_range": True, "long_period": True, "components_exchanged": False,
                          "accidental_torsion": True, "second_order": True})
        elastic = summary["p_delta"]["largest_stability_coefficient"]
        self.assertEqual((block["stability"]["largest"]["story"], block["stability"]["largest"]["axis"]),
                         (elastic["story"], elastic["axis"]))
        self.assertAlmostEqual(block["stability"]["largest"]["value"], elastic["value"] / 1.2, places=15)
        roof = block["levels"][-1]
        self.assertAlmostEqual(roof["design_displacement_m"]["x"],
                               summary["levels"][-1]["peak_displacement_m"]["x"]["design"] * 0.9, places=15)

    def test_conditions_follow_the_number_of_directions_and_the_scaling(self):
        summary = copy.deepcopy(self.summary)
        summary["spectrum_scaling"]["target"].update(required_ratio=1.17, lower_period_factor=0.25, long_period_s=6.0)
        summary["statistic"]["components_exchanged"] = True
        del summary["p_delta"]
        block = design_values(summary, CHOICE)
        self.assertEqual({row["key"]: row["met"] for row in block["conditions"]},
                         {"scaling_level": True, "scaling_range": False, "long_period": False, "components_exchanged": True,
                          "accidental_torsion": True, "second_order": False})
        self.assertNotIn("stability", block)
        summary["model"]["record_scale"] = {"y": 1.0}
        summary["spectrum_scaling"]["target"]["required_ratio"] = 0.9
        rows = {row["key"]: row for row in design_values(summary, CHOICE)["conditions"]}
        self.assertNotIn("components_exchanged", rows)
        self.assertEqual((rows["scaling_level"]["met"], rows["scaling_level"]["code_ratio"]), (True, 0.9))

    def test_computed_period_is_capped_for_the_static_base_shear(self):
        summary = copy.deepcopy(self.summary)
        summary["spectrum_scaling"]["fundamental_period_s"]["x"] = 2.5
        x = design_values(summary, CHOICE)["directions"]["x"]
        limit = 1.4 * 0.0466 * 40 ** 0.9
        self.assertTrue(x["period_limited"])
        self.assertAlmostEqual(x["design_period_s"], limit, places=12)
        self.assertAlmostEqual(x["seismic_response_coefficient"], 0.3 / (5 / 1.2 * limit), places=12)

    def test_forces_are_not_scaled_down_to_the_static_base_shear(self):
        summary = copy.deepcopy(self.summary)
        summary["base_shear_n"]["x"]["design"] *= 3
        x = design_values(summary, CHOICE)["directions"]["x"]
        self.assertEqual(x["correction_factor"], 1.0)
        self.assertEqual(x["design_base_shear_n"], x["reduced_base_shear_n"])

    def test_drift_is_not_multiplied_by_the_correction_factor(self):
        block = design_values(self.summary, CHOICE)
        self.assertGreater(block["directions"]["y"]["correction_factor"], 1.3)
        for level, source in zip(block["levels"], self.summary["levels"], strict=True):
            self.assertAlmostEqual(level["design_drift_ratio"]["y"], source[SUITE_DRIFT_KEY]["y"]["value"] * 0.9, places=15)

    def test_stability_limit_depends_on_the_system(self):
        block = design_values(self.summary, {"system": "rc_ordinary_moment_frame", "seismic_class": "ii"})
        self.assertAlmostEqual(block["stability"]["limit"], 0.2, places=12)
        self.assertEqual(block["drift"]["allowable_ratio"], 0.020)

    def test_one_direction_of_motion_gives_one_direction_of_design_values(self):
        summary = copy.deepcopy(self.summary)
        summary["model"]["record_scale"] = {"x": 1.0}
        block = design_values(summary, CHOICE)
        self.assertEqual(list(block["directions"]), ["x"])
        self.assertEqual(list(block["levels"][0]["design_drift_ratio"]), ["x"])

    def test_refuses_what_the_code_does_not_allow(self):
        short = copy.deepcopy(self.summary)
        short["statistic"]["record_count"] = 2
        with self.assertRaisesRegex(ValueError, "at least 3 records"):
            design_values(short, CHOICE)
        bare = copy.deepcopy(self.summary)
        del bare["spectrum_scaling"]
        with self.assertRaisesRegex(ValueError, "design spectrum"):
            design_values(bare, CHOICE)
        with self.assertRaisesRegex(ValueError, "structural system"):
            design_values(self.summary, {"system": "timber", "seismic_class": "i"})
        with self.assertRaisesRegex(ValueError, "seismic class"):
            design_values(self.summary, {"system": "rc_special_moment_frame", "seismic_class": "three"})


class SpectrumDesignValueTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(SPECTRUM_RECORD.read_bytes())

    def test_bundled_response_spectrum_by_hand(self):
        report = dict(self.report)
        block = report.pop(KEY)
        self.assertEqual(block, spectrum_design_values(report, CHOICE))
        self.assertEqual((block["method"], block["combination"], block["mode_count"]), (RESPONSE_SPECTRUM, "cqc", 30))
        self.assertNotIn("statistic", block)
        self.assertNotIn("record_count", block)
        weight = 9.80665 * sum(level["mass_kg"] for level in report["levels"])
        approximate = 0.0466 * 40 ** 0.9
        self.assertAlmostEqual(block["effective_weight_n"], weight, places=3)
        self.assertAlmostEqual(block["period_limit_s"], 1.4 * approximate, places=12)
        for axis, direction in report["directions"].items():
            with self.subTest(axis=axis):
                row = block["directions"][axis]
                period = direction["fundamental_period_s"]
                self.assertLess(period, 1.4 * approximate)
                self.assertEqual((row["design_period_s"], row["period_limited"], row["governing_equation"]), (period, False, "7.2-3"))
                coefficient = 0.3 / (5 / 1.2 * period)
                self.assertAlmostEqual(row["seismic_response_coefficient"], coefficient, places=12)
                reduced = direction["base_shear_n"] * 1.2 / 5
                self.assertAlmostEqual(row["reduced_base_shear_n"], reduced, places=3)
                self.assertGreater(reduced, 0.85 * coefficient * weight)
                self.assertEqual(row["correction_factor"], 1.0)
                self.assertAlmostEqual(row["design_base_shear_n"], reduced, places=3)
                self.assertAlmostEqual(row["design_overturning_moment_nm"], direction["overturning_moment_nm"] * 1.2 / 5, places=3)
                for level, source in zip(block["levels"], report["levels"], strict=True):
                    self.assertAlmostEqual(level["design_story_shear_n"][axis], source["story_shear_n"][axis] * 1.2 / 5, places=3)
                    self.assertAlmostEqual(level["design_displacement_m"][axis], source["displacement_m"][axis] * 0.9, places=15)
                    self.assertAlmostEqual(level["design_drift_ratio"][axis], source["drift_ratio"][axis]["value"] * 0.9, places=15)
        governing = block["drift"]["governing"]
        self.assertEqual((governing["id"], governing["axis"]), ("L03", "y"))
        self.assertAlmostEqual(governing["design_drift_ratio"], report["levels"][2]["drift_ratio"]["y"]["value"] * 0.9, places=15)
        self.assertEqual((block["drift"]["allowable_ratio"], block["drift"]["within"]), (0.015, True))
        self.assertEqual({row["key"]: row["met"] for row in block["conditions"]},
                         {"modal_mass": True, "combination": True, "spectrum_level": True, "long_period": True,
                          "accidental_torsion": True, "second_order": True})
        elastic = report["p_delta"]["largest_stability_coefficient"]
        self.assertAlmostEqual(block["stability"]["largest"]["value"], elastic["value"] / 1.2, places=15)
        self.assertEqual(len(design_csv(self.report).splitlines()), 1 + 2 * len(report["levels"]))

    def test_small_combined_base_shear_is_raised_to_the_static_share(self):
        report = copy.deepcopy(self.report)
        report["directions"]["x"]["base_shear_n"] /= 2
        x = spectrum_design_values(report, CHOICE)["directions"]["x"]
        static = x["static_base_shear_n"]
        self.assertAlmostEqual(x["correction_factor"], 0.85 * static / x["reduced_base_shear_n"], places=12)
        self.assertGreater(x["correction_factor"], 1.9)
        self.assertAlmostEqual(x["design_base_shear_n"], 0.85 * static, places=3)
        block = spectrum_design_values(report, CHOICE)
        for level, source in zip(block["levels"], report["levels"], strict=True):
            self.assertAlmostEqual(level["design_story_shear_n"]["x"], source["story_shear_n"]["x"] * 1.2 / 5 * x["correction_factor"],
                                   places=3)
            self.assertAlmostEqual(level["design_drift_ratio"]["x"], source["drift_ratio"]["x"]["value"] * 0.9, places=15)

    def test_conditions_follow_the_combination_the_scale_and_the_model(self):
        report = copy.deepcopy(self.report)
        report["combination"].update(rule="srss", close_modes=True)
        report["directions"]["x"]["spectrum_scale"] = 0.8
        report["directions"]["y"]["mass_ratio"] = 0.89
        report["spectrum"]["long_period_s"] = 6.0
        del report["p_delta"]
        block = spectrum_design_values(report, CHOICE)
        rows = {row["key"]: row for row in block["conditions"]}
        self.assertEqual({key: row["met"] for key, row in rows.items()},
                         {"modal_mass": False, "combination": False, "spectrum_level": False, "long_period": False,
                          "accidental_torsion": True, "second_order": False})
        self.assertEqual(rows["modal_mass"]["modes_for_code_ratio"], {"x": 2, "y": 2})
        self.assertEqual((rows["combination"]["rule"], rows["combination"]["close_within"]), ("srss", 0.25))
        self.assertEqual(rows["spectrum_level"]["scale"], {"x": 0.8, "y": 1.0})
        self.assertNotIn("stability", block)
        self.assertEqual(block["combination"], "srss")
        report["combination"]["close_modes"] = False
        self.assertTrue({row["key"]: row["met"] for row in spectrum_design_values(report, CHOICE)["conditions"]}["combination"])

    def test_one_direction_and_another_system(self):
        report = copy.deepcopy(self.report)
        del report["directions"]["x"]
        block = spectrum_design_values(report, {"system": "steel_special_moment_frame", "seismic_class": "special"})
        self.assertEqual(list(block["directions"]), ["y"])
        self.assertEqual(list(block["levels"][0]["design_drift_ratio"]), ["y"])
        self.assertAlmostEqual(block["approximate_period_s"], 0.0724 * 40 ** 0.8, places=12)
        y = block["directions"]["y"]
        self.assertAlmostEqual(y["reduced_base_shear_n"], report["directions"]["y"]["base_shear_n"] * 1.5 / 8, places=3)
        self.assertAlmostEqual(block["levels"][-1]["design_displacement_m"]["y"],
                               report["levels"][-1]["displacement_m"]["y"] * 5.5 / 8, places=15)
        self.assertEqual(block["drift"]["allowable_ratio"], 0.010)
        with self.assertRaisesRegex(ValueError, "structural system"):
            spectrum_design_values(report, {"system": "timber", "seismic_class": "i"})


if __name__ == "__main__":
    unittest.main()
