import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from math import cos, cosh, exp, pi, sin, sinh, sqrt
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from windforma import p_delta
from windforma.time_history import (
    GRAVITY_KEY, GRAVITY_M_S2, KIND, LIMITS, analyze_ground_motion, analyze_gust, building_frame, exact_history, history_csv,
    modal_recurrence, newmark_history, rayleigh, read_building, read_ground_motion, response_spectrum, spectrum_periods,
)
from windforma.workspace_example import (
    FRAME_LOADS, FRAME_MODEL, FRAME_SCHEDULE, GUST_HISTORY, GUST_RECORD, SEISMIC_MODEL, SEISMIC_RECORD, SEISMIC_RECORDS, TOWER,
)


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
SEISMIC = json.loads(SEISMIC_RECORD.read_bytes())
GUST = json.loads(GUST_HISTORY.read_bytes())
SMALL = {
    "schema_version": 1, "story_heights_m": [3.5, 3.2, 3.2], "story_mass_kg": [90000.0, 80000.0, 60000.0],
    "column_lines_x_m": [-5.0, 0.0, 5.0], "column_lines_y_m": [-4.0, 4.0], "youngs_modulus_pa": 30e9, "poisson_ratio": 0.2,
    "column_width_x_m": 0.5, "column_depth_y_m": 0.5, "beam_width_m": 0.3, "beam_depth_m": 0.5, "damping_ratio": 0.05,
    "modes": 6, "record_scale": {"x": 1.0}, "steps_per_sample": None,
}
AT2 = """PEER NGA STRONG MOTION DATABASE RECORD
Synthetic check, 1/01/2000, Station, 090
ACCELERATION TIME SERIES IN UNITS OF G
NPTS=   6, DT=   .0200 SEC,
  .1000000E-01  -.2000000E-01   .3000000E-01
  .0000000E+00   .5000000E-02  -.1000000E-02
"""
LEGACY = """PEER STRONG MOTION DATABASE RECORD
Synthetic check
ACCELERATION TIME HISTORY IN UNITS OF G
6    0.0200    NPTS, DT
  .1000000E-01  -.2000000E-01   .3000000E-01
  .0000000E+00   .5000000E-02  -.1000000E-02
"""
VALUES_G = [0.01, -0.02, 0.03, 0.0, 0.005, -0.001]


def pulse(step, samples, period, amplitude_g=0.2):
    rows = ["time_s,acceleration_g"]
    for k in range(samples):
        t = k * step
        rows.append(f"{t:.4f},{amplitude_g * sin(2 * pi * t / period) * min(1.0, t / period) if t <= 4 * period else 0:.8f}")
    return ("\n".join(rows) + "\n").encode()


def model(**changes):
    return json.dumps({**SMALL, **changes}).encode()


class GroundMotionFormatTests(unittest.TestCase):
    def test_csv_units_and_both_at2_headers_agree(self):
        rows = [f"{k * 0.02:.2f},{value}" for k, value in enumerate(VALUES_G)]
        in_g = read_ground_motion(("time_s,acceleration_g\n" + "\n".join(rows) + "\n").encode())
        metric = read_ground_motion(("time_s,acceleration_m_s2\n" + "\n".join(
            f"{k * 0.02:.2f},{value * GRAVITY_M_S2!r}" for k, value in enumerate(VALUES_G)) + "\n").encode())
        modern, legacy = read_ground_motion(AT2.encode()), read_ground_motion(LEGACY.encode())
        self.assertEqual((in_g["format"], modern["format"], legacy["format"]), ("csv", "peer_at2", "peer_at2"))
        for record in (in_g, metric, modern, legacy):
            self.assertAlmostEqual(record["dt_s"], 0.02, delta=1e-12)
            for value, expected in zip(record["acceleration_m_s2"], VALUES_G, strict=True):
                self.assertAlmostEqual(value, expected * GRAVITY_M_S2, delta=1e-12)
        self.assertEqual(modern["sha256"], sha256(AT2.encode()).hexdigest())

    def test_ambiguous_or_damaged_records_are_rejected(self):
        cases = {
            "equal steps": b"time_s,acceleration_g\n0,0.1\n0.02,0.2\n0.05,0.1\n",
            "time_s column": b"time_s,acceleration_g,acceleration_m_s2\n0,0.1,1\n0.02,0.2,2\n",
            "time_s column and": b"t,a\n0,0.1\n0.02,0.2\n",
            "line 3": b"time_s,acceleration_g\n0,0.1\n0.02,fast\n",
            "at least two": b"time_s,acceleration_g\n0,0.1\n",
            "no acceleration": b"time_s,acceleration_g\n0,0\n0.02,0\n0.04,0\n",
            "plain text": b"\xff\xfe\x00\x01",
            "promises 6": AT2.replace("  .0000000E+00   .5000000E-02  -.1000000E-02\n", "").encode(),
            "units of g": AT2.replace("IN UNITS OF G", "IN CM/S/S").encode(),
            "not a number": AT2.replace("-.1000000E-02", "missing").encode(),
            "finite samples": b"time_s,acceleration_g\n0,0.1\n0.02,nan\n",
        }
        for message, raw in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                read_ground_motion(raw)

    def test_building_model_validation(self):
        self.assertEqual(read_building(SEISMIC_MODEL.read_bytes())["modes"], 9)
        cases = {
            "version 1": {"schema_version": 2},
            "one height and one mass": {"story_mass_kg": [1.0, 2.0]},
            "increasing column line": {"column_lines_x_m": [0.0, 0.0, 5.0]},
            "positive and finite": {"beam_depth_m": 0},
            "damping ratio": {"damping_ratio": 1.0},
            "scale factor": {"record_scale": {"x": 0}},
            "scale factor for": {"record_scale": {"z": 1.0}},
            "whole numbers": {"steps_per_sample": 0},
            "whole numbers of": {"modes": 2.5},
            "P-Δ gravity factor": {GRAVITY_KEY: 0},
            "gravity factor as a positive number": {GRAVITY_KEY: "1"},
            "or leave the field out": {GRAVITY_KEY: True},
        }
        for message, changes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                read_building(model(**changes))
        with self.assertRaisesRegex(ValueError, "version 1"):
            read_building(json.dumps({**SMALL, "ramp_s": 1.0}).encode())
        self.assertEqual(read_building(SEISMIC_MODEL.read_bytes())[GRAVITY_KEY], 1.0)
        self.assertNotIn(GRAVITY_KEY, read_building(model()))
        self.assertEqual(read_building(model(**{GRAVITY_KEY: 1.2}))[GRAVITY_KEY], 1.2)


