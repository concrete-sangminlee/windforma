from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from math import fsum, log
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma import progress
from windforma.cli import main
from windforma.load_combinations import DESIGN_KEY as COMBINATIONS_KEY, KEY as GRAVITY_KEY, combination_csv
from windforma.member_forces import (
    AMPLIFIED_PART, BEAM_FORCES, COLUMN_FORCES, KEY as MEMBERS_KEY, PEAK, SIMULTANEOUS, TIME_HISTORY, TORSION_PART, suite_member_csv,
)
from windforma.design_spectrum import DEFAULT_PERIOD_FACTORS, TARGET_DAMPING, TARGET_KEYS, design_spectrum, scaling_periods
from windforma.record_suite import (
    CODE_MINIMUM, EACH_RECORD, KIND, MEAN_FROM, MOST, QUANTITIES, SUITE_MEAN, TOTALS, analyze_suite, drift_check, encoded, read_suite,
    statistic, story_csv, suite_factors, suite_scaling,
)
from windforma.seismic_design import KEY as DESIGN_KEY, design_csv, design_values
from windforma.time_history import (
    GRAVITY_M_S2, LIMITS, SCALING_TOLERANCE, analyze_ground_motion, read_ground_motion, response_spectrum,
)
from windforma.workspace_example import SEISMIC_MODEL, SUITE_RECORD, SUITE_RECORDS

from test_load_combinations import OFFICE, check_rows
from test_time_history import model, pulse


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
TARGET = dict(zip(TARGET_KEYS, (0.5, 0.3, 5.0, *DEFAULT_PERIOD_FACTORS, 1.0)))
BUNDLED = json.loads(SUITE_RECORD.read_bytes())
PULSES = ((0.4, 0.2), (0.6, 0.15), (0.9, 0.25), (0.5, 0.1), (0.7, 0.3), (0.3, 0.2), (1.1, 0.12))


def pulses(count, samples=200):
    return [(f"Pulse {index}", {"x": pulse(0.02, samples, period, amplitude)})
            for index, (period, amplitude) in enumerate(PULSES[:count], 1)]


def pairs(count, samples=200):
    return [(f"Pair {index}", {"x": pulse(0.02, samples, period, amplitude), "y": pulse(0.02, samples, 1.3 * period, 0.6 * amplitude)})
            for index, (period, amplitude) in enumerate(PULSES[:count], 1)]


def two_way(**changes):
    return model(record_scale={"x": 1.0, "y": 1.0}, **changes)


def keep_in(kept):
    return lambda index, turned, raw: kept.__setitem__((index, turned), raw)


