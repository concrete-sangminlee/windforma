from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.cli import main
from windforma.design_spectrum import DEFAULT_PERIOD_FACTORS, read_target
from windforma.site_spectrum import (CODE, KIND, ONE_SECOND_FACTORS, SHORT_PERIOD_FACTORS, SITE_KEY, SPECTRUM_KEYS,
                                     TABLE_ACCELERATIONS_G, ZONE_CODE, ZONE_FACTORS_G, from_site, site_spectrum, table_factor)
from windforma.spectrum_analysis import analyze_response_spectrum, read_spectrum
from windforma.record_suite import EACH_RECORD, SUITE_MEAN, analyze_suite
from windforma.time_history import analyze_ground_motion
from windforma.workspace_example import SEISMIC_MODEL, SEISMIC_RECORDS

from test_record_suite import pulses
from test_time_history import model


HAS_OPENSEES = find_spec("numpy") is not None and find_spec("openseespy") is not None
SCALING = dict(zip(("lower_period_factor", "upper_period_factor"), DEFAULT_PERIOD_FACTORS), required_ratio=1.0)


def site(zone="1", site_class="s4", **options):
    return {"seismic_zone": zone, "site_class": site_class, **options}


class StandardTableTests(unittest.TestCase):
    def test_tables_hold_the_printed_values(self):
        self.assertEqual(ZONE_FACTORS_G, {"1": 0.11, "2": 0.07})
        self.assertEqual(TABLE_ACCELERATIONS_G, (0.1, 0.2, 0.3))
        self.assertEqual(SHORT_PERIOD_FACTORS, {"s1": (1.12, 1.12, 1.12), "s2": (1.4, 1.4, 1.3), "s3": (1.7, 1.5, 1.3),
                                                "s4": (1.6, 1.4, 1.2), "s5": (1.8, 1.3, 1.3)})
        self.assertEqual(ONE_SECOND_FACTORS, {"s1": (0.84, 0.84, 0.84), "s2": (1.5, 1.4, 1.3), "s3": (1.7, 1.6, 1.5),
                                              "s4": (2.2, 2.0, 1.8), "s5": (3.0, 2.7, 2.4)})

    def test_factor_is_read_at_the_columns_and_interpolated_between_them(self):
        row = ONE_SECOND_FACTORS["s4"]
        self.assertEqual([table_factor(row, value) for value in (0.05, 0.1, 0.2, 0.3)], [2.2, 2.2, 2.0, 1.8])
        self.assertAlmostEqual(table_factor(row, 0.15), 2.1, delta=1e-12)
        self.assertAlmostEqual(table_factor(row, 0.25), 1.9, delta=1e-12)
        self.assertAlmostEqual(table_factor(SHORT_PERIOD_FACTORS["s5"], 0.12), 1.8 - 0.5 * 0.2, delta=1e-12)

    def test_no_value_is_read_beyond_the_last_column(self):
        with self.assertRaisesRegex(ValueError, "end at an effective ground acceleration of 0.3 g"):
            table_factor(SHORT_PERIOD_FACTORS["s2"], 0.3001)


