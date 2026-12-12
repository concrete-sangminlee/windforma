from importlib.util import find_spec
import json
from math import log10, pi
import unittest

from windforma.design_spectrum import (
    DEFAULT_PERIOD_FACTORS, MINIMUM_POINTS, POINTS_PER_DECADE, TARGET_DAMPING, TARGET_KEYS, design_spectrum, read_target,
    scale_factor, scaling_periods, scaling_range,
)
from windforma.time_history import (
    GRAVITY_M_S2, SCALING_TOLERANCE, SPECTRUM_POINTS_PER_PERIOD, analyze_ground_motion, newmark_history, read_ground_motion,
    response_spectrum, spectrum_scaling, spectrum_substeps,
)
from windforma.workspace_example import SEISMIC_MODEL, SEISMIC_RECORDS


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
TARGET = dict(zip(TARGET_KEYS, (0.5, 0.3, 5.0, *DEFAULT_PERIOD_FACTORS, 1.0)))


def target(**changes):
    return {**TARGET, **changes}


class TargetInputTests(unittest.TestCase):
    def test_target_needs_every_field_as_a_finite_number(self):
        self.assertEqual(read_target(target(sds_g=1)), target(sds_g=1.0))
        for damaged in ({k: v for k, v in TARGET.items() if k != "long_period_s"}, target(sds_g="0.5"), target(sd1_g=True),
                        target(required_ratio=float("nan")), {**TARGET, "damping": 0.05}, None):
            with self.assertRaisesRegex(ValueError, "finite numbers"):
                read_target(damaged)

    def test_target_values_must_describe_a_spectrum_and_a_range(self):
        for changes, message in (({"sds_g": 0}, "greater than zero"), ({"sd1_g": -0.1}, "greater than zero"),
                                 ({"long_period_s": 0.5}, "at least SD1/SDS = 0.6 s"),
                                 ({"lower_period_factor": 1.5}, "lower period factor below"),
                                 ({"lower_period_factor": 0}, "lower period factor below"),
                                 ({"required_ratio": 0.4}, "between 0.5 and 2"), ({"required_ratio": 2.5}, "between 0.5 and 2")):
            with self.assertRaisesRegex(ValueError, message):
                read_target(target(**changes))

    def test_scaling_range_spans_both_directions_within_limits(self):
        self.assertEqual(scaling_range(TARGET, {"x": 1.0, "y": 2.0}), (0.2, 3.0))
        self.assertEqual(scaling_range(TARGET, {"x": 1.23456789}), (0.246914, 1.85185))
        for periods in ({"x": 0.05}, {"x": 1.0, "y": 8.0}):
            with self.assertRaisesRegex(ValueError, "must lie within 0.02 s to 10 s"):
                scaling_range(TARGET, periods)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DesignSpectrumTests(unittest.TestCase):
    def test_branches_match_hand_values_and_join_at_the_corners(self):
        periods = [0.0, 0.06, 0.12, 0.3, 0.6, 1.0, 5.0, 10.0]
        expected = [0.2, 0.35, 0.5, 0.5, 0.5, 0.3, 0.06, 0.015]
        for value, hand in zip(design_spectrum(periods, 0.5, 0.3, 5.0), expected, strict=True):
            self.assertAlmostEqual(float(value), hand, delta=1e-12)
        for corner in (0.12, 0.6, 5.0):
            below, above = design_spectrum([corner * (1 - 1e-9), corner * (1 + 1e-9)], 0.5, 0.3, 5.0)
            self.assertAlmostEqual(float(below), float(above), delta=1e-8)

    def test_scaling_periods_are_dense_decimal_values_with_exact_ends(self):
        periods = scaling_periods(0.267486, 2.04791).tolist()
        self.assertEqual((periods[0], periods[-1]), (0.267486, 2.04791))
        self.assertGreaterEqual(len(periods), POINTS_PER_DECADE * log10(2.04791 / 0.267486))
        self.assertEqual(periods, [float(f"{period:.6g}") for period in periods])
        self.assertTrue(all(a < b for a, b in zip(periods, periods[1:])))
        self.assertEqual(len(scaling_periods(1.0, 1.2)), MINIMUM_POINTS)

    def test_factor_lifts_the_weakest_period_to_the_required_ratio(self):
        import numpy as np

        spectrum = np.array([4.0, 2.0, 1.0])
        goal = np.array([0.2, 0.3, 0.05])
        factor, index = scale_factor({"x": spectrum}, goal, 1.0, 10.0)
        self.assertEqual((factor, index), (1.5, 1))
        factor, index = scale_factor({"x": 3 * spectrum / 5, "y": 4 * spectrum / 5}, goal, 1.17, 10.0)
        self.assertAlmostEqual(factor, 1.17 * 1.5, delta=1e-12)
        self.assertEqual(index, 1)
        with self.assertRaisesRegex(ValueError, "scale factor of 150"):
            scale_factor({"x": spectrum}, 100 * goal, 1.0, 10.0)
        with self.assertRaisesRegex(ValueError, "no response"):
            scale_factor({"x": np.array([1.0, 0.0])}, goal[:2], 1.0, 10.0)

    def test_spectrum_resolves_peaks_between_record_samples(self):
        import numpy as np

        dt = 0.01
        record = np.array(read_ground_motion(SEISMIC_RECORDS["x"].read_bytes())["acceleration_m_s2"][:1201])
        periods, spectrum = response_spectrum(record, dt, TARGET_DAMPING)
        self.assertEqual(spectrum_substeps(len(record), dt, float(periods[0])), 8)
        refined = np.interp(np.arange((len(record) - 1) * 32 + 1) * (dt / 32), np.arange(len(record)) * dt, record)
        _, reference = response_spectrum(refined, dt / 32, TARGET_DAMPING)
        bound = 1 - np.cos(pi / SPECTRUM_POINTS_PER_PERIOD)
        self.assertLess(float(np.max(1 - spectrum / reference)), bound)
        self.assertLess(float(np.max(spectrum / reference - 1)), 1e-9)
        self.assertEqual(spectrum_substeps(60000, 0.02, 0.05), 8)

    def test_scaled_records_meet_the_target_everywhere_in_the_range(self):
        import numpy as np

        dt = 0.01
        records = {axis: np.array(read_ground_motion(path.read_bytes())["acceleration_m_s2"]) for axis, path in SEISMIC_RECORDS.items()}
        for chosen, combination in ((records, "srss"), ({"x": records["x"]}, "single_component")):
            fundamental = {axis: 1.2 + 0.1 * index for index, axis in enumerate(chosen)}
            scaling = spectrum_scaling(chosen, dt, target(required_ratio=1.17), fundamental)
            self.assertEqual(scaling["combination"], combination)
            lower, upper = scaling["period_range_s"]
            self.assertEqual((lower, upper), scaling_range(TARGET, fundamental))
            grid = scaling_periods(lower, upper)
            self.assertEqual(scaling["periods_checked"], len(grid))
            combined = np.sqrt(sum(response_spectrum(scaling["factor"] * values, dt, TARGET_DAMPING, grid)[1]**2
                                   for values in chosen.values()))
            ratio = combined / (1.17 * design_spectrum(grid, 0.5, 0.3, 5.0) * GRAVITY_M_S2)
            self.assertAlmostEqual(float(ratio.min()), 1.0, delta=1e-12)
            self.assertEqual(float(grid[int(np.argmin(ratio))]), scaling["controlling_period_s"])
            self.assertLess(abs(scaling["independent_ratio"] - 1), SCALING_TOLERANCE)
            shown = np.array(scaling["record_pseudo_acceleration_m_s2"]) / np.array(scaling["target_pseudo_acceleration_m_s2"])
            inside = (np.array(scaling["period_s"]) >= lower) & (np.array(scaling["period_s"]) <= upper)
            self.assertGreaterEqual(float(shown[inside].min()), 1.17 * (1 - 1e-12))

    def test_independent_integration_confirms_the_controlling_ordinate(self):
        import numpy as np

        dt = 0.01
        record = np.array(read_ground_motion(SEISMIC_RECORDS["x"].read_bytes())["acceleration_m_s2"])
        scaling = spectrum_scaling({"x": record}, dt, TARGET, {"x": 1.3})
        period = scaling["controlling_period_s"]
        omega = 2 * pi / period
        fine = dt / 40
        times = np.arange((len(record) - 1) * 40 + 1) * fine
        ground = np.interp(times, np.arange(len(record)) * dt, scaling["factor"] * record)
        history = newmark_history(np.array([[omega**2]]), np.array([1.0]), 2 * TARGET_DAMPING * omega, 0.0, -ground[:, None], fine,
                                  np.zeros(1))
        required = float(design_spectrum(period, 0.5, 0.3, 5.0)) * GRAVITY_M_S2
        self.assertAlmostEqual(omega**2 * float(np.max(np.abs(history))) / required, 1.0, delta=2e-3)


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class ScaledAnalysisTests(unittest.TestCase):
    def test_scaled_analysis_multiplies_the_linear_response_by_the_factor(self):
        records = {axis: path.read_bytes() for axis, path in SEISMIC_RECORDS.items()}
        plain = analyze_ground_motion(SEISMIC_MODEL.read_bytes(), records)
        scaled = analyze_ground_motion(SEISMIC_MODEL.read_bytes(), records, target=TARGET)
        scaling = scaled["spectrum_scaling"]
        self.assertNotIn("spectrum_scaling", plain)
        self.assertNotIn("spectrum_scaling", plain["checks"])
        self.assertTrue(scaled["verified"], scaled["checks"])
        self.assertTrue(scaled["checks"]["spectrum_scaling"])
        self.assertLess(scaled["errors"]["spectrum_scaling_relative"], SCALING_TOLERANCE)
        self.assertEqual(scaling["target"], {**TARGET, "damping_ratio": TARGET_DAMPING})
        modes = {axis: max(scaled["modes"], key=lambda mode: mode["effective_mass_ratio"][axis])["period_s"] for axis in "xy"}
        for axis in "xy":
            self.assertAlmostEqual(scaling["fundamental_period_s"][axis], modes[axis], delta=1e-9)
            component = scaled["excitation"]["components"][axis]
            self.assertAlmostEqual(component["scale"], scaling["factor"] * scaled["model"]["record_scale"][axis], delta=1e-12)
            self.assertAlmostEqual(component["peak_ground_acceleration_g"],
                                   scaling["factor"] * plain["excitation"]["components"][axis]["peak_ground_acceleration_g"], delta=1e-12)
        self.assertEqual(scaling["period_range_s"], list(scaling_range(TARGET, scaling["fundamental_period_s"])))
        self.assertEqual(scaled["model"], plain["model"])
        self.assertEqual(scaled["sha256"], plain["sha256"])
        for level, reference in zip(scaled["levels"], plain["levels"], strict=True):
            for quantity in ("peak_displacement_m", "peak_drift_ratio", "peak_story_shear_n"):
                for axis in "xy":
                    self.assertAlmostEqual(level[quantity][axis]["signed"], scaling["factor"] * reference[quantity][axis]["signed"],
                                           delta=1e-9 * abs(reference[quantity][axis]["signed"]) + 1e-12)

    def test_single_component_and_unreachable_targets(self):
        record = {"x": SEISMIC_RECORDS["x"].read_bytes()}
        model = json.dumps({**json.loads(SEISMIC_MODEL.read_bytes()), "record_scale": {"x": 1.0}}).encode()
        scaled = analyze_ground_motion(model, record, target=target(required_ratio=0.9))
        self.assertEqual(scaled["spectrum_scaling"]["combination"], "single_component")
        self.assertEqual(set(scaled["spectrum_scaling"]["fundamental_period_s"]), {"x"})
        self.assertTrue(scaled["verified"], scaled["checks"])
        with self.assertRaisesRegex(ValueError, "Check the units of the record"):
            analyze_ground_motion(model, record, target=target(sds_g=60.0, sd1_g=40.0))
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            analyze_ground_motion(model, record, target={"sds_g": 0.5})


if __name__ == "__main__":
    unittest.main()
