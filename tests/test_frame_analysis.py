import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
import unittest

from windforma.drift_check import DriftLimitError
from windforma.frame_analysis import (
    Frame, analyze_frame, applied_resultant, drift_assessment, frame_history_csv, member_csv, modal_rows, read_frame_model,
    solve_modes, solve_static, transfer_loads,
)
from windforma.workspace_example import FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, TOWER


MODEL = FRAME_MODEL.read_bytes()
RECORD = json.loads(FRAME_RECORD.read_bytes())
HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
SMALL = {
    "schema_version": 1, "column_lines_x_m": [0.0, 5.0, 12.0], "column_lines_y_m": [-2.0, 4.0],
    "youngs_modulus_pa": 30e9, "poisson_ratio": 0.2, "column_width_x_m": 0.7, "column_depth_y_m": 0.4,
    "beam_width_m": 0.3, "beam_depth_m": 0.6, "mass_kg_by_story": {"first": 90000.0, "second": 60000.0},
    "first_mode_damping_ratio": 0.02, "ramp_s": 0.5, "duration_s": 2.0, "time_steps": 200, "modes": 6,
}
STORIES = [
    {"id": "first", "node_xyz_m": (1.0, 0.5, 3.5), "imported_at_node": [40e3, -15e3, 6e3, 9e3, -12e3, 30e3]},
    {"id": "second", "node_xyz_m": (2.0, -1.0, 8.0), "imported_at_node": [55e3, 25e3, -20e3, -7e3, 16e3, -18e3]},
]


def beam_stiffness(young, shear, area, torsion, inertia_y, inertia_z, length):
    import numpy as np

    k = np.zeros((12, 12))
    for stiffness, first, second in ((young * area / length, 0, 6), (shear * torsion / length, 3, 9)):
        k[first, first] = k[second, second] = stiffness
        k[first, second] = k[second, first] = -stiffness
    for inertia, sign, dofs in ((inertia_z, 1, (1, 5, 7, 11)), (inertia_y, -1, (2, 4, 8, 10))):
        a = sign * 6 * length
        block = young * inertia / length**3 * np.array([
            [12, a, -12, a], [a, 4 * length**2, -a, 2 * length**2], [-12, -a, 12, -a], [a, 2 * length**2, -a, 4 * length**2]])
        k[np.ix_(dofs, dofs)] += block
    return k


def global_stiffness(start, end, vecxz, *section):
    import numpy as np

    axis = np.subtract(end, start)
    length = float(np.linalg.norm(axis))
    x = axis / length
    y = np.cross(vecxz, x)
    y /= np.linalg.norm(y)
    rotation = np.array([x, y, np.cross(x, y)])
    transform = np.kron(np.eye(4), rotation)
    return transform.T @ beam_stiffness(*section, length) @ transform


def direct_stiffness(frame, loads):
    import numpy as np

    model, sections = frame.model, frame.sections
    young, shear = model["youngs_modulus_pa"], sections["shear_modulus_pa"]
    column, beam = sections["column"], sections["beam"]
    levels = len(frame.zs)
    position = {(k, i, j): (frame.xs[i], frame.ys[j], z) for k, z in enumerate((0.0, *frame.zs)) for i, j in frame.lines}
    index = {key: 6 * n for n, key in enumerate(position)}
    full = np.zeros((6 * len(position), 6 * len(position)))

    def add(a, b, vecxz, *section):
        dofs = [*range(index[a], index[a] + 6), *range(index[b], index[b] + 6)]
        full[np.ix_(dofs, dofs)] += global_stiffness(position[a], position[b], vecxz, young, shear, *section)

    for k in range(1, levels + 1):
        for i, j in frame.lines:
            add((k - 1, i, j), (k, i, j), (1., 0., 0.), column["area_m2"], column["torsion_constant_m4"],
                column["inertia_for_x_sway_m4"], column["inertia_for_y_sway_m4"])
            for other in ((i + 1, j), (i, j + 1)):
                if (k, *other) in position:
                    add((k, i, j), (k, *other), (0., 0., 1.), beam["area_m2"], beam["torsion_constant_m4"],
                        beam["inertia_vertical_bending_m4"], beam["inertia_lateral_bending_m4"])
    reduced = 3 * levels + 3 * levels * len(frame.lines)
    constraint = np.zeros((full.shape[0], reduced))
    force = np.zeros(reduced)
    free = 3 * levels
    for k in range(1, levels + 1):
        master = 3 * (k - 1)
        force[master:master + 3] = loads["diaphragm"][k - 1]
        for (i, j), vertical in zip(frame.lines, loads["column_vertical"][k - 1], strict=True):
            row = index[(k, i, j)]
            dx, dy = frame.xs[i] - frame.center[0], frame.ys[j] - frame.center[1]
            constraint[row, master], constraint[row, master + 2] = 1., -dy
            constraint[row + 1, master + 1], constraint[row + 1, master + 2] = 1., dx
            constraint[row + 5, master + 2] = 1.
            for offset, dof in enumerate((2, 3, 4)):
                constraint[row + dof, free + offset] = 1.
            force[free] = vertical
            free += 3
    stiffness = constraint.T @ full @ constraint
    displacement = np.linalg.solve(stiffness, force)
    flexibility = np.linalg.inv(stiffness)[:3 * levels, :3 * levels]
    mass = np.array([v for m, inertia in zip(frame.masses, frame.inertias, strict=True) for v in (m, m, inertia)])
    compliance = np.linalg.eigvalsh(np.sqrt(mass)[:, None] * flexibility * np.sqrt(mass))
    return displacement[:3 * levels].reshape(-1, 3), 1 / np.sqrt(compliance[::-1])