class SuiteInputTests(unittest.TestCase):
    def test_suite_needs_named_records_for_the_scaled_directions(self):
        building = {"record_scale": {"x": 1.0}}
        self.assertEqual(read_suite(building, [("A", {"x": b""}), ("B", {"x": b""})]), ["A", "B"])
        cases = {
            "2 to 14 ground motion records": [("A", {"x": b""})],
            "2 to 14 ground motion": [(f"R{index}", {"x": b""}) for index in range(MOST + 1)],
            "2 to 14": "records",
            "a name and its files": [("A", {"x": b""}), ("B",)],
            "1 to 80 printable": [("A", {"x": b""}), ("  ", {"x": b""})],
            "1 to 80 printable characters": [("A", {"x": b""}), ("B\n", {"x": b""})],
            "Name every record": [("A", {"x": b""}), ("B" * 81, {"x": b""})],
            "Name every": [("A", {"x": b""}), (7, {"x": b""})],
            "Record B needs one file for each direction": [("A", {"x": b""}), ("B", {"x": b"", "y": b""})],
            "Record B needs one file": [("A", {"x": b""}), ("B", [b""])],
            "its own name": [("A", {"x": b""}), ("A", {"x": b""})],
        }
        for message, suite in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                read_suite(building, suite)

    def test_design_value_is_the_mean_from_seven_records_and_the_largest_below(self):
        values, names = [3.0, 9.0, 6.0], ["a", "b", "c"]
        self.assertEqual(statistic(values, names, "largest"),
                         {"values": values, "mean": 6.0, "largest": 9.0, "largest_record": "b", "design": 9.0})
        self.assertEqual(statistic(values, names, "mean")["design"], 6.0)
        self.assertEqual((MEAN_FROM, CODE_MINIMUM), (7, 3))

    def test_drift_check_reads_the_design_value_against_the_limit(self):
        def drift(design, largest):
            return {"design": design, "mean": design, "largest": largest, "largest_record": "b"}

        levels = [{"id": "L01", "peak_drift_ratio": {"x": drift(0.004, 0.006), "y": drift(0.01, 0.011)}},
                  {"id": "L02", "peak_drift_ratio": {"x": drift(0.012, 0.02), "y": drift(0.002, 0.003)}}]
        check = drift_check(levels, "1.0")
        self.assertEqual([row["status"] for row in check["intervals"]], ["within", "at_limit", "exceeds", "within"])
        self.assertEqual((check["limit_pct"], check["governing_index"], check["exceeded_count"]), (1.0, 2, 1))
        governing = check["intervals"][2]
        self.assertEqual((governing["id"], governing["axis"], governing["largest_record"]), ("L02", "x", "b"))
        self.assertAlmostEqual(governing["utilization_pct"], 120.0, delta=1e-9)
        self.assertAlmostEqual(governing["largest_pct"], 2.0, delta=1e-12)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class SuiteScalingTests(unittest.TestCase):
    def test_fit_is_the_least_squares_factor_on_a_logarithmic_scale(self):
        import numpy as np

        goal = np.array([2.0, 3.0, 1.5, 1.0])
        fit, lift, index = suite_factors([goal / 2, goal * 4, goal], goal, 0.9)
        np.testing.assert_allclose(fit, [2.0, 0.25, 1.0], rtol=1e-12)
        self.assertAlmostEqual(lift, 0.9, delta=1e-12)
        self.assertEqual(index, 0)
        spectra = np.array([[1.0, 2.5, 0.8, 0.4], [3.0, 2.0, 2.5, 0.9], [0.5, 4.0, 1.2, 1.6]])
        fit, lift, index = suite_factors(spectra, goal, 1.0)
        for row, factor in zip(spectra, fit, strict=True):
            misfit = [fsum(log(scale * value / wanted)**2 for value, wanted in zip(row, goal, strict=True))
                      for scale in (factor, 0.98 * factor, 1.02 * factor)]
            self.assertLess(misfit[0], min(misfit[1:]))
        mean = np.mean(lift * fit[:, None] * spectra, axis=0)
        self.assertTrue(np.all(mean >= goal * (1 - 1e-12)))
        self.assertAlmostEqual(mean[index] / goal[index], 1.0, delta=1e-12)
        self.assertGreater(float(np.min(np.delete(mean / goal, index))), 1.0)
        with self.assertRaisesRegex(ValueError, "no response at one of the scaling periods"):
            suite_factors([[1.0, 0.0], [1.0, 1.0]], [1.0, 1.0], 1.0)

    def test_scaled_suite_average_meets_the_target_over_the_whole_range(self):
        import numpy as np

        names, motions = [], []
        for name, paths in SUITE_RECORDS[:3]:
            parsed = {axis: read_ground_motion(path.read_bytes()) for axis, path in paths.items()}
            names.append(name)
            motions.append(({axis: np.array(motion["acceleration_m_s2"]) for axis, motion in parsed.items()}, parsed["x"]["dt_s"]))
        fundamental = {"x": 1.2, "y": 0.9}
        scaling = suite_scaling(names, motions, {**TARGET, "required_ratio": 0.9}, fundamental)
        self.assertEqual((scaling["mode"], scaling["combination"], scaling["period_range_s"]), (SUITE_MEAN, "srss", [0.18, 1.8]))
        self.assertEqual(scaling["target"], {**TARGET, "required_ratio": 0.9, "damping_ratio": TARGET_DAMPING})
        for factor, fit in zip(scaling["factors"], scaling["fit_factors"], strict=True):
            self.assertAlmostEqual(factor, scaling["suite_factor"] * fit, delta=1e-12)
        grid = scaling_periods(0.18, 1.8)
        self.assertEqual(scaling["periods_checked"], len(grid))
        scaled = [factor * np.sqrt(sum(response_spectrum(values, dt, TARGET_DAMPING, grid)[1]**2 for values in motion.values()))
                  for (motion, dt), factor in zip(motions, scaling["factors"], strict=True)]
        ratio = np.mean(scaled, axis=0) / (design_spectrum(grid, 0.5, 0.3, 5.0) * GRAVITY_M_S2)
        self.assertAlmostEqual(float(ratio.min()), 0.9, delta=1e-9)
        self.assertEqual(float(grid[int(np.argmin(ratio))]), scaling["controlling_period_s"])
        self.assertAlmostEqual(scaling["independent_ratio"], 1.0, delta=SCALING_TOLERANCE)
        self.assertEqual(len(scaling["record_pseudo_acceleration_m_s2"]), 3)
        np.testing.assert_allclose(scaling["mean_pseudo_acceleration_m_s2"],
                                   np.mean(scaling["record_pseudo_acceleration_m_s2"], axis=0), rtol=1e-12)
        with self.assertRaisesRegex(ValueError, "Record Synthetic 1 would need a scale factor"):
            suite_scaling(names, motions, {**TARGET, "sds_g": 80.0, "sd1_g": 60.0}, fundamental)
        single = suite_scaling(names[:2], [({"x": motion["x"]}, dt) for motion, dt in motions[:2]], TARGET, {"x": 1.2})
        self.assertEqual((single["combination"], single["period_range_s"]), ("single_component", [0.24, 1.8]))