class SiteSpectrumTests(unittest.TestCase):
    def test_zone_one_on_deep_stiff_soil_matches_the_hand_calculation(self):
        result = site_spectrum(site())
        self.assertEqual((result["kind"], result["code"], result["zone_code"]), (KIND, CODE, ZONE_CODE))
        self.assertEqual((result["zone_factor_g"], result["risk_factor"], result["return_period_years"]), (0.11, 2.0, 2400))
        self.assertEqual(result["effective_acceleration_g"], 0.22)
        self.assertEqual((result["short_period_factor"], result["one_second_factor"]), (1.36, 1.96))
        self.assertEqual(result["sds_g"], 0.498667)
        self.assertEqual(result["sd1_g"], 0.287467)
        self.assertAlmostEqual(result["sds_g"], 0.22 * 2.5 * 1.36 * 2 / 3, delta=5e-7)
        self.assertAlmostEqual(result["sd1_g"], 0.22 * 1.96 * 2 / 3, delta=5e-7)
        self.assertEqual(result["long_period_s"], 5.0)
        self.assertAlmostEqual(result["corner_period_s"], result["sd1_g"] / result["sds_g"], delta=1e-6)
        self.assertAlmostEqual(result["rising_period_s"], 0.2 * result["sd1_g"] / result["sds_g"], delta=1e-6)

    def test_every_zone_and_class_follows_the_two_equations(self):
        expected = {("1", "s1"): (1.12, 0.84), ("1", "s2"): (1.38, 1.38), ("1", "s3"): (1.46, 1.58), ("1", "s5"): (1.3, 2.64),
                    ("2", "s1"): (1.12, 0.84), ("2", "s2"): (1.4, 1.46), ("2", "s3"): (1.62, 1.66), ("2", "s4"): (1.52, 2.12),
                    ("2", "s5"): (1.6, 2.88)}
        for (zone, site_class), (short, one_second) in expected.items():
            with self.subTest(zone=zone, site_class=site_class):
                result = site_spectrum(site(zone, site_class))
                acceleration = ZONE_FACTORS_G[zone] * 2.0
                self.assertAlmostEqual(result["effective_acceleration_g"], acceleration, delta=1e-12)
                self.assertAlmostEqual(result["short_period_factor"], short, delta=1e-9)
                self.assertAlmostEqual(result["one_second_factor"], one_second, delta=1e-9)
                self.assertAlmostEqual(result["sds_g"], acceleration * 2.5 * short * 2 / 3, delta=5e-7)
                self.assertAlmostEqual(result["sd1_g"], acceleration * one_second * 2 / 3, delta=5e-7)
                self.assertFalse(result["map_floor_governs"])

    def test_map_value_replaces_the_zone_value_down_to_four_fifths_of_it(self):
        above = site_spectrum(site("1", "s3", map_acceleration_g=0.19))
        self.assertEqual((above["effective_acceleration_g"], above["map_floor_governs"]), (0.19, False))
        self.assertAlmostEqual(above["short_period_factor"], 1.7 - 0.2 * 0.9, delta=1e-9)
        below = site_spectrum(site("1", "s3", map_acceleration_g=0.16))
        self.assertEqual((below["map_floor_g"], below["effective_acceleration_g"], below["map_floor_governs"]), (0.176, 0.176, True))
        larger = site_spectrum(site("1", "s3", map_acceleration_g=0.25))
        self.assertEqual(larger["effective_acceleration_g"], 0.25)
        self.assertAlmostEqual(larger["one_second_factor"], 1.55, delta=1e-9)

    def test_stiff_deep_soil_takes_four_fifths_of_the_one_second_factor_only(self):
        plain, stiff = site_spectrum(site()), site_spectrum(site(stiff_deep_soil=True))
        self.assertEqual(stiff["sds_g"], plain["sds_g"])
        self.assertEqual((stiff["short_period_adjustment"], stiff["one_second_adjustment"]), (1.0, 0.8))
        self.assertAlmostEqual(stiff["one_second_factor"], 0.8 * 1.96, delta=1e-9)
        self.assertAlmostEqual(stiff["sd1_g"], 0.22 * 0.8 * 1.96 * 2 / 3, delta=5e-7)

    def test_unclear_bedrock_depth_raises_both_factors_of_class_five(self):
        result = site_spectrum(site("1", "s5", bedrock_depth_unclear=True))
        self.assertEqual((result["table_short_period_factor"], result["short_period_adjustment"], result["one_second_adjustment"]),
                         (1.3, 1.1, 1.1))
        self.assertAlmostEqual(result["short_period_factor"], 1.43, delta=1e-9)
        self.assertAlmostEqual(result["one_second_factor"], 1.1 * 2.64, delta=1e-9)

    def test_results_carry_six_significant_digits(self):
        for zone in ZONE_FACTORS_G:
            for site_class in SHORT_PERIOD_FACTORS:
                result = site_spectrum(site(zone, site_class))
                for key in ("sds_g", "sd1_g", "short_period_factor", "one_second_factor"):
                    self.assertEqual(result[key], float(f"{result[key]:.6g}"))

    def test_unusable_sites_are_refused(self):
        cases = (
            (site("3"), "seismic zone 1 or 2"),
            (site(site_class="s6"), "site-specific evaluation"),
            (site(site_class="s7"), "site class from s1 to s5"),
            (site(map_acceleration_g=0.31), "end at an effective ground acceleration"),
            (site(map_acceleration_g=0.0), "greater than zero"),
            (site(map_acceleration_g=True), "greater than zero"),
            (site(map_acceleration_g="0.2"), "greater than zero"),
            (site(map_acceleration_g=float("nan")), "greater than zero"),
            (site(site_class="s2", stiff_deep_soil=True), "Only site class S4"),
            (site(bedrock_depth_unclear=True), "site class S5 only"),
            (site(stiff_deep_soil="yes"), "true or false"),
            ({"seismic_zone": "1"}, "seismic_zone and site_class"),
            ({**site(), "soil": "sand"}, "seismic_zone and site_class"),
            ("1/s4", "seismic_zone and site_class"),
        )
        for values, message in cases:
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                site_spectrum(values)