class FrameRecordTests(unittest.TestCase):
    def test_recorded_inputs_and_equilibrium(self):
        for key, path in (("structural_csv", FRAME_LOADS), ("schedule_csv", FRAME_SCHEDULE), ("model", FRAME_MODEL),
                          ("pressure_vtp", TOWER / "building.vtp"), ("pressure_table", TOWER / "building_pressure.csv"),
                          ("case_inputs", TOWER / "inputs.json"), ("source_summary", TOWER / "stl-summary.json")):
            self.assertEqual(RECORD["sha256"][key], sha256(path.read_bytes()).hexdigest())
        self.assertTrue(RECORD["verified"])
        self.assertTrue(all(RECORD["checks"].values()) and all(RECORD["pressure_transfer_checks"].values()))
        imported = json.loads((TOWER / "structural-import.json").read_bytes())
        self.assertAlmostEqual(RECORD["base_shear_n"], imported["base_shear_n"], delta=1e-3)
        self.assertAlmostEqual(RECORD["overturning_moment_nm"], imported["overturning_moment_nm"], delta=1e-2)
        for applied, reaction in zip(RECORD["applied_at_origin"], RECORD["reaction_at_origin"], strict=True):
            self.assertAlmostEqual(applied, -reaction, delta=1e-5)
        self.assertEqual(RECORD["frame"]["column_count"], 90)
        self.assertEqual(RECORD["frame"]["beam_count"], 120)
        self.assertEqual([m["direction"] for m in RECORD["modes"][:3]], ["y", "x", "torsion"])

    def test_history_and_member_tables(self):
        rows = list(csv.DictReader(StringIO(frame_history_csv(RECORD))))
        self.assertEqual(len(rows), 10 * len(RECORD["time_s"]))
        selected = {r["story_id"]: r for r in rows if float(r["time_s"]) == 3.0}
        upper, lower = selected["L10"], selected["L09"]
        self.assertAlmostEqual(float(upper["center_drift_x_ratio"]), (float(upper["ux_m"]) - float(lower["ux_m"])) / 4)
        self.assertEqual(float(rows[-1]["load_factor"]), 1.)
        members = list(csv.DictReader(StringIO(member_csv(RECORD))))
        self.assertEqual(len(members), 210)
        base = [m for m in members if m["member"] == "column" and m["story_or_level"] == "L01"]
        for axis, total in zip("xy", RECORD["levels"][0]["story_shear_xy_n"], strict=True):
            self.assertAlmostEqual(sum(float(m[f"shear_{axis}_n"]) for m in base), total, delta=1e-6)
            self.assertAlmostEqual(total, RECORD["applied_at_origin"]["xy".index(axis)], delta=1e-5)

    def test_model_validation(self):
        model = json.loads(MODEL)
        ids = list(model["mass_kg_by_story"])
        self.assertEqual(read_frame_model(MODEL, ids), model)
        for key, value in (("mass_kg_by_story", {}), ("column_lines_x_m", [0.0]), ("column_lines_y_m", [2.0, 1.0]),
                           ("beam_depth_m", float("nan")), ("poisson_ratio", 0.5), ("first_mode_damping_ratio", 1),
                           ("time_steps", True), ("modes", 0), ("ramp_s", 60), ("schema_version", 2),
                           ("column_lines_x_m", [float(i) for i in range(25)])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                read_frame_model(json.dumps({**model, key: value}), ids)
        with self.assertRaises(ValueError):
            read_frame_model(json.dumps({**model, "extra": 1}), ids)

    def test_drift_limit_assessment(self):
        check = drift_assessment(RECORD["levels"], "0.02")
        row = check["intervals"][check["governing_index"]]
        self.assertEqual((row["id"], row["axis"], row["status"]), ("L03", "x", "exceeds"))
        self.assertAlmostEqual(row["utilization_pct"], abs(row["signed_peak_pct"]) / 0.02 * 100)
        self.assertEqual(drift_assessment(RECORD["levels"], 0.5)["exceeded_count"], 0)
        for limit in ("0", "-1", "nan", "inf", "limit", True):
            with self.subTest(limit=limit), self.assertRaises(DriftLimitError):
                drift_assessment(RECORD["levels"], limit)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class LoadTransferTests(unittest.TestCase):
    def test_diaphragm_and_column_loads_preserve_the_resultant(self):
        import numpy as np

        frame = Frame(SMALL, STORIES)
        loads, rows = transfer_loads(frame, STORIES)
        total = np.zeros(6)
        for k, z in enumerate(frame.zs):
            fx, fy, mz = loads["diaphragm"][k]
            total += [fx, fy, 0., *np.cross((*frame.center, z), (fx, fy, 0.))]
            total[5] += mz
            for (i, j), vertical in zip(frame.lines, loads["column_vertical"][k], strict=True):
                total += [0., 0., vertical, *np.cross((frame.xs[i], frame.ys[j], z), (0., 0., vertical))]
        np.testing.assert_allclose(total, applied_resultant(STORIES), rtol=1e-12, atol=1e-7)
        self.assertEqual(rows[0]["at_schedule_node"], STORIES[0]["imported_at_node"])

    def test_levels_must_rise_from_the_base(self):
        lowered = [STORIES[0], {**STORIES[1], "node_xyz_m": (2.0, -1.0, 3.5)}]
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            Frame(SMALL, lowered)

    def test_cantilever_element_matches_beam_theory(self):
        import numpy as np

        young, inertia, length, force = 30e9, 2e-3, 4.0, 1e4
        stiffness = global_stiffness((0., 0., 0.), (0., 0., length), (1., 0., 0.), young, young / 2.4, 0.2, 1e-3, inertia, 5e-4)
        tip = np.linalg.solve(stiffness[6:, 6:], [force, 0., 0., 0., 0., 0.])
        self.assertAlmostEqual(tip[0], force * length**3 / (3 * young * inertia), delta=1e-12)
        self.assertAlmostEqual(tip[4], force * length**2 / (2 * young * inertia), delta=1e-12)


@unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
class OpenSeesFrameTests(unittest.TestCase):
    def test_static_and_modal_results_match_direct_stiffness(self):
        import numpy as np
        import openseespy.opensees as ops

        frame = Frame(SMALL, STORIES)
        loads, _ = transfer_loads(frame, STORIES)
        try:
            reaction, state, kinematics, columns, _, flexibility = solve_static(ops, frame, loads)
            ops.wipe()
            omega, shapes = solve_modes(ops, frame, 6)
        finally:
            ops.wipe()
        expected_state, expected_omega = direct_stiffness(frame, loads)
        np.testing.assert_allclose(state, expected_state, rtol=1e-8, atol=1e-13)
        np.testing.assert_allclose(omega, expected_omega, rtol=1e-8)
        np.testing.assert_allclose(-reaction, applied_resultant(STORIES), rtol=1e-9, atol=1e-6)
        np.testing.assert_allclose(flexibility, flexibility.T, rtol=1e-9, atol=1e-18)
        self.assertLess(kinematics, 1e-10)
        self.assertEqual((len(columns), shapes.shape), (12, (6, 6)))
        rows = modal_rows(frame, omega, omega, shapes)
        self.assertEqual(rows, modal_rows(frame, omega, omega, -shapes))
        for row in rows:
            roof = row["shape"][-1][{"x": "ux_m", "y": "uy_m", "torsion": "rz_rad"}[row["direction"]]]
            self.assertGreater(roof, 0)
        swapped = Frame({**SMALL, "column_width_x_m": 0.4, "column_depth_y_m": 0.7}, STORIES)
        self.assertGreater(np.max(np.abs(direct_stiffness(swapped, loads)[0] / expected_state - 1)), 0.1)

    def test_tower_analysis_reproduces_the_record(self):
        report = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), MODEL, drift_limit_pct="0.25")
        self.assertTrue(report["verified"])
        self.assertEqual(report["sha256"], RECORD["sha256"])
        self.assertEqual(report["drift_check"]["exceeded_count"], 0)
        for mode, saved in zip(report["modes"], RECORD["modes"], strict=True):
            self.assertAlmostEqual(mode["period_s"], saved["period_s"], delta=1e-9)
            self.assertAlmostEqual(mode["frequency_hz"], mode["reference_frequency_hz"], delta=1e-6 * mode["frequency_hz"])
        for level, saved in zip(report["levels"], RECORD["levels"], strict=True):
            for name in ("ux_m", "uy_m", "rz_rad"):
                self.assertAlmostEqual(level["static"][name], saved["static"][name], delta=1e-12)
            self.assertAlmostEqual(level["peak_drift_ratio"]["x"]["signed"], saved["peak_drift_ratio"]["x"]["signed"], delta=1e-10)
        self.assertGreater(report["roof_dynamic_amplification"], 1)

    def test_unscreened_or_mismatched_inputs_are_rejected(self):
        model = json.loads(MODEL)
        model["mass_kg_by_story"].pop("L10")
        with self.assertRaisesRegex(ValueError, "one mass for every story"):
            analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), json.dumps(model).encode())


if __name__ == "__main__":
    unittest.main()