class BundledSuiteTests(unittest.TestCase):
    def test_bundled_suite_states_every_record_and_consistent_design_values(self):
        statistic_block = BUNDLED["statistic"]
        self.assertEqual((BUNDLED["schema_version"], BUNDLED["kind"], BUNDLED["verified"]), (1, KIND, True))
        self.assertEqual(BUNDLED["checks"], {"records_verified": True, "cracked_frame": True, "accidental_torsion": True, "member_equilibrium": True,
                                             "gravity_equilibrium": True, "suite_scaling": True, "beam_design_strength": True,
                                             "column_design_strength": True, "joint_design_strength": True,
                                             "bar_layout_strength": True, "bar_cutoff_moments": True})
        self.assertEqual((statistic_block["rule"], statistic_block["record_count"]), ("mean", len(SUITE_RECORDS)))
        self.assertEqual(BUNDLED["sha256"]["model"], sha256(SEISMIC_MODEL.read_bytes()).hexdigest())
        self.assertEqual([row["name"] for row in BUNDLED["records"]], [name for name, _ in SUITE_RECORDS])
        for row, (_, paths) in zip(BUNDLED["records"], SUITE_RECORDS, strict=True):
            self.assertTrue(row["verified"])
            self.assertTrue(all(row["checks"].values()))
            self.assertEqual(row["sha256"], {f"record_{axis}": sha256(path.read_bytes()).hexdigest() for axis, path in paths.items()})
            self.assertLessEqual(row["errors"]["peak_relative"], LIMITS["peak_relative"])
        scaling = BUNDLED["spectrum_scaling"]
        self.assertEqual([row["scale_factor"] for row in BUNDLED["records"]], scaling["factors"])
        self.assertLess(BUNDLED["errors"]["spectrum_scaling_relative"], SCALING_TOLERANCE)
        self.assertEqual(BUNDLED["errors"]["largest_peak_relative"], max(row["errors"]["peak_relative"] for row in BUNDLED["records"]))
        names = [row["name"] for row in BUNDLED["records"]]
        blocks = [level[quantity][axis] for level in BUNDLED["levels"] for quantity in QUANTITIES for axis in "xy"]
        blocks += [BUNDLED[total][axis] for total in TOTALS for axis in "xy"]
        for block in blocks:
            self.assertEqual(len(block["values"]), len(names))
            self.assertAlmostEqual(block["mean"], fsum(block["values"]) / len(names), delta=1e-12 * block["mean"])
            self.assertEqual(block["largest"], max(block["values"]))
            self.assertEqual(block["largest_record"], names[block["values"].index(block["largest"])])
            self.assertEqual(block["design"], block["mean"])
        check = BUNDLED["drift_check"]
        self.assertEqual(len(check["intervals"]), 2 * len(BUNDLED["levels"]))
        governing = check["intervals"][check["governing_index"]]
        self.assertEqual(governing["design_pct"], max(row["design_pct"] for row in check["intervals"]))
        self.assertEqual(check["exceeded_count"], 0)

    def test_story_table_lists_every_record_beside_the_design_value(self):
        rows = list(csv.reader(StringIO(story_csv(BUNDLED))))
        names = [row["name"] for row in BUNDLED["records"]]
        self.assertEqual(rows[0], ["story_id", "top_z_m", "quantity", "direction", "design", "mean", "largest", "largest_record", *names])
        self.assertEqual(len(rows), 1 + len(BUNDLED["levels"]) * len(QUANTITIES) * 2)
        roof = BUNDLED["levels"][-1]
        row = next(row for row in rows if row[:4] == [roof["id"], repr(roof["z_m"]), "peak_displacement_m", "x"])
        block = roof["peak_displacement_m"]["x"]
        self.assertEqual([float(value) for value in row[8:]], block["values"])
        self.assertEqual((float(row[4]), float(row[6]), row[7]), (block["design"], block["largest"], block["largest_record"]))


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class SuiteAnalysisTests(unittest.TestCase):
    def test_few_records_take_the_largest_peak_and_keep_every_report(self):
        suite, kept = pulses(3), {}
        summary = analyze_suite(model(), suite, drift_limit_pct="1.0", keep=lambda index, turned, raw: kept.__setitem__(index, raw))
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertEqual(summary["checks"], {"records_verified": True, "accidental_torsion": True, "member_equilibrium": True})
        self.assertEqual((summary["statistic"]["rule"], summary["statistic"]["record_count"]), ("largest", 3))
        self.assertNotIn("spectrum_scaling", summary)
        self.assertEqual(len(summary["response_spectra"]["record_pseudo_acceleration_m_s2"]), 3)
        self.assertEqual(sorted(kept), [0, 1, 2])
        for index, (name, records) in enumerate(suite):
            row, report = summary["records"][index], json.loads(kept[index])
            self.assertEqual((row["name"], row["report_sha256"], row["scale_factor"]), (name, sha256(kept[index]).hexdigest(), 1.0))
            self.assertEqual(kept[index], encoded(report))
            self.assertEqual(row["sha256"], {"record_x": sha256(records["x"]).hexdigest()})
            alone = analyze_ground_motion(model(), records, "1.0")
            for level, single, design in zip(report["levels"], alone["levels"], summary["levels"], strict=True):
                for quantity in QUANTITIES:
                    value = abs(level[quantity]["x"]["signed"])
                    self.assertAlmostEqual(value, abs(single[quantity]["x"]["signed"]), delta=1e-9 * value + 1e-15)
                    self.assertEqual(design[quantity]["x"]["values"][index], value)
                    self.assertEqual(design[quantity]["y"]["values"][index], abs(level[quantity]["y"]["signed"]))
            self.assertEqual(summary["base_shear_n"]["x"]["values"][index], abs(report["base_shear_n"]["x"]["signed"]))
        roof = summary["levels"][-1]["peak_displacement_m"]["x"]
        self.assertEqual((roof["design"], roof["largest_record"]), (max(roof["values"]), "Pulse 1"))
        self.assertGreater(roof["design"], roof["mean"])
        check = summary["drift_check"]
        self.assertEqual(check["limit_pct"], 1.0)
        self.assertEqual(check["intervals"][check["governing_index"]]["design_pct"],
                         max(level["peak_drift_ratio"]["x"]["design"] for level in summary["levels"]) * 100)

    def test_seven_records_take_the_mean_of_the_peaks(self):
        summary = analyze_suite(model(), pulses(7, 120))
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertEqual(summary["statistic"]["rule"], "mean")
        self.assertNotIn("drift_check", summary)
        for level in summary["levels"]:
            block = level["peak_displacement_m"]["x"]
            self.assertEqual(block["design"], block["mean"])
            self.assertAlmostEqual(block["mean"], fsum(block["values"]) / 7, delta=1e-15)
            self.assertLess(block["design"], block["largest"])

    def test_suite_scaling_shares_one_factor_and_scales_every_linear_response(self):
        suite, kept = pulses(3), {}
        plain = analyze_suite(model(), suite)
        scaled = analyze_suite(model(), suite, target=TARGET, keep=lambda index, turned, raw: kept.__setitem__(index, raw))
        scaling = scaled["spectrum_scaling"]
        self.assertTrue(scaled["verified"], scaled["checks"])
        self.assertEqual(scaled["checks"], {"records_verified": True, "accidental_torsion": True, "member_equilibrium": True,
                                            "suite_scaling": True})
        self.assertLess(scaled["errors"]["spectrum_scaling_relative"], SCALING_TOLERANCE)
        self.assertEqual((scaling["mode"], scaling["combination"]), (SUITE_MEAN, "single_component"))
        self.assertNotIn("response_spectra", scaled)
        mode = max(scaled["modes"], key=lambda row: row["effective_mass_ratio"]["x"])
        self.assertAlmostEqual(scaling["fundamental_period_s"]["x"], mode["period_s"], delta=1e-9)
        for index, row in enumerate(scaled["records"]):
            report = json.loads(kept[index])
            factor = scaling["factors"][index]
            self.assertEqual(report["suite_scaling"], {"mode": SUITE_MEAN, "factor": factor, "fit_factor": scaling["fit_factors"][index],
                                                       "suite_factor": scaling["suite_factor"]})
            self.assertNotIn("spectrum_scaling", report)
            self.assertNotIn("spectrum_scaling", report["checks"])
            self.assertEqual((row["scale_factor"], report["excitation"]["components"]["x"]["scale"]), (factor, factor))
            for level, reference in zip(scaled["levels"], plain["levels"], strict=True):
                for quantity in QUANTITIES:
                    expected = factor * reference[quantity]["x"]["values"][index]
                    self.assertAlmostEqual(level[quantity]["x"]["values"][index], expected, delta=1e-9 * expected + 1e-15)

    def test_each_record_scaling_repeats_the_single_record_rule(self):
        suite = pulses(2)
        scaled = analyze_suite(model(), suite, target=TARGET, scaling=EACH_RECORD)
        scaling = scaled["spectrum_scaling"]
        self.assertTrue(scaled["verified"], scaled["checks"])
        self.assertEqual(scaled["checks"], {"records_verified": True, "accidental_torsion": True, "member_equilibrium": True})
        self.assertEqual(scaling["mode"], EACH_RECORD)
        self.assertNotIn("suite_factor", scaling)
        for index, (_, records) in enumerate(suite):
            alone = analyze_ground_motion(model(), records, target=TARGET)
            self.assertTrue(scaled["records"][index]["checks"]["spectrum_scaling"])
            self.assertAlmostEqual(scaling["factors"][index], alone["spectrum_scaling"]["factor"], delta=1e-9)
            self.assertEqual(scaling["record_pseudo_acceleration_m_s2"][index],
                             alone["spectrum_scaling"]["record_pseudo_acceleration_m_s2"])

    def test_exchange_runs_every_record_both_ways_and_keeps_the_larger_peak(self):
        suite, kept = pairs(2), {}
        summary = analyze_suite(two_way(), suite, drift_limit_pct="1.0", keep=keep_in(kept), exchange=True)
        statistic = summary["statistic"]
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertEqual((statistic["rule"], statistic["record_count"], statistic["analysis_count"], statistic["components_exchanged"]),
                         ("largest", 2, 4, True))
        self.assertIn("components exchanged", statistic["description"])
        self.assertEqual(sorted(kept), [(0, False), (0, True), (1, False), (1, True)])
        for index, (name, records) in enumerate(suite):
            row = summary["records"][index]
            supplied, turned = json.loads(kept[index, False]), json.loads(kept[index, True])
            self.assertEqual((row["name"], row["report_sha256"]), (name, sha256(kept[index, False]).hexdigest()))
            self.assertEqual(row["exchanged"]["report_sha256"], sha256(kept[index, True]).hexdigest())
            self.assertEqual(sorted(row["exchanged"]), ["checks", "components", "errors", "report_sha256", "steps_per_sample",
                                                        "time_step_s", "verified"])
            self.assertEqual(row["sha256"], {"record_x": sha256(records["x"]).hexdigest(), "record_y": sha256(records["y"]).hexdigest()})
            self.assertEqual((turned["sha256"]["record_x"], turned["sha256"]["record_y"]),
                             (supplied["sha256"]["record_y"], supplied["sha256"]["record_x"]))
            self.assertEqual(row["exchanged"]["components"]["x"]["peak_ground_acceleration_g"],
                             row["components"]["y"]["peak_ground_acceleration_g"])
            alone = analyze_ground_motion(two_way(), {"x": records["y"], "y": records["x"]}, "1.0")
            for design, first, second, single in zip(summary["levels"], supplied["levels"], turned["levels"], alone["levels"], strict=True):
                for quantity in QUANTITIES:
                    for axis in ("x", "y"):
                        one, other = abs(first[quantity][axis]["signed"]), abs(second[quantity][axis]["signed"])
                        self.assertEqual(design[quantity][axis]["values"][index], max(one, other))
                        self.assertAlmostEqual(other, abs(single[quantity][axis]["signed"]), delta=1e-9 * other + 1e-15)
            for total in TOTALS:
                for axis in ("x", "y"):
                    self.assertEqual(summary[total][axis]["values"][index],
                                     max(abs(supplied[total][axis]["signed"]), abs(turned[total][axis]["signed"])))
        plain = analyze_suite(two_way(), suite)
        self.assertEqual((plain["statistic"]["analysis_count"], plain["statistic"]["components_exchanged"]), (2, False))
        self.assertNotIn("exchanged", plain["records"][0])
        gains = [both[quantity][axis]["design"] / one[quantity][axis]["design"]
                 for both, one in zip(summary["levels"], plain["levels"], strict=True) for quantity in QUANTITIES for axis in ("x", "y")]
        self.assertGreaterEqual(min(gains), 1.0)
        self.assertGreater(max(gains), 1.05)
        swapped = analyze_suite(two_way(), [(name, {"x": records["y"], "y": records["x"]}) for name, records in suite], exchange=True)
        for level, mirror in zip(summary["levels"], swapped["levels"], strict=True):
            for quantity in QUANTITIES:
                for axis in ("x", "y"):
                    value = level[quantity][axis]["design"]
                    self.assertAlmostEqual(mirror[quantity][axis]["design"], value, delta=1e-9 * value + 1e-15)

    def test_exchange_keeps_one_scale_factor_for_both_orientations(self):
        suite = pairs(3)
        for mode, block in ((SUITE_MEAN, "suite_scaling"), (EACH_RECORD, "spectrum_scaling")):
            with self.subTest(mode):
                kept = {}
                summary = analyze_suite(two_way(), suite, target=TARGET, scaling=mode, keep=keep_in(kept), exchange=True)
                self.assertTrue(summary["verified"], summary["checks"])
                self.assertEqual(summary["spectrum_scaling"]["combination"], "srss")
                for index, factor in enumerate(summary["spectrum_scaling"]["factors"]):
                    supplied, turned = json.loads(kept[index, False]), json.loads(kept[index, True])
                    self.assertEqual((supplied[block]["factor"], turned[block]["factor"]), (factor, factor))
                    self.assertEqual(turned["excitation"]["components"]["x"]["scale"], factor)

    def test_design_values_use_the_statistic_of_the_suite_and_leave_it_unchanged(self):
        suite = pairs(3, 120)
        choice = {"system": "steel_special_moment_frame", "seismic_class": "special"}
        plain = analyze_suite(two_way(youngs_modulus_pa=205e9), suite, target=TARGET, exchange=True)
        summary = analyze_suite(two_way(youngs_modulus_pa=205e9), suite, target=TARGET, exchange=True, design=choice)
        block = summary.pop(DESIGN_KEY)
        self.assertEqual(summary, plain)
        self.assertEqual(block, design_values(plain, choice))
        self.assertEqual((block["statistic"], block["record_count"], block["force_factor"], block["displacement_factor"]),
                         ("largest", 3, 1.5 / 8, 5.5 / 8))
        for axis in ("x", "y"):
            direction = block["directions"][axis]
            self.assertAlmostEqual(direction["elastic_base_shear_n"], max(plain["base_shear_n"][axis]["values"]), places=6)
            self.assertEqual(direction["computed_period_s"], plain["spectrum_scaling"]["fundamental_period_s"][axis])
            self.assertGreaterEqual(direction["design_base_shear_n"], 0.85 * direction["static_base_shear_n"] * (1 - 1e-12))
        self.assertEqual({row["key"]: row["met"] for row in block["conditions"]},
                         {"scaling_level": False, "scaling_range": True, "long_period": True, "components_exchanged": True,
                          "damping": True, "accidental_torsion": True, "second_order": False, "both_directions": True, "system_height": True,
                          "solid_sections": False, "panel_zones": False})
        self.assertNotIn("stability", block)
        rows = list(csv.reader(StringIO(design_csv({DESIGN_KEY: block}))))
        self.assertEqual(rows[0], ["story_id", "top_z_m", "direction", "design_story_shear_n", "design_displacement_m",
                                   "design_drift_ratio", "allowable_drift_ratio", "drift_utilization",
                                   "design_accidental_torsional_moment_nm"])
        self.assertEqual(len(rows), 1 + 2 * len(plain["levels"]))
        roof = block["levels"][-1]
        self.assertEqual(rows[-1], [roof["id"], repr(roof["z_m"]), "y", repr(roof["design_story_shear_n"]["y"]),
                                    repr(roof["design_displacement_m"]["y"]), repr(roof["design_drift_ratio"]["y"]), "0.01",
                                    repr(roof["drift_utilization"]["y"]), repr(roof["design_torsional_moment_nm"]["y"])])

    def test_invalid_requests_stop_before_any_analysis(self):
        suite = pulses(2)
        choice = {"system": "rc_special_moment_frame", "seismic_class": "ii"}
        with self.assertRaisesRegex(ValueError, "at least 3 records; this suite has 2"):
            analyze_suite(model(), suite, target=TARGET, design=choice)
        with self.assertRaisesRegex(ValueError, "need the design spectrum"):
            analyze_suite(model(), pulses(3), design=choice)
        with self.assertRaisesRegex(ValueError, "Choose the structural system"):
            analyze_suite(model(), pulses(3), target=TARGET, design={**choice, "system": "shear_wall"})
        with self.assertRaisesRegex(ValueError, "structural system and the seismic class"):
            analyze_suite(model(), pulses(3), target=TARGET, design={"system": "rc_special_moment_frame"})
        with self.assertRaisesRegex(ValueError, "along X and Y with the same scale factor"):
            analyze_suite(model(), suite, exchange=True)
        with self.assertRaisesRegex(ValueError, "along X and Y with the same scale factor"):
            analyze_suite(model(record_scale={"x": 1.0, "y": 0.5}), pairs(2), exchange=True)
        with self.assertRaisesRegex(ValueError, "average spectrum or each record on its own"):
            analyze_suite(model(), suite, target=TARGET, scaling="median")
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            analyze_suite(model(), suite, target={"sds_g": 0.5})
        with self.assertRaisesRegex(ValueError, "2 to 14"):
            analyze_suite(model(), suite[:1])
        with self.assertRaisesRegex(ValueError, "not both"):
            analyze_ground_motion(model(), suite[0][1], target=TARGET, shared=lambda periods: {"factor": 1.0})

    def test_progress_names_the_record_and_its_stage(self):
        stream = StringIO()
        with patch.dict(os.environ, {progress.VARIABLE: "1"}), redirect_stderr(stream):
            analyze_suite(model(), pulses(2, 60), target=TARGET)
        records = [json.loads(line.removeprefix(progress.PREFIX)) for line in stream.getvalue().splitlines()
                   if line.startswith(progress.PREFIX)]
        stages = [(record["stage"], record.get("part")) for record in records if "total" not in record]
        self.assertEqual(stages, [(f"record-{index}", part) for index in (1, 2)
                                  for part in ("model", "scaling", "reference", "members", "spectrum", "report")]
                         + [("statistics", None), ("torsion", None), ("torsion", "model"), ("report", None)])
        steps = [record for record in records if "total" in record]
        self.assertEqual({(record["stage"], record["part"]) for record in steps}, {("record-1", "transient"), ("record-2", "transient")})
        self.assertEqual(progress.SCOPES, [])
        stream = StringIO()
        with patch.dict(os.environ, {progress.VARIABLE: "1"}), redirect_stderr(stream):
            analyze_suite(two_way(), pairs(2, 60), exchange=True)
        scopes = [json.loads(line.removeprefix(progress.PREFIX))["stage"] for line in stream.getvalue().splitlines()
                  if line.startswith(progress.PREFIX)]
        self.assertEqual(list(dict.fromkeys(scopes)), ["record-1", "record-2", "record-3", "record-4", "statistics", "torsion", "report"])


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class SuiteMemberForceTests(unittest.TestCase):
    def test_member_forces_keep_the_larger_of_the_exchanged_runs_and_the_largest_record(self):
        import numpy as np

        kept = {}
        summary = analyze_suite(two_way(), pairs(2), keep=keep_in(kept), exchange=True)
        block = summary[MEMBERS_KEY]
        reports = {key: json.loads(raw) for key, raw in kept.items()}
        self.assertTrue(summary["checks"]["member_equilibrium"])
        self.assertEqual((block["source"], block["statistic"], block["column_forces"], block["beam_forces"]),
                         (TIME_HISTORY, "largest", list(COLUMN_FORCES), list(BEAM_FORCES)))
        self.assertEqual(block["envelope_relative"], max(report["errors"]["member_envelope_relative"] for report in reports.values()))
        self.assertEqual(block["envelope_relative"], summary["errors"]["member_envelope_relative"])
        self.assertLess(block["envelope_relative"], 1e-9)
        self.assertEqual((block["columns"], block["beams"]), (reports[0, False][MEMBERS_KEY]["columns"], reports[0, False][MEMBERS_KEY]["beams"]))
        for kind in ("columns", "beams"):
            records = []
            for index in range(2):
                supplied, turned = (np.array(reports[index, way][MEMBERS_KEY][PEAK][kind]) for way in (False, True))
                self.assertTrue(np.any(supplied > 1.05 * turned) and np.any(turned > 1.05 * supplied))
                np.testing.assert_array_equal(block["records"][kind][index], np.maximum(supplied, turned))
                records.append(np.maximum(supplied, turned))
            np.testing.assert_array_equal(block["design"][kind], np.maximum(*records))
        self.assertEqual(sorted(block[TORSION_PART]), ["x", "y"])
        self.assertEqual(list(block[TORSION_PART]["x"]), [TORSION_PART])

    def test_seven_records_take_the_mean_of_the_member_peaks(self):
        import numpy as np

        summary = analyze_suite(model(), pulses(7, 120))
        block = summary[MEMBERS_KEY]
        self.assertEqual((block["statistic"], len(block["records"]["columns"]), list(block[TORSION_PART])), ("mean", 7, ["x"]))
        for kind in ("columns", "beams"):
            np.testing.assert_allclose(block["design"][kind], np.mean(block["records"][kind], axis=0), rtol=1e-14, atol=1e-12)
            self.assertTrue(np.all(np.array(block["design"][kind]) <= np.max(block["records"][kind], axis=0)))

    def test_design_member_forces_take_one_factor_and_add_the_larger_accidental_torsion(self):
        import numpy as np

        summary = analyze_suite(two_way(youngs_modulus_pa=205e9), pairs(3, 120), target=TARGET, exchange=True,
                                design={"system": "steel_special_moment_frame", "seismic_class": "special"})
        code, block = summary[DESIGN_KEY], summary[MEMBERS_KEY]
        design = code[MEMBERS_KEY]
        corrections = {axis: row["correction_factor"] for axis, row in code["directions"].items()}
        governing = max(corrections, key=corrections.get)
        self.assertEqual((design["clause"], design["method"], design["rules"], design["governing_rule"], design["statistic"]),
                         ("7.3.4.2", TIME_HISTORY, [SIMULTANEOUS], SIMULTANEOUS, "largest"))
        self.assertEqual((design["correction_direction"], design["correction_factor"]), (governing, corrections[governing]))
        self.assertEqual(design["force_factor"], code["force_factor"] * corrections[governing])
        self.assertEqual(code["force_factor"], 1.5 / 8)
        self.assertEqual(design["torsion"], AMPLIFIED_PART if code["accidental_torsion"]["amplified"] else TORSION_PART)
        rows = list(csv.DictReader(StringIO(suite_member_csv(summary, code))))
        self.assertEqual(len(rows), len(block["columns"]) * len(COLUMN_FORCES) + len(block["beams"]) * len(BEAM_FORCES))
        names = [row["name"] for row in summary["records"]]
        values = {"columns": np.array(block["records"]["columns"]), "beams": np.array(block["records"]["beams"])}
        twists = {axis: {kind: np.abs(np.array(block[TORSION_PART][axis][design["torsion"]][kind])) for kind in values}
                  for axis in ("x", "y")}
        position = 0
        for kind, forces in (("columns", COLUMN_FORCES), ("beams", BEAM_FORCES)):
            for member in range(len(block[kind])):
                for component, force in enumerate(forces):
                    row = rows[position]
                    position += 1
                    peaks = values[kind][:, member, component]
                    self.assertEqual((row["force"], [float(row[name]) for name in names]), (force, peaks.tolist()))
                    self.assertEqual(float(row["suite_largest"]), peaks.max())
                    shaken = design["force_factor"] * peaks.max()
                    twisted = [design["force_factor"] * twists[axis][kind][member, component] for axis in ("x", "y")]
                    size = max(shaken, *twisted, 1.0)
                    self.assertAlmostEqual(float(row["design_of_records"]), shaken, delta=1e-12 * size)
                    self.assertAlmostEqual(float(row["design_accidental_torsion_x"]), twisted[0], delta=1e-12 * size)
                    self.assertAlmostEqual(float(row["design_accidental_torsion_y"]), twisted[1], delta=1e-12 * size)
                    self.assertAlmostEqual(float(row["design_value"]), shaken + max(twisted), delta=1e-12 * size)
        for story in design["stories"]:
            axial = story["columns"]["axial_n"][SIMULTANEOUS]
            listed = [float(row["design_value"]) for row in rows if row["member"] == "column" and row["story_id"] == story["id"]
                      and row["force"] == "axial_n"]
            self.assertEqual((axial["value"], block["columns"][axial["member"]]["story"]), (max(listed), story["id"]))
        self.assertNotIn(GRAVITY_KEY, summary)
        self.assertNotIn(COMBINATIONS_KEY, code)

    def test_gravity_loads_combine_with_the_design_member_forces_of_the_suite(self):
        choice = {"system": "rc_intermediate_moment_frame", "seismic_class": "i"}
        plain = analyze_suite(two_way(), pairs(3, 120), target=TARGET, design=choice)
        summary = analyze_suite(two_way(), pairs(3, 120), target=TARGET, design=choice, gravity_loads=OFFICE)
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertTrue(summary["checks"]["gravity_equilibrium"])
        self.assertLess(summary["errors"]["gravity_equilibrium_relative"], LIMITS["solver_relative"])
        self.assertEqual(summary[GRAVITY_KEY]["inputs"], OFFICE)
        self.assertEqual(summary[MEMBERS_KEY], plain[MEMBERS_KEY])
        self.assertEqual(summary[DESIGN_KEY][MEMBERS_KEY], plain[DESIGN_KEY][MEMBERS_KEY])
        combos = summary[DESIGN_KEY][COMBINATIONS_KEY]
        self.assertEqual((combos["code"], combos["clause"], combos["live_load_factor"]), ("KDS 41 12 00", "1.7.1", 0.5))
        rows = list(csv.DictReader(StringIO(combination_csv(summary, summary[DESIGN_KEY]))))
        members = list(csv.DictReader(StringIO(suite_member_csv(summary, summary[DESIGN_KEY]))))
        self.assertEqual(len(rows), len(members))
        check_rows(self, rows)
        for row, member in zip(rows, members, strict=True):
            self.assertEqual((row["member"], row["story_id"], row["force"]), (member["member"], member["story_id"], member["force"]))
            self.assertAlmostEqual(float(row["seismic_design"]), float(member["design_value"]),
                                   delta=1e-12 * max(float(member["design_value"]), 1.0))
        with self.assertRaisesRegex(ValueError, "Load combinations need the design values"):
            analyze_suite(two_way(), pairs(3, 120), target=TARGET, gravity_loads=OFFICE)

    def test_bundled_suite_reproduces_its_member_forces_and_load_combinations(self):
        import numpy as np

        code = BUNDLED[DESIGN_KEY]
        design = code[MEMBERS_KEY]
        corrections = {axis: row["correction_factor"] for axis, row in code["directions"].items()}
        self.assertEqual((design["force_factor"], design["correction_direction"]),
                         (code["force_factor"] * max(corrections.values()), max(corrections, key=corrections.get)))
        block = BUNDLED[MEMBERS_KEY]
        self.assertEqual((block["statistic"], len(block["records"]["columns"])), ("mean", len(SUITE_RECORDS)))
        self.assertEqual((len(block["columns"]), len(block["beams"])), (BUNDLED["frame"]["column_count"], BUNDLED["frame"]["beam_count"]))
        self.assertLess(BUNDLED["errors"]["member_envelope_relative"], 1e-9)
        np.testing.assert_allclose(block["design"]["columns"], np.mean(block["records"]["columns"], axis=0), rtol=1e-13, atol=1e-9)
        self.assertEqual(code, design_values(BUNDLED, {"system": code["system"]["key"], "seismic_class": code["seismic_class"]["key"]}))
        check_rows(self, list(csv.DictReader(StringIO(combination_csv(BUNDLED, code)))))
        self.assertEqual(len(code[COMBINATIONS_KEY]["stories"]), len(BUNDLED["levels"]))


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class SuiteCommandTests(unittest.TestCase):
    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(["analyze-ground-motion-suite", *options])
        return code, output.getvalue(), messages.getvalue()

    def test_command_writes_the_summary_and_every_record_report(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "building.json").write_bytes(model())
            files = []
            for index, (_, records) in enumerate(pulses(2, 100), 1):
                files.append(folder / f"motion-{index}.csv")
                files[-1].write_bytes(records["x"])
            base = ["--model", str(folder / "building.json"), "--records-x", *map(str, files)]
            code, output, _ = self.run_command(*base, "--drift-limit-pct", "2", "--reports-dir", str(folder / "reports"),
                                               "--require-within-limit")
            summary = json.loads(output)
            self.assertEqual((code, summary["kind"], summary["verified"]), (0, KIND, True))
            self.assertEqual([row["name"] for row in summary["records"]], ["motion-1", "motion-2"])
            self.assertEqual(sorted(path.name for path in (folder / "reports").iterdir()), ["record-01.json", "record-02.json"])
            for index, row in enumerate(summary["records"], 1):
                self.assertEqual(sha256((folder / f"reports/record-{index:02d}.json").read_bytes()).hexdigest(), row["report_sha256"])
            code, output, _ = self.run_command(*base, "--names", "First", "Second", "--format", "story-csv", "--design-sds", "0.5",
                                               "--design-sd1", "0.3", "--design-long-period", "5", "--scaling", "each-record")
            self.assertEqual(code, 0)
            self.assertEqual(output.splitlines()[0].split(",")[-2:], ["First", "Second"])
            (folder / "two-way.json").write_bytes(two_way())
            code, output, _ = self.run_command("--model", str(folder / "two-way.json"), "--records-x", *map(str, files),
                                               "--records-y", *map(str, reversed(files)), "--exchange-components",
                                               "--reports-dir", str(folder / "both"))
            summary = json.loads(output)
            self.assertEqual((code, summary["statistic"]["analysis_count"]), (0, 4))
            self.assertEqual(sorted(path.name for path in (folder / "both").iterdir()),
                             ["record-01-exchanged.json", "record-01.json", "record-02-exchanged.json", "record-02.json"])
            for index, row in enumerate(summary["records"], 1):
                self.assertEqual(sha256((folder / f"both/record-{index:02d}-exchanged.json").read_bytes()).hexdigest(),
                                 row["exchanged"]["report_sha256"])
            trio = [*base, str(files[0].with_name("motion-3.csv")), "--design-sds", "0.5", "--design-sd1", "0.3",
                    "--design-long-period", "5", "--design-system", "rc-ordinary-moment-frame", "--seismic-class", "ii"]
            files[0].with_name("motion-3.csv").write_bytes(pulses(3, 100)[2][1]["x"])
            code, output, _ = self.run_command(*trio)
            summary = json.loads(output)
            block = summary[DESIGN_KEY]
            self.assertEqual((code, block["system"]["key"], block["seismic_class"]["key"], list(block["directions"])),
                             (0, "rc_ordinary_moment_frame", "ii", ["x"]))
            code, output, _ = self.run_command(*trio, "--format", "design-csv")
            self.assertEqual((code, output), (0, design_csv(summary)))
            code, output, _ = self.run_command(*trio, "--format", "members-csv")
            self.assertEqual((code, output), (0, suite_member_csv(summary, block)))
            code, output, _ = self.run_command(*trio, "--live-load", "6", "--parking-or-assembly")
            loaded = json.loads(output)
            self.assertEqual((code, loaded[GRAVITY_KEY]["inputs"], loaded[DESIGN_KEY][COMBINATIONS_KEY]["live_load_factor"]),
                             (0, {"live_load_kn_m2": 6.0, "roof_live_load_kn_m2": 0.0, "parking_or_assembly": True}, 1.0))
            code, output, _ = self.run_command(*trio, "--live-load", "6", "--parking-or-assembly", "--format", "combinations-csv")
            self.assertEqual((code, output), (0, combination_csv(loaded, loaded[DESIGN_KEY])))
            code, output, _ = self.run_command(*base, "--drift-limit-pct", "0.001", "--require-within-limit")
            self.assertEqual(code, 2)
            self.assertGreater(json.loads(output)["drift_check"]["exceeded_count"], 0)
            cases = {
                "new or empty folder": [*base, "--reports-dir", str(folder / "reports")],
                "one name for every record": [*base, "--names", "Only"],
                "same number of records along X and Y": [*base, "--records-y", str(files[0])],
                "Supply --model together with": ["--records-x", *map(str, files)],
                "Supply --model together": ["--model", str(folder / "building.json")],
                "requires --drift-limit-pct": [*base, "--require-within-limit"],
                "supply --design-sds, --design-sd1 and --design-long-period": [*base, "--design-sds", "0.5"],
                "2 to 14 ground motion records": ["--model", str(folder / "building.json"), "--records-x", str(files[0])],
                "along X and Y with the same scale factor": [*base, "--exchange-components"],
                "--design-system together with --seismic-class": [*base, "--design-system", "rc-special-moment-frame"],
                "design-csv requires --design-system and --seismic-class": [*base, "--format", "design-csv"],
                "members-csv requires --design-system and --seismic-class": [*base, "--format", "members-csv"],
                "combinations-csv requires --live-load": [*trio, "--format", "combinations-csv"],
                "--roof-live-load, --roof-in-use, --storage and --parking-or-assembly need --live-load": [*trio, "--roof-live-load", "1"],
                "Load combinations need the design values": [*base, "--live-load", "2"],
                "at least 3 records; this suite has 2": [*trio[:len(base)], *trio[len(base) + 1:]],
                "need the design spectrum": [*base, "--design-system", "rc-special-moment-frame", "--seismic-class", "i"],
            }
            for message, options in cases.items():
                with self.subTest(message):
                    code, output, messages = self.run_command(*options)
                    self.assertEqual((code, output), (1, ""))
                    self.assertIn(message, messages)


if __name__ == "__main__":
    unittest.main()
