from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from math import pi, sqrt
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma import progress
from windforma.analysis_progress import spectrum_stages
from windforma.cli import main
from windforma.drift_check import DriftLimitError
from windforma.seismic_design import KEY as DESIGN_KEY
from windforma.spectrum_analysis import (
    CQC, KIND, SRSS, analyze_response_spectrum, closest_periods, combine, correlation, drift_check, modes_csv, modes_for, read_limit,
    read_spectrum, story_csv,
)
from windforma.time_history import GRAVITY_KEY, GRAVITY_M_S2
from windforma.workspace_example import COLUMN_BARS, SEISMIC_BEAMS, SEISMIC_MODEL, SPECTRUM, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN

from test_time_history import model


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(SPECTRUM_RECORD.read_bytes())
ONE_STORY = {"story_heights_m": [4.0], "story_mass_kg": [400000.0], "modes": 3}
BOTH = {"record_scale": {"x": 1.0, "y": 1.0}}
DIAGONAL = {"column_lines_x_m": [-5.0, 4.0, 5.0], "column_lines_y_m": [-5.0, 4.0, 5.0], "modes": 9, **BOTH}
SKEW = {"column_lines_x_m": [-7.0, -5.0, 0.0, 6.0], "column_lines_y_m": [-4.0, 1.0, 4.0], "modes": 9, **BOTH}


def plateau(period):
    return 0.5 if period <= 0.6 else 0.3 / period