class RecordedHistoryTests(unittest.TestCase):
    def test_seismic_record_states_inputs_checks_and_consistent_peaks(self):
        self.assertEqual((SEISMIC["schema_version"], SEISMIC["kind"], SEISMIC["verified"]), (1, KIND, True))
        self.assertEqual(set(SEISMIC["checks"]), {"support_equilibrium", "story_shear_equilibrium", "diaphragm_kinematics",
                                                  "flexibility_reciprocity", "modal_frequencies", "p_delta_stiffness",
                                                  "newmark_solution", "time_step_accuracy", "member_equilibrium",
                                                  "member_envelope"})
        self.assertTrue(all(SEISMIC["checks"].values()))
        self.assertEqual(SEISMIC["sha256"]["model"], sha256(SEISMIC_MODEL.read_bytes()).hexdigest())
        for axis, path in SEISMIC_RECORDS.items():
            self.assertEqual(SEISMIC["sha256"][f"record_{axis}"], sha256(path.read_bytes()).hexdigest())
        self.assertLessEqual(SEISMIC["errors"]["newmark_relative"], LIMITS["solver_relative"])
        self.assertLessEqual(SEISMIC["errors"]["peak_relative"], LIMITS["peak_relative"])
        self.assertEqual(SEISMIC["stored_step_s"], SEISMIC["time_step_s"])
        times = SEISMIC["time_s"]
        for level in SEISMIC["levels"]:
            for axis, name in (("x", "ux_m"), ("y", "uy_m")):
                peak = level["peak_displacement_m"][axis]
                history = level["history"][name]
                self.assertEqual(max(map(abs, history)), abs(peak["signed"]))
                self.assertEqual(history[times.index(peak["time_s"])], peak["signed"])
        for axis in ("x", "y"):
            base = SEISMIC["base_shear_n"][axis]
            self.assertEqual(max(map(abs, base["history"])), abs(base["signed"]))
            self.assertEqual(abs(SEISMIC["levels"][0]["peak_story_shear_n"][axis]["signed"]), abs(base["signed"]))
            component = SEISMIC["excitation"]["components"][axis]
            self.assertAlmostEqual(max(map(abs, SEISMIC["ground_acceleration_m_s2"][axis])),
                                   component["peak_ground_acceleration_m_s2"], delta=1e-12)
        damping = SEISMIC["frame"]["damping"]
        self.assertAlmostEqual(damping["modal_ratios"][0], SEISMIC["model"]["damping_ratio"], delta=1e-9)
        self.assertAlmostEqual(damping["anchor_periods_s"][0], SEISMIC["modes"][0]["period_s"], delta=1e-9)

    def test_seismic_record_states_the_gravity_it_carries(self):
        gravity = SEISMIC["p_delta"]
        masses = [level["mass_kg"] for level in SEISMIC["levels"]]
        self.assertEqual(gravity["gravity_load_factor"], SEISMIC["model"][GRAVITY_KEY])
        self.assertEqual(gravity["floor_load_n"], [mass * GRAVITY_M_S2 for mass in masses])
        self.assertAlmostEqual(gravity["total_load_n"], sum(masses) * GRAVITY_M_S2, delta=1e-6)
        self.assertEqual([row["load_above_n"] for row in gravity["stories"]],
                         [sum(gravity["floor_load_n"][k:]) for k in range(len(masses))])
        self.assertEqual(gravity["column_load_share"], {"x": [0.25, 0.5, 0.25], "y": [0.25, 0.5, 0.25]})
        self.assertLessEqual(SEISMIC["errors"]["p_delta_relative"], LIMITS["solver_relative"])
        self.assertLess(SEISMIC["errors"]["newmark_relative"], 1e-9)
        self.assertAlmostEqual(gravity["period_ratio"], SEISMIC["modes"][0]["period_s"] / gravity["first_order_period_s"][0], delta=1e-12)
        self.assertGreater(gravity["period_ratio"], 1.005)
        largest = gravity["largest_stability_coefficient"]
        values = [row["stability_coefficient"][axis] for row in gravity["stories"] for axis in ("x", "y")]
        self.assertEqual(largest["value"], max(values))
        self.assertTrue(all(0 < value < gravity["negligible_below"] for value in values))
        self.assertGreater(gravity["critical_load_factor"], 1 / largest["value"] * 0.9)
        self.assertEqual((gravity["negligible_below"], gravity["largest_code_limit"]), (0.10, 0.25))

    def test_response_spectrum_rises_above_the_peak_ground_acceleration(self):
        spectrum = SEISMIC["response_spectrum"]
        self.assertEqual(len(spectrum["period_s"]), 80)
        self.assertEqual(spectrum["damping_ratio"], SEISMIC["model"]["damping_ratio"])
        for axis in ("x", "y"):
            ground = SEISMIC["excitation"]["components"][axis]["peak_ground_acceleration_m_s2"]
            self.assertGreater(spectrum["pseudo_acceleration_m_s2"][axis][0], 0.95 * ground)
            self.assertLess(spectrum["pseudo_acceleration_m_s2"][axis][-1], 0.5 * ground)
            self.assertGreater(max(spectrum["pseudo_acceleration_m_s2"][axis]), 1.5 * ground)

    def test_gust_record_starts_from_the_scaled_static_solution(self):
        self.assertEqual((GUST["kind"], GUST["verified"], GUST["excitation"]["type"]), (KIND, True, "wind_gust"))
        self.assertEqual(GUST["sha256"]["wind_record"], sha256(GUST_RECORD.read_bytes()).hexdigest())
        self.assertEqual(GUST["sha256"]["model"], sha256(FRAME_MODEL.read_bytes()).hexdigest())
        roof = GUST["levels"][-1]["history"]
        for axis, name in (("x", "ux_m"), ("y", "uy_m")):
            static = GUST["mean_load_response"]["roof_displacement_m"][axis]
            self.assertAlmostEqual(roof[name][0], GUST["load_factor"][0] * static, delta=1e-9 * abs(static))
            statistics = GUST["roof_statistics"][axis]
            self.assertAlmostEqual(statistics["mean_m"], GUST["excitation"]["mean_load_factor"] * static, delta=0.02 * abs(static))
            self.assertGreater(abs(statistics["peak_m"]), abs(statistics["mean_m"]) + 2 * statistics["standard_deviation_m"])

    def test_history_table_lists_every_level_and_center_drift(self):
        rows = list(csv.DictReader(StringIO(history_csv(SEISMIC))))
        self.assertEqual(len(rows), len(SEISMIC["levels"]) * len(SEISMIC["time_s"]))
        samples = len(SEISMIC["time_s"])
        peak = SEISMIC["levels"][0]["peak_displacement_m"]["x"]
        index = SEISMIC["time_s"].index(peak["time_s"])
        first, second = rows[index], rows[samples + index]
        self.assertEqual((first["story_id"], float(first["ux_m"])), ("L01", peak["signed"]))
        self.assertAlmostEqual(float(first["center_drift_x_ratio"]), peak["signed"] / SEISMIC["levels"][0]["height_m"], delta=1e-15)
        self.assertAlmostEqual(float(second["center_drift_x_ratio"]),
                               (float(second["ux_m"]) - peak["signed"]) / SEISMIC["levels"][1]["height_m"], delta=1e-15)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class ClosedFormTests(unittest.TestCase):
    def march(self, omega, ratio, dt, steps, load, start=0.0):
        import numpy as np

        (a, b, c, d), (a1, b1, c1, d1) = modal_recurrence(np.array([omega]), np.array([ratio]), dt)
        q, v = np.array([start]), np.zeros(1)
        for step in range(steps):
            before, after = load(step * dt), load((step + 1) * dt)
            q, v = a * q + b * v + c * before + d * after, a1 * q + b1 * v + c1 * before + d1 * after
        return float(q[0]), float(v[0])

    def test_recurrence_reproduces_free_step_and_ramp_solutions(self):
        omega, ratio, dt, steps = 7.0, 0.05, 0.03, 40
        damped, t = omega * sqrt(1 - ratio**2), dt * steps
        decay, s, c = exp(-ratio * omega * t), sin(damped * t), cos(damped * t)
        free = decay * (c + ratio / sqrt(1 - ratio**2) * s)
        free_rate = -decay * omega / sqrt(1 - ratio**2) * s
        step = (1 - free) / omega**2
        ramp = (t - 2 * ratio / omega + decay * (2 * ratio / omega * c + (2 * ratio**2 - 1) / damped * s)) / omega**2
        q, v = self.march(omega, ratio, dt, steps, lambda t: 0.0, 1.0)
        self.assertAlmostEqual(q, free, delta=1e-12)
        self.assertAlmostEqual(v, free_rate, delta=1e-11)
        self.assertAlmostEqual(self.march(omega, ratio, dt, steps, lambda t: 1.0)[0], step, delta=1e-13)
        self.assertAlmostEqual(self.march(omega, ratio, dt, steps, lambda t: t)[0], ramp, delta=1e-13)

    def test_recurrence_handles_critical_and_over_damped_modes(self):
        omega, dt, steps = 5.0, 0.04, 25
        t = dt * steps
        critical = exp(-omega * t) * (1 + omega * t)
        self.assertAlmostEqual(self.march(omega, 1.0, dt, steps, lambda t: 0.0, 1.0)[0], critical, delta=1e-7)
        ratio = 1.6
        root = sqrt(ratio**2 - 1)
        over = exp(-ratio * omega * t) * (cosh(omega * root * t) + ratio / root * sinh(omega * root * t))
        self.assertAlmostEqual(self.march(omega, ratio, dt, steps, lambda t: 0.0, 1.0)[0], over, delta=1e-12)

    def test_rayleigh_damping_meets_the_ratio_at_both_anchors(self):
        omega, ratio = 4.6, 0.03
        alpha, beta = rayleigh(omega, ratio)
        for anchor in (omega, 5 * omega):
            self.assertAlmostEqual(alpha / (2 * anchor) + beta * anchor / 2, ratio, delta=1e-15)
        between = 2.2 * omega
        self.assertLess(alpha / (2 * between) + beta * between / 2, ratio)

    def test_newmark_converges_to_the_exact_solution_at_second_order(self):
        import numpy as np

        stiffness = np.array([[900.0, -300.0], [-300.0, 400.0]])
        mass = np.array([2.0, 1.5])
        root = np.sqrt(mass)
        values, vectors = np.linalg.eigh(stiffness / root[:, None] / root)
        omega, shapes = np.sqrt(values), vectors / root[:, None]
        alpha, beta = rayleigh(float(omega[0]), 0.04)
        start = np.linalg.solve(stiffness, [0.0, 20.0])
        errors = []
        for dt in (0.02, 0.01, 0.005):
            times = np.arange(0, 3 + dt / 2, dt)
            forcing = np.stack((50 * np.sin(6 * times), 20 * np.cos(11 * times)), axis=1)
            exact, ratios = exact_history(omega, shapes, mass, alpha, beta, forcing, dt, start)
            errors.append(np.max(np.abs(newmark_history(stiffness, mass, alpha, beta, forcing, dt, start) - exact)))
        self.assertAlmostEqual(ratios[0], 0.04, delta=1e-12)
        self.assertAlmostEqual(errors[0] / errors[1], 4, delta=0.5)
        self.assertAlmostEqual(errors[1] / errors[2], 4, delta=0.3)
        fine = np.arange(0, 3 + 1e-9, 0.02 / 64)
        reference, _ = exact_history(omega, shapes, mass, alpha, beta,
                                     np.stack((50 * np.sin(6 * fine), 20 * np.cos(11 * fine)), axis=1), 0.02 / 64, start)
        coarse = np.arange(0, 3 + 0.01, 0.02)
        sampled, _ = exact_history(omega, shapes, mass, alpha, beta,
                                   np.stack((50 * np.sin(6 * coarse), 20 * np.cos(11 * coarse)), axis=1), 0.02, start)
        self.assertLess(np.max(np.abs(sampled - reference[::64])), 1e-2 * np.max(np.abs(reference)))

    def test_solver_agreement_is_relative_only_where_a_floor_moves(self):
        import numpy as np

        from windforma.time_history import trace_error

        floors = np.array([1e-9, 1e-9, 1e-10])
        expected = np.array([[0.0, 0.0, 0.0], [0.1, 2e-3, 2e-18], [-0.05, 4e-3, -3e-18]])
        noise = np.array([[0.0, 0.0, 0.0], [1e-9, -2e-12, 5e-17], [0.0, 0.0, 0.0]])
        relative, passed = trace_error(expected, expected + noise, floors)
        self.assertAlmostEqual(relative, 1e-8, delta=1e-12)
        self.assertTrue(passed)
        relative, passed = trace_error(expected, expected + noise * [1.0, 1.0, 1e7], floors)
        self.assertAlmostEqual(relative, 1e-8, delta=1e-12)
        self.assertFalse(passed)
        relative, passed = trace_error(expected, expected + noise * [200.0, 1.0, 1.0], floors)
        self.assertAlmostEqual(relative, 2e-6, delta=1e-10)
        self.assertFalse(passed)
        self.assertEqual(trace_error(np.zeros((3, 3)), np.zeros((3, 3)), floors), (0.0, True))

    def test_spectrum_periods_are_decimal_values_on_a_logarithmic_grid(self):
        periods = spectrum_periods().tolist()
        self.assertEqual((len(periods), periods[0], periods[-1]), (80, 0.05, 6.0))
        self.assertEqual(periods, [float(f"{period:.6g}") for period in periods])
        self.assertEqual(periods, SEISMIC["response_spectrum"]["period_s"])
        ratio = (6.0 / 0.05) ** (1 / 79)
        for shorter, longer in zip(periods, periods[1:]):
            self.assertAlmostEqual(longer / shorter, ratio, delta=2e-5)

    def test_response_spectrum_matches_fine_step_integration(self):
        import numpy as np

        dt, ratio = 0.01, 0.05
        record = np.array(read_ground_motion(SEISMIC_RECORDS["x"].read_bytes())["acceleration_m_s2"][:1201])
        periods, spectrum = response_spectrum(record, dt, ratio)
        self.assertEqual((periods[0], periods[-1]), (0.05, 6.0))
        fine = dt / 40
        times = np.arange(0, dt * (len(record) - 1) + fine / 2, fine)
        ground = np.interp(times, np.arange(len(record)) * dt, record)
        for index in (12, 40, 66):
            omega = 2 * pi / periods[index]
            stiffness, mass = np.array([[omega**2]]), np.array([1.0])
            history = newmark_history(stiffness, mass, 2 * ratio * omega, 0.0, -ground[:, None], fine, np.zeros(1))
            self.assertAlmostEqual(spectrum[index], omega**2 * np.max(np.abs(history)), delta=2e-3 * spectrum[index])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class GeometricStiffnessTests(unittest.TestCase):
    def test_column_shares_follow_tributary_widths_and_keep_the_plan_centre(self):
        self.assertEqual(p_delta.line_shares([0.0, 2.0, 10.0]), [0.1, 0.5, 0.4])
        self.assertEqual(p_delta.line_shares([-4.0, 4.0]), [0.5, 0.5])
        frame, _ = building_frame(read_building(model(column_lines_x_m=[-7.0, -5.0, 0.0, 6.0], column_lines_y_m=[-4.0, 1.0, 4.0])))
        shares = p_delta.column_shares(frame)
        self.assertAlmostEqual(sum(shares), 1, delta=1e-15)
        for direction in (0, 1):
            self.assertAlmostEqual(sum(share * offset[direction] for share, offset in zip(shares, frame.offsets(), strict=True)), 0,
                                   delta=1e-14)

    def test_story_weights_assemble_into_the_hand_geometric_stiffness(self):
        import numpy as np

        frame, _ = building_frame(read_building(model()))
        loads = [mass * GRAVITY_M_S2 for mass in SMALL["story_mass_kg"]]
        self.assertEqual(p_delta.story_loads(loads).tolist(), [sum(loads), loads[1] + loads[2], loads[2]])
        matrix = p_delta.geometric_stiffness(frame, loads)
        plan = np.diag([1.0, 1.0, 0.25 * 25 * 2 + 16])
        first, second, third = (load / height for load, height in zip(p_delta.story_loads(loads), SMALL["story_heights_m"]))
        expected = np.zeros((9, 9))
        expected[0:3, 0:3], expected[3:6, 3:6], expected[6:9, 6:9] = (first + second) * plan, (second + third) * plan, third * plan
        expected[0:3, 3:6] = expected[3:6, 0:3] = -second * plan
        expected[3:6, 6:9] = expected[6:9, 3:6] = -third * plan
        np.testing.assert_allclose(matrix, expected, rtol=1e-14, atol=1e-9)
        sway = np.tile([1.0, 0.0, 0.0], 3)
        np.testing.assert_allclose(matrix @ sway, [first, 0, 0, 0, 0, 0, 0, 0, 0], atol=1e-9)

    def test_shear_building_gives_the_closed_form_coefficients_and_buckling_load(self):
        import numpy as np

        heights, weights = [4.0, 3.0], [600e3, 400e3]
        sway = {"x": (5e7, 3e7), "y": (8e7, 2e7)}
        frame = SimpleNamespace(zs=[4.0, 7.0], heights=heights, ids=["L01", "L02"], xs=[-3.0, 3.0], ys=[-2.0, 0.0, 6.0])
        elastic = np.zeros((6, 6))
        for d, (lower, upper) in enumerate((*sway.values(), (9e9, 7e9))):
            elastic[np.ix_([d, 3 + d], [d, 3 + d])] = [[lower + upper, -upper], [-upper, upper]]
        above = [1000e3, 400e3]
        coefficients = p_delta.stability_coefficients(frame, elastic, weights, [70e3, 130e3])
        for axis, stiffness in sway.items():
            for k in (0, 1):
                self.assertAlmostEqual(coefficients[axis][k], above[k] / (stiffness[k] * heights[k]), delta=1e-15)
        geometric = np.zeros((6, 6))
        for d in (0, 1):
            lower, upper = above[0] / heights[0], above[1] / heights[1]
            geometric[np.ix_([d, 3 + d], [d, 3 + d])] = [[lower + upper, -upper], [-upper, upper]]
        largest = max(float(coefficients[axis].max()) for axis in sway)
        self.assertAlmostEqual(p_delta.critical_load_factor(elastic, geometric), 1 / largest, delta=1e-9 / largest)
        mass = np.array([50e3, 50e3, 1e6, 40e3, 40e3, 8e5])
        stiffness, omega, shapes, factor = p_delta.effective_system(elastic, geometric, mass)
        np.testing.assert_allclose(stiffness, elastic - geometric)
        np.testing.assert_allclose(shapes.T @ (mass[:, None] * shapes), np.eye(6), atol=1e-12)
        self.assertLess(omega[0], np.sqrt(np.linalg.eigvalsh(elastic / np.sqrt(mass)[:, None] / np.sqrt(mass))[0]))
        with self.assertRaisesRegex(ValueError, "unstable under this gravity load: it buckles sideways at 0.99 times"):
            p_delta.effective_system(elastic, factor / 0.99 * geometric, mass)
        report = p_delta.summary(frame, weights, coefficients, factor, omega * 1.1, omega)
        self.assertEqual((report["largest_stability_coefficient"]["story"], report["largest_stability_coefficient"]["axis"]), ("L02", "y"))
        self.assertAlmostEqual(report["period_ratio"], 1.1, delta=1e-12)
        self.assertEqual([row["load_above_n"] for row in report["stories"]], above)
        self.assertEqual(report["column_load_share"], {"x": [0.5, 0.5], "y": [0.125, 0.5, 0.375]})


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class OpenSeesTimeHistoryTests(unittest.TestCase):
    def test_bundled_ground_motion_reproduces_the_record(self):
        report = analyze_ground_motion(SEISMIC_MODEL.read_bytes(), {axis: path.read_bytes() for axis, path in SEISMIC_RECORDS.items()},
                                       drift_limit_pct="1.5")
        self.assertTrue(report["verified"])
        self.assertEqual(report["sha256"], SEISMIC["sha256"])
        self.assertEqual((report["steps_per_sample"], report["time_s"]), (SEISMIC["steps_per_sample"], SEISMIC["time_s"]))
        self.assertEqual(report["drift_check"]["limit_pct"], 1.5)
        for mode, saved in zip(report["modes"], SEISMIC["modes"], strict=True):
            self.assertAlmostEqual(mode["period_s"], saved["period_s"], delta=1e-9)
        for level, saved in zip(report["levels"], SEISMIC["levels"], strict=True):
            for quantity, scale in (("peak_displacement_m", 1e-9), ("peak_drift_ratio", 1e-10), ("peak_acceleration_m_s2", 1e-6),
                                    ("peak_story_shear_n", 1e-2)):
                for axis in ("x", "y"):
                    self.assertAlmostEqual(level[quantity][axis]["signed"], saved[quantity][axis]["signed"], delta=scale)
        self.assertEqual(report["response_spectrum"]["period_s"], SEISMIC["response_spectrum"]["period_s"])
        for axis in ("x", "y"):
            for value, saved in zip(report["response_spectrum"]["pseudo_acceleration_m_s2"][axis],
                                    SEISMIC["response_spectrum"]["pseudo_acceleration_m_s2"][axis], strict=True):
                self.assertAlmostEqual(value, saved, delta=1e-9)

    def test_one_story_frame_softens_by_the_textbook_p_delta_ratio(self):
        story = {"story_heights_m": [4.0], "story_mass_kg": [400000.0], "modes": 3, "column_width_x_m": 0.3, "column_depth_y_m": 0.3}
        record = {"x": pulse(0.02, 301, 0.5)}
        first = analyze_ground_motion(model(**story), record)
        second = analyze_ground_motion(model(**story, **{GRAVITY_KEY: 1.0}), record)
        self.assertTrue(second["verified"], second["checks"])
        self.assertNotIn("p_delta", first)
        self.assertNotIn("p_delta_stiffness", first["checks"])
        gravity = second["p_delta"]
        coefficient = gravity["stories"][0]["stability_coefficient"]
        self.assertGreater(min(coefficient.values()), 0.04)
        directions = {mode["direction"]: mode["period_s"] for mode in second["modes"]}
        before = {mode["direction"]: mode["period_s"] for mode in first["modes"]}
        for axis in ("x", "y"):
            self.assertAlmostEqual(directions[axis] / before[axis], 1 / sqrt(1 - coefficient[axis]), delta=1e-9)
        self.assertAlmostEqual(gravity["critical_load_factor"], 1 / max(coefficient.values()), delta=1e-9)
        self.assertEqual(gravity["first_order_period_s"][0], first["modes"][0]["period_s"])
        self.assertEqual(gravity["total_load_n"], 400000.0 * GRAVITY_M_S2)
        damping = second["frame"]["damping"]
        self.assertAlmostEqual(damping["anchor_periods_s"][0], second["modes"][0]["period_s"], delta=1e-12)
        self.assertAlmostEqual(damping["modal_ratios"][0], 0.05, delta=1e-9)

    def test_gravity_adds_its_shear_to_the_columns_under_a_lateral_load(self):
        import numpy as np
        import openseespy.opensees as ops

        from windforma.frame_analysis import solve_static, transfer_loads
        from windforma.time_history import condensed_system, reference_pattern

        frame, stories = building_frame(read_building(model(story_heights_m=[4.0], story_mass_kg=[400000.0], modes=3)))
        weight = [400000.0 * GRAVITY_M_S2]
        pattern = reference_pattern(frame, stories)
        loads, _ = transfer_loads(frame, pattern)
        try:
            flexibility = solve_static(ops, frame, loads)[5]
            ops.wipe()
            state, shears = p_delta.loaded_sway(ops, frame, weight, loads)
        finally:
            ops.wipe()
        elastic = condensed_system(frame, flexibility)[0]
        force = weight[0]
        for d in (0, 1):
            softened = elastic[d, d] - weight[0] / 4.0
            self.assertAlmostEqual(state[d], force / softened, delta=1e-9 * force / softened)
            self.assertAlmostEqual(shears[0, d], force + weight[0] * state[d] / 4.0, delta=1e-6 * force)
            self.assertGreater(shears[0, d], 1.005 * force)
        self.assertLess(p_delta.sway_error(frame, elastic, elastic - p_delta.geometric_stiffness(frame, weight), loads, state, shears,
                                           (1e-9, 1e-9, 1e-10)), 1e-9)
        self.assertGreater(p_delta.sway_error(frame, elastic, elastic, loads, state, shears, (1e-9, 1e-9, 1e-10)), 1e-3)
        self.assertEqual(np.shape(shears), (1, 2))

    def test_uneven_column_lines_twist_and_still_match_the_independent_solution(self):
        skew = {"column_lines_x_m": [-7.0, -5.0, 0.0, 6.0], "column_lines_y_m": [-4.0, 1.0, 4.0], "record_scale": {"x": 1.0, "y": 1.0},
                "modes": 9, GRAVITY_KEY: 1.5}
        report = analyze_ground_motion(model(**skew), {"x": pulse(0.02, 301, 0.5), "y": pulse(0.02, 301, 0.7)})
        self.assertTrue(report["verified"], report["checks"])
        self.assertGreater(max(map(abs, report["levels"][-1]["history"]["rz_rad"])), 1e-6)
        self.assertEqual({mode["direction"] for mode in report["modes"]}, {"x", "y", "torsion"})
        self.assertLessEqual(report["errors"]["modal_frequency_relative"], 1e-9)
        self.assertLessEqual(report["errors"]["p_delta_relative"], 1e-9)
        self.assertEqual(report["p_delta"]["gravity_load_factor"], 1.5)

    def test_heavier_gravity_softens_further_until_the_frame_buckles(self):
        soft = {"column_width_x_m": 0.25, "column_depth_y_m": 0.25, "beam_width_m": 0.2, "beam_depth_m": 0.3}
        record = {"x": pulse(0.02, 301, 0.5)}
        once = analyze_ground_motion(model(**soft, **{GRAVITY_KEY: 1.0}), record)
        twice = analyze_ground_motion(model(**soft, **{GRAVITY_KEY: 2.0}), record)
        self.assertTrue(once["verified"] and twice["verified"])
        for single, double in zip(once["p_delta"]["stories"], twice["p_delta"]["stories"], strict=True):
            for axis in ("x", "y"):
                self.assertAlmostEqual(double["stability_coefficient"][axis], 2 * single["stability_coefficient"][axis], delta=1e-12)
        self.assertAlmostEqual(twice["p_delta"]["critical_load_factor"], once["p_delta"]["critical_load_factor"] / 2, delta=1e-9)
        self.assertGreater(twice["modes"][0]["period_s"], once["modes"][0]["period_s"])
        self.assertGreater(once["p_delta"]["largest_stability_coefficient"]["value"], 0.05)
        limit = once["p_delta"]["critical_load_factor"]
        with self.assertRaisesRegex(ValueError, "unstable under this gravity load"):
            analyze_ground_motion(model(**soft, **{GRAVITY_KEY: 1.01 * limit}), record)

    def test_symmetric_frame_moves_only_along_the_shaken_axis(self):
        report = analyze_ground_motion(model(), {"x": pulse(0.02, 301, 0.5)})
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(set(report["excitation"]["components"]), {"x"})
        self.assertEqual(set(report["ground_acceleration_m_s2"]), {"x"})
        roof = report["levels"][-1]
        self.assertGreater(abs(roof["peak_displacement_m"]["x"]["signed"]), 1e-3)
        self.assertLess(abs(roof["peak_displacement_m"]["y"]["signed"]), 1e-12)
        self.assertLess(max(map(abs, roof["history"]["rz_rad"])), 1e-13)
        self.assertLess(report["errors"]["newmark_relative"], 1e-9)
        self.assertNotIn("drift_check", report)
        doubled = analyze_ground_motion(model(record_scale={"x": -2.0}), {"x": pulse(0.02, 301, 0.5)})
        self.assertAlmostEqual(doubled["levels"][-1]["peak_displacement_m"]["x"]["signed"],
                               -2 * roof["peak_displacement_m"]["x"]["signed"], delta=1e-9)
        self.assertAlmostEqual(doubled["excitation"]["components"]["x"]["peak_ground_acceleration_g"],
                               2 * report["excitation"]["components"]["x"]["peak_ground_acceleration_g"], delta=1e-12)

    def test_coarse_steps_fail_the_accuracy_check_but_not_the_solver_check(self):
        record = pulse(0.08, 76, 0.5)
        coarse = analyze_ground_motion(model(steps_per_sample=1), {"x": record})
        self.assertFalse(coarse["verified"])
        self.assertTrue(coarse["checks"]["newmark_solution"])
        self.assertFalse(coarse["checks"]["time_step_accuracy"])
        self.assertGreater(coarse["errors"]["peak_relative"], LIMITS["peak_relative"])
        automatic = analyze_ground_motion(model(), {"x": record})
        self.assertTrue(automatic["verified"], automatic["checks"])
        self.assertGreater(automatic["steps_per_sample"], 1)
        self.assertAlmostEqual(automatic["time_step_s"] * automatic["steps_per_sample"], 0.08, delta=1e-12)

    def test_automatic_step_halves_until_the_independent_solutions_agree(self):
        record = pulse(0.08, 76, 0.5)
        with patch("windforma.time_history.POINTS_PER_PERIOD", 3):
            refined = analyze_ground_motion(model(), {"x": record})
            with patch("windforma.time_history.MAX_REFINEMENTS", 0):
                coarse = analyze_ground_motion(model(), {"x": record})
        self.assertFalse(coarse["checks"]["time_step_accuracy"])
        self.assertNotIn("time_step_refinements", coarse)
        self.assertTrue(refined["verified"], refined["checks"])
        self.assertEqual((refined["time_step_refinements"], refined["steps_per_sample"]), (1, 2 * coarse["steps_per_sample"]))
        self.assertLess(refined["errors"]["peak_relative"], LIMITS["peak_relative"])
        self.assertNotIn("time_step_refinements", analyze_ground_motion(model(), {"x": record}))
        self.assertNotIn("time_step_refinements", SEISMIC)

    def test_records_must_match_the_scaled_directions(self):
        with self.assertRaisesRegex(ValueError, "one ground motion file for each direction"):
            analyze_ground_motion(model(), {"x": pulse(0.02, 50, 0.5), "y": pulse(0.02, 50, 0.5)})
        with self.assertRaisesRegex(ValueError, "same time step"):
            analyze_ground_motion(model(record_scale={"x": 1.0, "y": 1.0}), {"x": pulse(0.02, 50, 0.5), "y": pulse(0.02, 60, 0.5)})
        with self.assertRaisesRegex(ValueError, "analysis steps"):
            analyze_ground_motion(model(steps_per_sample=4000), {"x": pulse(0.02, 50, 0.5)})

    def test_steady_wind_holds_the_static_solution(self):
        steady = ("time_s,along_wind_m_s\n" + "\n".join(f"{k * 0.5:.1f},20" for k in range(9)) + "\n").encode()
        report = analyze_gust(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(), steady)
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(report["excitation"]["turbulence_intensity"], 0)
        for axis, name in (("x", "ux_m"), ("y", "uy_m")):
            static = report["mean_load_response"]["roof_displacement_m"][axis]
            for value in report["levels"][-1]["history"][name]:
                self.assertAlmostEqual(value, static, delta=1e-9 * abs(static))
            self.assertAlmostEqual(report["roof_statistics"][axis]["standard_deviation_m"], 0, delta=1e-12)

    def test_gust_excerpt_matches_the_bundled_record_start(self):
        lines = GUST_RECORD.read_bytes().splitlines(keepends=True)
        report = analyze_gust(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                              b"".join(lines[:42]), drift_limit_pct="0.25")
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(report["steps_per_sample"], GUST["steps_per_sample"])
        self.assertEqual(report["drift_check"]["exceeded_count"], 0)
        with self.assertRaisesRegex(ValueError, "positive mean"):
            analyze_gust(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                         b"".join(lines[:42]).replace(b",2", b",-2"))


if __name__ == "__main__":
    unittest.main()