class SiteRouteTests(unittest.TestCase):
    def test_entered_values_pass_through_untouched(self):
        entered = {"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5.0}
        self.assertEqual(from_site(entered), (entered, None))
        self.assertEqual(from_site(None), (None, None))
        self.assertEqual(from_site([SITE_KEY]), ([SITE_KEY], None))

    def test_site_becomes_the_three_spectrum_values_and_keeps_its_worksheet(self):
        resolved, worked = from_site({SITE_KEY: site(), "required_ratio": 0.9})
        self.assertEqual(worked, site_spectrum(site()))
        self.assertEqual(resolved, {"sds_g": 0.498667, "sd1_g": 0.287467, "long_period_s": 5.0, "required_ratio": 0.9})
        self.assertEqual(tuple(resolved)[:3], SPECTRUM_KEYS)

    def test_site_and_entered_values_together_are_refused(self):
        for key in SPECTRUM_KEYS:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "not as both"):
                from_site({SITE_KEY: site(), key: 0.5})
        with self.assertRaisesRegex(ValueError, "seismic_zone and site_class"):
            from_site({SITE_KEY: None})

    def test_analysis_spectrum_and_scaling_target_read_a_site(self):
        worked = site_spectrum(site("2", "s2"))
        spectrum = read_spectrum({SITE_KEY: site("2", "s2")})
        self.assertEqual(spectrum, {"sds_g": worked["sds_g"], "sd1_g": worked["sd1_g"], "long_period_s": 5.0, SITE_KEY: worked})
        scaling = {**SCALING, "required_ratio": 0.9}
        target = read_target({SITE_KEY: site("2", "s2"), **scaling})
        self.assertEqual(target, {"sds_g": worked["sds_g"], "sd1_g": worked["sd1_g"], "long_period_s": 5.0, **scaling, SITE_KEY: worked})
        with self.assertRaisesRegex(ValueError, "site-specific evaluation"):
            read_spectrum({SITE_KEY: site(site_class="s6")})
        with self.assertRaisesRegex(ValueError, "not as both"):
            read_target({SITE_KEY: site(), **scaling, "sds_g": 0.5})
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            read_spectrum({SITE_KEY: site(), "damping": 0.05})


def entered(worked, **more):
    return {**{key: worked[key] for key in SPECTRUM_KEYS}, **more}