class SpectrumInputTests(unittest.TestCase):
    def test_spectrum_needs_three_positive_consistent_values(self):
        self.assertEqual(read_spectrum({"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5}),
                         {"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5.0})
        for values, message in (
                ({"sds_g": 0.5, "sd1_g": 0.3}, "finite numbers"),
                ({**SPECTRUM, "damping": 0.05}, "finite numbers"),
                ({**SPECTRUM, "sds_g": float("nan")}, "finite numbers"),
                ({**SPECTRUM, "sds_g": True}, "finite numbers"),
                ({**SPECTRUM, "sds_g": "0.5"}, "finite numbers"),
                ({**SPECTRUM, "sd1_g": 0}, "greater than zero"),
                ({**SPECTRUM, "sds_g": -0.5}, "greater than zero"),
                ({**SPECTRUM, "long_period_s": 0.5}, "at least SD1/SDS = 0.6 s"),
                ([0.5, 0.3, 5.0], "finite numbers")):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                read_spectrum(values)

    def test_drift_limit_must_be_a_positive_number(self):
        self.assertEqual(read_limit("1.5"), 1.5)
        for value in (0, -1, "", "limit", float("inf"), True, None):
            with self.subTest(value=value), self.assertRaises(DriftLimitError):
                read_limit(value)

    def test_drift_check_ranks_every_story_and_direction(self):
        levels = [{"id": "L01", "z_m": 4.0, "height_m": 4.0, "drift_ratio": {"x": {"value": 0.010, "edge_m": -4.0},
                                                                              "y": {"value": 0.020, "edge_m": 5.0}}},
                  {"id": "L02", "z_m": 7.5, "height_m": 3.5, "drift_ratio": {"x": {"value": 0.015, "edge_m": 4.0},
                                                                              "y": {"value": 0.005, "edge_m": 5.0}}}]
        check = drift_check(levels, ["x", "y"], 1.5)
        self.assertEqual([row["status"] for row in check["intervals"]], ["within", "exceeds", "at_limit", "within"])
        self.assertEqual((check["governing_index"], check["exceeded_count"], check["limit_pct"]), (1, 1, 1.5))
        governing = check["intervals"][1]
        self.assertEqual((governing["id"], governing["axis"], governing["lower_z_m"], governing["upper_z_m"], governing["edge_m"]),
                         ("L01", "y", 0.0, 4.0, 5.0))
        self.assertAlmostEqual(governing["utilization_pct"], 2.0 / 1.5 * 100, places=12)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class CombinationTests(unittest.TestCase):
    def test_correlation_matches_the_published_closed_form(self):
        import numpy as np

        ratio = 0.05
        weights = correlation([10.0, 9.0, 5.0, 1.0], ratio)
        self.assertTrue(np.allclose(np.diag(weights), 1.0, atol=1e-15))
        self.assertTrue(np.allclose(weights, weights.T, atol=1e-15))
        beta = 0.9
        by_hand = 8 * ratio**2 * (1 + beta) * beta**1.5 / ((1 - beta**2)**2 + 4 * ratio**2 * beta * (1 + beta)**2)
        self.assertAlmostEqual(weights[0, 1], by_hand, places=15)
        self.assertAlmostEqual(weights[0, 1], 0.4730, places=4)
        self.assertLess(weights[0, 2], 0.02)
        self.assertLess(weights[0, 3], 1e-3)
        self.assertGreater(correlation([1.0, 0.9], 0.10)[0, 1], weights[0, 1])

    def test_combination_spans_from_the_root_sum_of_squares_to_the_signed_sum(self):
        import numpy as np

        modal = np.array([[3.0, 3.0], [4.0, -4.0]])
        self.assertTrue(np.allclose(combine(modal, np.eye(2)), [5.0, 5.0], atol=1e-15))
        self.assertTrue(np.allclose(combine(modal, np.ones((2, 2))), [7.0, 1.0], atol=1e-15))
        partial = combine(modal, np.array([[1.0, 0.5], [0.5, 1.0]]))
        self.assertTrue(np.allclose(partial, [sqrt(25 + 12), sqrt(25 - 12)], atol=1e-15))
        self.assertEqual(float(combine(np.array([1.0, -1.0]), np.ones((2, 2)))), 0.0)

    def test_modes_are_counted_from_the_largest_share_until_the_target_is_reached(self):
        import numpy as np

        share = np.array([0.05, 0.5, 0.15, 0.3])
        self.assertEqual(modes_for(share, 0.9).tolist(), [1, 3, 2])
        self.assertEqual(modes_for(share, 0.8).tolist(), [1, 3])
        self.assertEqual(modes_for(share, 0.5).tolist(), [1])
        self.assertEqual(modes_for(share, 1.0).tolist(), [1, 3, 2, 0])

    def test_closest_periods_looks_only_at_modes_that_move_mass_in_the_direction(self):
        import numpy as np

        omega = np.array([4.0, 4.1, 8.0, 9.0])
        self.assertEqual(closest_periods(omega, np.array([0.8, 0.0, 0.15, 0.05])), {"modes": [3, 4], "period_ratio": 8.0 / 9.0})
        self.assertEqual(closest_periods(omega, np.array([0.5, 0.4, 0.1, 0.0]))["modes"], [1, 2])
        self.assertIsNone(closest_periods(omega, np.array([1.0, 0.0, 0.005, 0.0])))


class RecordedSpectrumTests(unittest.TestCase):
    def test_record_states_inputs_checks_and_consistent_values(self):
        self.assertEqual((RECORD["kind"], RECORD["schema_version"], RECORD["verified"]), (KIND, 1, True))
        self.assertEqual(RECORD["sha256"]["model"], sha256(SEISMIC_MODEL.read_bytes()).hexdigest())
        self.assertEqual({key: RECORD["spectrum"][key] for key in SPECTRUM}, SPECTRUM)
        self.assertEqual(set(RECORD["checks"]), {
            "support_equilibrium", "story_shear_equilibrium", "diaphragm_kinematics", "flexibility_reciprocity", "modal_frequencies",
            "p_delta_stiffness", "modal_static_response", "modal_completeness", "accidental_torsion", "cracked_frame",
            "member_equilibrium", "gravity_equilibrium", "beam_design_strength", "column_design_strength",
            "joint_design_strength", "bar_layout_strength", "bar_cutoff_moments"})
        self.assertTrue(all(RECORD["checks"].values()))
        self.assertEqual(RECORD["combination"]["rule"], CQC)
        self.assertEqual(RECORD["combination"]["mode_count"], 3 * len(RECORD["levels"]))
        self.assertFalse(RECORD["combination"]["close_modes"])
        self.assertEqual((RECORD[DESIGN_KEY]["system"]["key"], RECORD[DESIGN_KEY]["seismic_class"]["key"]),
                         (SUITE_DESIGN["system"], SUITE_DESIGN["seismic_class"]))
        for axis, direction in RECORD["directions"].items():
            with self.subTest(axis=axis):
                self.assertAlmostEqual(direction["mass_ratio"], 1.0, delta=1e-12)
                self.assertAlmostEqual(sum(row["effective_mass_ratio"] for row in direction["modes"]), 1.0, delta=1e-5)
                self.assertAlmostEqual(sum(row["participation_factor"] for row in direction["modes"]), 1.0, delta=1e-5)
                self.assertEqual(direction["base_shear_n"], RECORD["levels"][0]["story_shear_n"][axis])
                self.assertEqual(direction["roof_displacement_m"], RECORD["levels"][-1]["displacement_m"][axis])
                self.assertEqual(direction["fundamental_period_s"], direction["modes"][0]["period_s"])
                for row in direction["modes"]:
                    self.assertAlmostEqual(row["spectral_acceleration_g"], plateau(row["period_s"]) if row["period_s"] >= 0.12
                                           else 0.5 * (0.4 + 0.6 * row["period_s"] / 0.12), delta=1e-12)
                shears = [level["story_shear_n"][axis] for level in RECORD["levels"]]
                self.assertEqual(shears, sorted(shears, reverse=True))

    def test_spectrum_curve_covers_every_listed_mode(self):
        periods, values = RECORD["spectrum"]["period_s"], RECORD["spectrum"]["acceleration_g"]
        self.assertEqual(len(periods), len(values))
        self.assertEqual(periods, sorted(periods))
        listed = [row["period_s"] for direction in RECORD["directions"].values() for row in direction["modes"]]
        self.assertLessEqual(periods[0], min(listed))
        self.assertGreaterEqual(periods[-1], max(listed))
        self.assertEqual(max(values), 0.5)

    def test_tables_list_every_story_and_every_listed_mode(self):
        stories = list(csv.DictReader(StringIO(story_csv(RECORD))))
        self.assertEqual(len(stories), 2 * len(RECORD["levels"]))
        first = stories[0]
        level = RECORD["levels"][0]
        self.assertEqual((first["story_id"], first["direction"], float(first["top_z_m"])), (level["id"], "x", level["z_m"]))
        self.assertEqual(float(first["drift_ratio"]), level["drift_ratio"]["x"]["value"])
        self.assertEqual(float(first["story_shear_n"]), RECORD["directions"]["x"]["base_shear_n"])
        modes = list(csv.DictReader(StringIO(modes_csv(RECORD))))
        self.assertEqual(len(modes), sum(len(direction["modes"]) for direction in RECORD["directions"].values()))
        self.assertEqual({row["direction"] for row in modes}, {"x", "y"})
        self.assertEqual(float(modes[0]["base_shear_n"]), RECORD["directions"]["x"]["modes"][0]["base_shear_n"])


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesSpectrumTests(unittest.TestCase):
    def test_bundled_frame_reproduces_the_record(self):
        report = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), SPECTRUM, drift_limit_pct="1.5", design=SUITE_DESIGN,
                                           gravity_loads=SPECTRUM_GRAVITY, beam_materials=SEISMIC_BEAMS, column_bars=COLUMN_BARS)
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(report["sha256"], RECORD["sha256"])
        self.assertEqual(report["checks"], RECORD["checks"])
        self.assertEqual(report["combination"], RECORD["combination"])
        self.assertEqual(report["spectrum"]["period_s"], RECORD["spectrum"]["period_s"])
        for axis in ("x", "y"):
            direction, saved = report["directions"][axis], RECORD["directions"][axis]
            self.assertEqual(direction["verified_modes"], saved["verified_modes"])
            self.assertEqual(direction["modes_for_code_mass"], saved["modes_for_code_mass"])
            self.assertAlmostEqual(direction["base_shear_n"], saved["base_shear_n"], delta=1e-2)
            self.assertAlmostEqual(direction["overturning_moment_nm"], saved["overturning_moment_nm"], delta=1.0)
            self.assertAlmostEqual(direction["roof_displacement_m"], saved["roof_displacement_m"], delta=1e-9)
            for row, kept in zip(direction["modes"], saved["modes"], strict=True):
                self.assertEqual(row["mode"], kept["mode"])
                self.assertAlmostEqual(row["period_s"], kept["period_s"], delta=1e-9)
                self.assertAlmostEqual(row["effective_mass_ratio"], kept["effective_mass_ratio"], delta=1e-9)
        for level, saved in zip(report["levels"], RECORD["levels"], strict=True):
            for axis in ("x", "y"):
                self.assertAlmostEqual(level["drift_ratio"][axis]["value"], saved["drift_ratio"][axis]["value"], delta=1e-10)
                self.assertAlmostEqual(level["story_shear_n"][axis], saved["story_shear_n"][axis], delta=1e-2)
        self.assertEqual(report["drift_check"]["governing_index"], RECORD["drift_check"]["governing_index"])
        design, kept = report[DESIGN_KEY], RECORD[DESIGN_KEY]
        self.assertEqual([row["met"] for row in design["conditions"]], [row["met"] for row in kept["conditions"]])
        for axis in ("x", "y"):
            self.assertAlmostEqual(design["directions"][axis]["design_base_shear_n"], kept["directions"][axis]["design_base_shear_n"],
                                   delta=1e-2)
        for story, saved in zip(design["load_combinations"]["stories"], kept["load_combinations"]["stories"], strict=True):
            for kind in ("columns", "beams"):
                for quantity, entry in story[kind].items():
                    if entry is None:
                        self.assertIsNone(saved[kind][quantity])
                        continue
                    kept_entry = saved[kind][quantity]
                    self.assertEqual((entry["member"], entry["combination"]), (kept_entry["member"], kept_entry["combination"]))
                    self.assertAlmostEqual(entry["value"], kept_entry["value"], delta=1e-6 * max(1.0, abs(kept_entry["value"])))

    def test_one_story_frame_gives_the_single_mode_values_by_hand(self):
        report = analyze_response_spectrum(model(**ONE_STORY, **BOTH), SPECTRUM)
        self.assertTrue(report["verified"], report["checks"])
        self.assertNotIn("p_delta", report)
        self.assertNotIn("p_delta_stiffness", report["checks"])
        self.assertIsNone(report["directions"]["x"]["closest_periods"])
        for axis, direction in report["directions"].items():
            with self.subTest(axis=axis):
                self.assertEqual(len(direction["modes"]), 1)
                mode = direction["modes"][0]
                period = mode["period_s"]
                self.assertEqual(period, direction["fundamental_period_s"])
                self.assertEqual(mode["spectral_acceleration_g"], 0.5)
                acceleration = 0.5 * GRAVITY_M_S2
                self.assertAlmostEqual(direction["base_shear_n"], 400000.0 * acceleration, delta=1e-6)
                self.assertAlmostEqual(direction["overturning_moment_nm"], 4.0 * 400000.0 * acceleration, delta=1e-5)
                self.assertAlmostEqual(direction["roof_displacement_m"], acceleration * (period / (2 * pi)) ** 2, delta=1e-12)
                self.assertAlmostEqual(direction["mass_ratio"], 1.0, delta=1e-12)
                self.assertAlmostEqual(mode["participation_factor"], 1.0, delta=1e-12)
                drift = report["levels"][0]["drift_ratio"][axis]
                self.assertAlmostEqual(drift["combined_modes"], direction["roof_displacement_m"] / 4.0, delta=1e-12)
                self.assertAlmostEqual(drift["value"], drift["combined_modes"] + drift["accidental_torsion"], delta=1e-15)
                ratio = report["accidental_torsion"]["directions"][axis]["stories"][0]["displacement_ratio"]
                self.assertAlmostEqual(drift["value"] / drift["combined_modes"], ratio, delta=1e-9)

    def test_period_on_the_falling_branch_takes_the_lower_ordinate(self):
        soft = {"column_width_x_m": 0.25, "column_depth_y_m": 0.25, "beam_width_m": 0.2, "beam_depth_m": 0.3}
        direction = analyze_response_spectrum(model(**ONE_STORY, **soft), SPECTRUM)["directions"]["x"]
        period = direction["fundamental_period_s"]
        self.assertGreater(period, 0.6)
        self.assertAlmostEqual(direction["modes"][0]["spectral_acceleration_g"], 0.3 / period, delta=1e-12)
        self.assertAlmostEqual(direction["base_shear_n"], 400000.0 * 0.3 / period * GRAVITY_M_S2, delta=1e-6)

    def test_combined_values_follow_from_the_listed_modes(self):
        import numpy as np

        cqc = analyze_response_spectrum(model(), SPECTRUM)
        srss = analyze_response_spectrum(model(), SPECTRUM, combination=SRSS)
        self.assertTrue(cqc["verified"] and srss["verified"])
        self.assertEqual(list(cqc["directions"]), ["x"])
        modes = cqc["directions"]["x"]["modes"]
        self.assertEqual([row["mode"] for row in modes], [2, 5, 8])
        shears = np.array([row["base_shear_n"] for row in modes])
        omega = 2 * pi / np.array([row["period_s"] for row in modes])
        self.assertAlmostEqual(srss["directions"]["x"]["base_shear_n"], sqrt(float(shears @ shears)), delta=1e-6)
        self.assertAlmostEqual(cqc["directions"]["x"]["base_shear_n"], sqrt(float(shears @ correlation(omega, 0.05) @ shears)),
                               delta=1e-6)
        self.assertGreater(cqc["directions"]["x"]["base_shear_n"], srss["directions"]["x"]["base_shear_n"])
        self.assertLess(cqc["directions"]["x"]["base_shear_n"], 1.002 * srss["directions"]["x"]["base_shear_n"])
        self.assertLess(cqc["directions"]["x"]["base_shear_n"], float(np.abs(shears).sum()))
        masses = [90000.0, 80000.0, 60000.0]
        for row in modes:
            self.assertAlmostEqual(row["base_shear_n"], row["effective_mass_ratio"] * sum(masses) * row["spectral_acceleration_g"]
                                   * GRAVITY_M_S2, delta=1e-6)
        self.assertFalse(cqc["combination"]["close_modes"])
        self.assertEqual(cqc["directions"]["x"]["closest_periods"]["modes"], [5, 8])
        self.assertEqual(cqc["directions"]["x"]["modes_for_code_mass"], 2)
        self.assertEqual(cqc["directions"]["x"]["verified_modes"], [2, 5, 8])

    def test_scale_factor_multiplies_the_spectrum_and_every_response(self):
        once = analyze_response_spectrum(model(), SPECTRUM)
        twice = analyze_response_spectrum(model(record_scale={"x": -2.0}), SPECTRUM)
        self.assertEqual(twice["directions"]["x"]["spectrum_scale"], 2.0)
        for key in ("base_shear_n", "overturning_moment_nm", "roof_displacement_m"):
            self.assertAlmostEqual(twice["directions"]["x"][key], 2 * once["directions"]["x"][key],
                                   delta=1e-12 * once["directions"]["x"][key])
        for level, single in zip(twice["levels"], once["levels"], strict=True):
            self.assertAlmostEqual(level["drift_ratio"]["x"]["value"], 2 * single["drift_ratio"]["x"]["value"], delta=1e-15)
        self.assertEqual(twice["directions"]["x"]["modes"][0]["spectral_acceleration_g"], 1.0)

    def test_direction_left_out_of_the_model_is_not_analysed(self):
        report = analyze_response_spectrum(model(record_scale={"y": 1.0}), SPECTRUM, drift_limit_pct=1.0)
        self.assertEqual(list(report["directions"]), ["y"])
        self.assertEqual(list(report["levels"][0]["story_shear_n"]), ["y"])
        self.assertEqual({row["axis"] for row in report["drift_check"]["intervals"]}, {"y"})

    def test_close_modes_are_combined_fully_by_cqc_and_missed_by_srss(self):
        cqc = analyze_response_spectrum(model(**DIAGONAL), SPECTRUM, design=SUITE_DESIGN)
        srss = analyze_response_spectrum(model(**DIAGONAL), SPECTRUM, combination=SRSS, design=SUITE_DESIGN)
        self.assertTrue(cqc["verified"] and srss["verified"])
        closest = cqc["directions"]["x"]["closest_periods"]
        self.assertEqual(closest["modes"], [1, 2])
        self.assertGreater(closest["period_ratio"], 0.75)
        self.assertTrue(cqc["combination"]["close_modes"] and srss["combination"]["close_modes"])
        self.assertAlmostEqual(cqc["directions"]["x"]["base_shear_n"], cqc["directions"]["y"]["base_shear_n"],
                               delta=1e-6 * cqc["directions"]["x"]["base_shear_n"])
        self.assertLess(srss["directions"]["x"]["base_shear_n"], 0.8 * cqc["directions"]["x"]["base_shear_n"])
        rule = {report["combination"]["rule"]: {row["key"]: row["met"] for row in report[DESIGN_KEY]["conditions"]}["combination"]
                for report in (cqc, srss)}
        self.assertEqual(rule, {CQC: True, SRSS: False})

    def test_uneven_column_lines_twist_and_keep_every_check(self):
        report = analyze_response_spectrum(model(**SKEW, **{GRAVITY_KEY: 1.5}), SPECTRUM, drift_limit_pct=1.5)
        self.assertTrue(report["verified"], report["checks"])
        self.assertLessEqual(report["errors"]["modal_static_relative"], 1e-9)
        self.assertLessEqual(report["errors"]["modal_completeness"], 1e-12)
        self.assertEqual(report["p_delta"]["gravity_load_factor"], 1.5)
        self.assertEqual({mode["direction"] for mode in report["modes"]}, {"x", "y", "torsion"})
        for axis, edges in (("x", (-4.0, 4.0)), ("y", (-7.0, 6.0))):
            direction = report["directions"][axis]
            self.assertGreater(len(direction["modes"]), 3)
            self.assertAlmostEqual(direction["mass_ratio"], 1.0, delta=1e-12)
            for level in report["levels"]:
                self.assertIn(level["drift_ratio"][axis]["edge_m"], edges)
        roof, below = report["levels"][-1], report["levels"][-2]
        centre = (roof["displacement_m"]["y"] - below["displacement_m"]["y"]) / roof["height_m"]
        self.assertGreater(roof["drift_ratio"]["y"]["value"], centre)

    def test_gravity_lengthens_the_period_and_adds_its_shear(self):
        soft = {"column_width_x_m": 0.3, "column_depth_y_m": 0.3}
        first = analyze_response_spectrum(model(**ONE_STORY, **soft), SPECTRUM)
        second = analyze_response_spectrum(model(**ONE_STORY, **soft, **{GRAVITY_KEY: 1.0}), SPECTRUM)
        self.assertTrue(second["verified"], second["checks"])
        self.assertTrue(second["checks"]["p_delta_stiffness"])
        coefficient = second["p_delta"]["stories"][0]["stability_coefficient"]["x"]
        before, after = first["directions"]["x"], second["directions"]["x"]
        self.assertAlmostEqual(after["fundamental_period_s"] / before["fundamental_period_s"], 1 / sqrt(1 - coefficient), delta=1e-9)
        inertia = 400000.0 * after["modes"][0]["spectral_acceleration_g"] * GRAVITY_M_S2
        self.assertAlmostEqual(after["base_shear_n"], inertia / (1 - coefficient), delta=1e-6 * inertia)
        self.assertAlmostEqual(after["base_shear_n"],
                               inertia + 400000.0 * GRAVITY_M_S2 * after["roof_displacement_m"] / 4.0, delta=1e-6 * inertia)

    def test_refuses_what_cannot_be_analysed(self):
        with self.assertRaisesRegex(ValueError, "CQC or SRSS"):
            analyze_response_spectrum(model(), SPECTRUM, combination="abs")
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            analyze_response_spectrum(model(), {"sds_g": 0.5})
        with self.assertRaises(DriftLimitError):
            analyze_response_spectrum(model(), SPECTRUM, drift_limit_pct=0)
        with self.assertRaisesRegex(ValueError, "structural system"):
            analyze_response_spectrum(model(), SPECTRUM, design={"system": "timber", "seismic_class": "i"})
        with self.assertRaises(ValueError):
            analyze_response_spectrum(b"{}", SPECTRUM)

    def test_progress_names_the_stages_the_run_sheet_lists(self):
        for gravity, loads in ((False, False), (True, False), (False, True)):
            stream = StringIO()
            combined = {"design": SUITE_DESIGN, "gravity_loads": SPECTRUM_GRAVITY} if loads else {}
            with self.subTest(gravity=gravity, loads=loads), patch.dict(os.environ, {progress.VARIABLE: "1"}), redirect_stderr(stream):
                analyze_response_spectrum(model(**({GRAVITY_KEY: 1.0} if gravity else {})), SPECTRUM, **combined)
                stages = [json.loads(line.removeprefix(progress.PREFIX))["stage"] for line in stream.getvalue().splitlines()
                          if line.startswith(progress.PREFIX)]
                self.assertEqual(stages, [key for key, _ in spectrum_stages(gravity, loads, loads)])


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class SpectrumCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(["analyze-response-spectrum", *options])
        return code, output.getvalue(), messages.getvalue()

    def test_command_without_options_analyses_the_bundled_frame(self):
        code, output, _ = self.run_command("--drift-limit-pct", "1.5", "--design-system", "rc-intermediate-moment-frame",
                                           "--seismic-class", "i", "--require-within-limit", "--live-load", "2.5",
                                           "--roof-live-load", "1", "--concrete-strength", "40", "--rebar-yield", "400",
                                           "--bar-centre", "65", "--column-bars", "4")
        report = json.loads(output)
        self.assertEqual((code, report["kind"], report["verified"]), (0, KIND, True))
        self.assertEqual(report["sha256"], RECORD["sha256"])
        self.assertEqual(list(report), list(RECORD))
        self.assertEqual(report["beam_design"]["inputs"], SEISMIC_BEAMS)
        for axis in ("x", "y"):
            self.assertAlmostEqual(report["directions"][axis]["base_shear_n"], RECORD["directions"][axis]["base_shear_n"], delta=1e-2)
        code, output, _ = self.run_command("--format", "modes-csv")
        self.assertEqual(code, 0)
        self.assertEqual(output.splitlines()[0], "direction,mode,period_s,spectral_acceleration_g,participation_factor,"
                                                 "effective_mass_ratio,base_shear_n")
        code, output, _ = self.run_command("--design-system", "rc-special-moment-frame", "--seismic-class", "ii", "--format",
                                           "design-csv")
        self.assertEqual((code, len(output.splitlines())), (0, 1 + 2 * len(RECORD["levels"])))
        self.assertEqual(self.run_command("--design-system", "steel-special-moment-frame", "--seismic-class", "ii")[:2], (1, ""))
        code, output, _ = self.run_command("--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i",
                                           "--live-load", "6", "--parking-or-assembly", "--format", "combinations-csv")
        rows = list(csv.DictReader(StringIO(output)))
        self.assertEqual((code, len(rows)), (0, RECORD["frame"]["column_count"] * 8 + RECORD["frame"]["beam_count"] * 4))
        self.assertEqual(float(rows[0]["roof_live"]), 0.0)
        for options, message in ((("--format", "combinations-csv"), "requires --design-system"),
                                 (("--roof-live-load", "1"), "need --live-load"),
                                 (("--live-load", "2"), "need the design values"),
                                 (("--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i", "--format",
                                   "combinations-csv"), "requires --live-load")):
            code, _, messages = self.run_command(*options)
            self.assertNotEqual(code, 0, options)
            self.assertIn(message, messages, options)

    def test_command_reads_a_model_a_spectrum_and_a_combination(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "building.json"
            path.write_bytes(model())
            base = ("--model", str(path), "--design-sds", "0.4", "--design-sd1", "0.2", "--design-long-period", "5")
            code, output, _ = self.run_command(*base, "--combination", "srss")
            report = json.loads(output)
            self.assertEqual((code, report["combination"]["rule"]), (0, SRSS))
            self.assertEqual({key: report["spectrum"][key] for key in SPECTRUM}, {"sds_g": 0.4, "sd1_g": 0.2, "long_period_s": 5.0})
            self.assertEqual(report["directions"]["x"]["modes"][0]["spectral_acceleration_g"], 0.4)
            code, output, _ = self.run_command(*base, "--format", "story-csv")
            self.assertEqual((code, len(output.splitlines())), (0, 4))
            code, output, _ = self.run_command(*base, "--drift-limit-pct", "0.01", "--require-within-limit")
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(output)["drift_check"]["exceeded_count"], 3)
            self.assertEqual(self.run_command(*base, "--drift-limit-pct", "0.01")[0], 0)
            for options, message in (
                    (("--model", str(path)), "Supply the design spectrum"),
                    (("--model", str(path), "--design-sds", "0.4"), "Supply the design spectrum"),
                    (("--design-sd1", "0.2"), "Supply the design spectrum"),
                    ((*base, "--format", "design-csv"), "requires --design-system and --seismic-class"),
                    ((*base, "--design-system", "rc-special-moment-frame"), "together with --seismic-class"),
                    ((*base, "--require-within-limit"), "requires --drift-limit-pct"),
                    ((*base, "--drift-limit-pct", "none"), "drift limit"),
                    (("--model", str(path), "--design-sds", "0.4", "--design-sd1", "0.2", "--design-long-period", "0.2"),
                     "at least SD1/SDS")):
                with self.subTest(options=options):
                    code, output, messages = self.run_command(*options)
                    self.assertEqual((code, output), (1, ""))
                    self.assertIn(message, messages)


if __name__ == "__main__":
    unittest.main()