def without_site(block):
    return {key: value for key, value in block.items() if key != SITE_KEY}


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class SiteAnalysisTests(unittest.TestCase):
    def assert_close(self, first, second):
        self.assertAlmostEqual(first, second, delta=1e-9 * abs(second))

    def test_response_spectrum_analysis_of_a_site_equals_the_analysis_of_its_values(self):
        worked = site_spectrum(site())
        by_site = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), {SITE_KEY: site()})
        by_values = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), entered(worked))
        self.assertTrue(by_site["verified"], by_site["checks"])
        self.assertEqual(by_site["spectrum"][SITE_KEY], worked)
        self.assertNotIn(SITE_KEY, by_values["spectrum"])
        self.assertEqual(list(without_site(by_site["spectrum"])), list(by_values["spectrum"]))
        self.assertEqual(entered(by_site["spectrum"]), entered(by_values["spectrum"]))
        for axis in ("x", "y"):
            self.assert_close(by_site["directions"][axis]["base_shear_n"], by_values["directions"][axis]["base_shear_n"])
            for level, reference in zip(by_site["levels"], by_values["levels"], strict=True):
                self.assert_close(level["drift_ratio"][axis]["value"], reference["drift_ratio"][axis]["value"])

    def test_record_scaled_to_a_site_equals_the_record_scaled_to_its_values(self):
        worked = site_spectrum(site("2", "s2"))
        records = {axis: path.read_bytes() for axis, path in SEISMIC_RECORDS.items()}
        by_site = analyze_ground_motion(SEISMIC_MODEL.read_bytes(), records, target={SITE_KEY: site("2", "s2"), **SCALING})
        by_values = analyze_ground_motion(SEISMIC_MODEL.read_bytes(), records, target=entered(worked, **SCALING))
        self.assertTrue(by_site["verified"], by_site["checks"])
        self.assertEqual(by_site["spectrum_scaling"]["target"][SITE_KEY], worked)
        self.assertEqual(without_site(by_site["spectrum_scaling"]["target"]), by_values["spectrum_scaling"]["target"])
        self.assert_close(by_site["spectrum_scaling"]["factor"], by_values["spectrum_scaling"]["factor"])
        for axis in ("x", "y"):
            self.assert_close(by_site["base_shear_n"][axis]["signed"], by_values["base_shear_n"][axis]["signed"])

    def test_suite_scaled_to_a_site_keeps_the_worksheet_in_either_mode(self):
        worked = site_spectrum(site())
        for mode in (SUITE_MEAN, EACH_RECORD):
            with self.subTest(mode=mode):
                kept = {}
                by_site = analyze_suite(model(), pulses(2, 120), target={SITE_KEY: site(), **SCALING}, scaling=mode,
                                        keep=lambda index, turned, raw: kept.__setitem__(index, json.loads(raw)))
                by_values = analyze_suite(model(), pulses(2, 120), target=entered(worked, **SCALING), scaling=mode)
                self.assertTrue(by_site["verified"], by_site["checks"])
                self.assertEqual(by_site["spectrum_scaling"]["target"][SITE_KEY], worked)
                self.assertEqual(without_site(by_site["spectrum_scaling"]["target"]), by_values["spectrum_scaling"]["target"])
                for factor, reference in zip(by_site["spectrum_scaling"]["factors"], by_values["spectrum_scaling"]["factors"], strict=True):
                    self.assert_close(factor, reference)
                self.assert_close(by_site["base_shear_n"]["x"]["design"], by_values["base_shear_n"]["x"]["design"])
                if mode == EACH_RECORD:
                    self.assertEqual([report["spectrum_scaling"]["target"][SITE_KEY] for report in kept.values()], [worked, worked])


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class SiteOptionTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(list(options))
        return code, output.getvalue(), messages.getvalue()

    def test_every_seismic_command_takes_a_site(self):
        worked = site_spectrum(site("1", "s5", bedrock_depth_unclear=True, map_acceleration_g=0.2))
        options = ("--seismic-zone", "1", "--site-class", "s5", "--bedrock-depth-unclear", "--map-acceleration", "0.2")
        code, output, _ = self.run_command("analyze-response-spectrum", *options)
        self.assertEqual((code, json.loads(output)["spectrum"][SITE_KEY]), (0, worked))
        code, output, _ = self.run_command("analyze-ground-motion", *options, "--scaling-ratio", "0.9")
        target = json.loads(output)["spectrum_scaling"]["target"]
        self.assertEqual((code, target[SITE_KEY], target["sds_g"], target["required_ratio"]), (0, worked, worked["sds_g"], 0.9))
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "building.json").write_bytes(model())
            files = []
            for index, (_, records) in enumerate(pulses(2, 100), 1):
                files.append(folder / f"motion-{index}.csv")
                files[-1].write_bytes(records["x"])
            code, output, _ = self.run_command("analyze-ground-motion-suite", "--model", str(folder / "building.json"), "--records-x",
                                               *map(str, files), *options)
            self.assertEqual((code, json.loads(output)["spectrum_scaling"]["target"][SITE_KEY]), (0, worked))

    def test_site_options_are_checked_before_the_analysis(self):
        values = ("--design-sds", "0.5", "--design-sd1", "0.3", "--design-long-period", "5")
        cases = (
            (("--seismic-zone", "1"), "together with --site-class"),
            (("--site-class", "s4"), "together with --site-class"),
            (("--stiff-deep-soil",), "need --seismic-zone and --site-class"),
            (("--map-acceleration", "0.2"), "need --seismic-zone and --site-class"),
            (("--seismic-zone", "1", "--site-class", "s4", *values), "not by both"),
            (("--seismic-zone", "1", "--site-class", "s4", "--design-sd1", "0.3"), "not by both"),
            (("--seismic-zone", "1", "--site-class", "s3", "--stiff-deep-soil"), "Only site class S4"),
            (("--seismic-zone", "2", "--site-class", "s4", "--map-acceleration", "0.4"), "end at an effective ground acceleration"),
        )
        for command in ("analyze-response-spectrum", "analyze-ground-motion", "analyze-ground-motion-suite"):
            for options, message in cases:
                with self.subTest(command=command, options=options):
                    code, output, messages = self.run_command(command, *options)
                    self.assertEqual((code, output), (1, ""))
                    self.assertIn(message, messages)


class SiteSpectrumCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(["design-spectrum", *options])
        return code, output.getvalue(), messages.getvalue()

    def test_command_prints_the_worksheet_of_the_engine(self):
        code, output, _ = self.run_command("--seismic-zone", "2", "--site-class", "s4", "--stiff-deep-soil", "--map-acceleration",
                                           "0.13")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), site_spectrum(site("2", "s4", stiff_deep_soil=True, map_acceleration_g=0.13)))

    def test_command_reports_a_refused_site(self):
        code, output, messages = self.run_command("--seismic-zone", "1", "--site-class", "s3", "--bedrock-depth-unclear")
        self.assertEqual((code, output), (1, ""))
        self.assertIn("site class S5 only", messages)


if __name__ == "__main__":
    unittest.main()
