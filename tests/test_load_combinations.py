import csv
from importlib.util import find_spec
from io import StringIO
import json
import unittest

from windforma.load_combinations import (
    COMBINATIONS, DEAD, DEAD_STAGED, DESIGN_KEY, KEY, LIVE, REDUCED_LIVE_FACTOR, ROOF_LIVE, SEISMIC, SEGMENTS, STAGES,
    combination_csv, depth_average, entry, envelopes, extremes, factors, live_factor, read_gravity,
)
from windforma.member_forces import BEAM_FORCES, COLUMN_FORCES, KEY as MEMBERS_KEY
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import GRAVITY_M_S2, LIMITS
from windforma.workspace_example import SPECTRUM, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN

from test_time_history import model


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(SPECTRUM_RECORD.read_bytes())
OFFICE = {"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
SQUARE = {"story_heights_m": [4.0], "story_mass_kg": [360000.0], "modes": 3, "column_lines_x_m": [-3.0, 3.0],
          "column_lines_y_m": [-3.0, 3.0], "column_width_x_m": 5.0, "column_depth_y_m": 5.0}
UNEVEN = {"story_heights_m": [4.5, 3.5, 3.5], "story_mass_kg": [300000.0, 260000.0, 150000.0], "modes": 9,
          "column_lines_x_m": [-7.0, 1.0, 6.0], "column_lines_y_m": [-4.0, 0.5, 4.0, 9.0],
          "record_scale": {"x": 1.0, "y": 1.0}}


def fixed_end_moment(pieces, length):
    def primitive(x):
        return length**2 * x**2 / 2 - 2 * length * x**3 / 3 + x**4 / 4

    step = length / len(pieces)
    return sum(w * (primitive((k + 1) * step) - primitive(k * step)) for k, w in enumerate(pieces)) / length**2


def simple_midspan(pieces, length):
    step = length / len(pieces)
    total = sum(pieces) * step
    left = sum(w * step * (length / 2 - (k + 0.5) * step) for k, w in enumerate(pieces[:len(pieces) // 2]))
    return total / 2 * length / 2 - left


def dead_range(row):
    values = [float(row[key]) for key in ("dead", "dead_staged") if key in row]
    return max(values), min(values)


def live_range(row, name):
    sides = [float(row[key]) for key in (name, f"{name}_largest", f"{name}_smallest") if key in row]
    if len(sides) == 3:
        assert sides[2] <= sides[0] <= sides[1], (name, sides)
    return max(*sides, 0.0), min(*sides, 0.0)


def check_rows(case, rows):
    for row in rows:
        seismic = float(row["seismic_design"])
        live, roof = (live_range(row, key) for key in ("live", "roof_live"))
        most, least = dead_range(row)
        case.assertGreaterEqual(seismic, 0.0)
        expected = {
            "1.7-1": (1.4 * most, 1.4 * least),
            "1.7-2": (1.2 * most + 1.6 * live[0] + 0.5 * roof[0], 1.2 * least + 1.6 * live[1] + 0.5 * roof[1]),
            "1.7-3": (1.2 * most + 1.6 * roof[0] + 0.5 * live[0], 1.2 * least + 1.6 * roof[1] + 0.5 * live[1]),
            "1.7-5": (1.2 * most + seismic + 0.5 * live[0], 1.2 * least - seismic + 0.5 * live[1]),
            "1.7-7": (0.9 * most + seismic, 0.9 * least - seismic),
        }
        size = max(abs(most), abs(least), *map(abs, live), *map(abs, roof), seismic, 1.0)
        for name, (high, low) in expected.items():
            case.assertAlmostEqual(float(row[f"{name}_largest"]), high, delta=1e-9 * size)
            case.assertAlmostEqual(float(row[f"{name}_smallest"]), low, delta=1e-9 * size)
        case.assertAlmostEqual(float(row["largest"]), max(high for high, _ in expected.values()), delta=1e-9 * size)
        case.assertAlmostEqual(float(row["smallest"]), min(low for _, low in expected.values()), delta=1e-9 * size)


class InputTests(unittest.TestCase):
    def test_inputs_are_checked(self):
        self.assertEqual(read_gravity({**OFFICE, "live_load_kn_m2": 3}), {**OFFICE, "live_load_kn_m2": 3.0})
        for wrong in ({"live_load_kn_m2": 2.5}, {**OFFICE, "live_load_kn_m2": -1.0}, {**OFFICE, "roof_live_load_kn_m2": "1"},
                      {**OFFICE, "parking_or_assembly": "no"}, {**OFFICE, "live_load_kn_m2": float("nan")}, [OFFICE]):
            with self.assertRaises(ValueError):
                read_gravity(wrong)

    def test_live_load_factor_drops_to_half_up_to_five_kilonewtons_unless_parking_or_assembly(self):
        self.assertEqual(live_factor({**OFFICE, "live_load_kn_m2": 5.0}), REDUCED_LIVE_FACTOR)
        self.assertEqual(live_factor({**OFFICE, "live_load_kn_m2": 5.01}), 1.0)
        self.assertEqual(live_factor({**OFFICE, "parking_or_assembly": True}), 1.0)

    def test_combinations_follow_the_code_and_reduce_only_the_listed_equations(self):
        self.assertEqual([name for name, _ in COMBINATIONS], ["1.7-1", "1.7-2", "1.7-3", "1.7-5", "1.7-7"])
        reduced = dict(factors(REDUCED_LIVE_FACTOR))
        self.assertEqual(reduced["1.7-1"], {DEAD: 1.4})
        self.assertEqual(reduced["1.7-2"], {DEAD: 1.2, LIVE: 1.6, ROOF_LIVE: 0.5})
        self.assertEqual(reduced["1.7-3"], {DEAD: 1.2, ROOF_LIVE: 1.6, LIVE: 0.5})
        self.assertEqual(reduced["1.7-5"], {DEAD: 1.2, SEISMIC: 1.0, LIVE: 0.5})
        self.assertEqual(reduced["1.7-7"], {DEAD: 0.9, SEISMIC: 1.0})
        self.assertEqual(dict(factors(1.0))["1.7-5"][LIVE], 1.0)

    def test_tributary_depth_of_a_triangle_and_a_trapezoid(self):
        self.assertAlmostEqual(depth_average(0.0, 6.0, 6.0, 3.25), 9.0 / 6.0, places=14)
        self.assertAlmostEqual(depth_average(0.0, 6.0, 6.0, 2.0), (6.0 * 2.0 - 2.0 * 2.0) / 6.0, places=14)
        self.assertAlmostEqual(depth_average(0.0, 1.0, 6.0, 2.0), 0.5, places=14)
        self.assertAlmostEqual(depth_average(2.5, 3.5, 6.0, 2.0), 2.0, places=14)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class EnvelopeTests(unittest.TestCase):
    def test_variable_loads_are_left_off_where_worse_and_the_earthquake_acts_both_ways(self):
        import numpy as np

        cases = {DEAD: np.array([[10.0, -10.0]]), LIVE: np.array([[-4.0, 4.0]]), ROOF_LIVE: np.zeros((1, 2))}
        seismic = np.array([[3.0, 3.0]])
        high, low = extremes(cases, seismic, {DEAD: 1.2, SEISMIC: 1.0, LIVE: 0.5})
        np.testing.assert_allclose(high, [[15.0, -12.0 + 2.0 + 3.0]])
        np.testing.assert_allclose(low, [[12.0 - 2.0 - 3.0, -12.0 - 3.0]])
        high, low = extremes(cases, seismic, {DEAD: 0.9, SEISMIC: 1.0})
        np.testing.assert_allclose(high, [[12.0, -6.0]])
        np.testing.assert_allclose(low, [[6.0, -12.0]])

    def test_dead_load_takes_the_worse_of_its_two_analyses_for_every_force(self):
        import numpy as np

        cases = {DEAD: np.array([[10.0, -10.0, 5.0]]), DEAD_STAGED: np.array([[14.0, -6.0, 5.0]]),
                 LIVE: np.array([[-4.0, 4.0, 0.0]]), ROOF_LIVE: np.zeros((1, 3))}
        seismic = np.array([[3.0, 3.0, 1.0]])
        high, low = extremes(cases, seismic, {DEAD: 1.4})
        np.testing.assert_allclose(high, [[19.6, -8.4, 7.0]])
        np.testing.assert_allclose(low, [[14.0, -14.0, 7.0]])
        high, low = extremes(cases, seismic, {DEAD: 0.9, SEISMIC: 1.0})
        np.testing.assert_allclose(high, [[12.6 + 3.0, -5.4 + 3.0, 5.5]])
        np.testing.assert_allclose(low, [[9.0 - 3.0, -9.0 - 3.0, 3.5]])
        high, low = extremes(cases, seismic, {DEAD: 1.2, SEISMIC: 1.0, LIVE: 0.5})
        np.testing.assert_allclose(high, [[16.8 + 3.0, -7.2 + 2.0 + 3.0, 7.0]])
        np.testing.assert_allclose(low, [[12.0 - 2.0 - 3.0, -12.0 - 3.0, 5.0]])
        for share in (0.0, 0.3, 1.0):
            mixed = {**cases, DEAD: share * cases[DEAD] + (1 - share) * cases[DEAD_STAGED]}
            del mixed[DEAD_STAGED]
            for terms in ({DEAD: 1.4}, {DEAD: 0.9, SEISMIC: 1.0}, {DEAD: 1.2, SEISMIC: 1.0, LIVE: 0.5}):
                inner_high, inner_low = extremes(mixed, seismic, terms)
                outer_high, outer_low = extremes(cases, seismic, terms)
                self.assertTrue(np.all(inner_high <= outer_high + 1e-12) and np.all(inner_low >= outer_low - 1e-12))

    def test_a_record_without_the_floor_by_floor_dead_load_combines_as_before(self):
        import numpy as np

        dead = {"columns": [[-100.0, 2.0]], "beams": [[30.0]]}
        nothing = {"columns": [[0.0, 0.0]], "beams": [[0.0]]}
        seismic = {"columns": np.array([[40.0, 5.0]]), "beams": np.array([[10.0]])}
        old = envelopes({"live_load_factor": 0.5, "cases": {DEAD: dead, LIVE: nothing, ROOF_LIVE: nothing}}, seismic)
        same = envelopes({"live_load_factor": 0.5, "cases": {DEAD: dead, DEAD_STAGED: dead, LIVE: nothing, ROOF_LIVE: nothing}}, seismic)
        for kind in ("columns", "beams"):
            self.assertNotIn(DEAD_STAGED, old[kind]["cases"])
            np.testing.assert_array_equal(old[kind]["high"], same[kind]["high"])
            np.testing.assert_array_equal(old[kind]["low"], same[kind]["low"])
        np.testing.assert_allclose(old["columns"]["low"], [[1.2 * -100.0 - 40.0, 0.9 * 2.0 - 5.0]])

    def test_symmetric_members_and_equal_combinations_keep_the_first_whatever_the_rounding(self):
        import numpy as np

        for noise in (1e-12, -1e-12):
            dead = [[-100.0, noise], [-100.0 * (1 + noise), -noise]]
            block = {"cases": {DEAD: {"columns": dead, "beams": [[0.0]]},
                               LIVE: {"columns": np.zeros((2, 2)).tolist(), "beams": [[0.0]]},
                               ROOF_LIVE: {"columns": np.zeros((2, 2)).tolist(), "beams": [[0.0]]}}}
            seismic = {"columns": np.array([[40.0, 5.0], [40.0, 5.0]]), "beams": np.array([[0.0]])}
            table = envelopes({"live_load_factor": 0.5, **block}, seismic)["columns"]
            names = ("axial_n", "shear_x_n")
            pushed = entry(table, names, [0, 1], ("axial_n",), "low")
            self.assertEqual((pushed["member"], pushed["combination"], pushed["sense"]), (0, "1.7-5", "smallest"))
            self.assertAlmostEqual(pushed["value"], 160.0, delta=1e-9)
            self.assertGreaterEqual(pushed["value"], 160.0)
            sheared = entry(table, names, [0, 1], ("shear_x_n",), "both")
            self.assertEqual((sheared["member"], sheared["combination"], sheared["sense"]), (0, "1.7-5", "largest"))
            self.assertAlmostEqual(sheared["value"], 5.0, delta=1e-9)

    def test_slab_panels_reach_the_beams_in_full(self):
        import numpy as np
        from windforma.load_combinations import tributary
        from windforma.member_forces import beam_length
        from windforma.time_history import building_frame, read_building

        frame, _ = building_frame(read_building(model(**UNEVEN)))
        depths = tributary(frame)
        step = np.array([beam_length(frame, i, j, direction) / SEGMENTS for _, _, i, j, direction in frame.beams])
        levels = np.array([level for _, level, _, _, _ in frame.beams])
        for level in range(1, len(frame.zs) + 1):
            area = float((depths[levels == level].sum(axis=1) * step[levels == level]).sum())
            self.assertAlmostEqual(area, frame.plan[0] * frame.plan[1], delta=1e-12 * area)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class GravityAnalysisTests(unittest.TestCase):
    def test_square_panel_gives_its_beams_the_fixed_end_moment_of_the_triangle(self):
        import numpy as np
        import openseespy.opensees as ops
        from windforma.load_combinations import floor_loads, gravity_forces, intensities, tributary
        from windforma.time_history import building_frame, read_building

        frame, _ = building_frame(read_building(model(**SQUARE)))
        ops.wipe()
        gravity = gravity_forces(ops, frame, {**OFFICE, "roof_live_load_kn_m2": 0.0})
        self.assertLessEqual(gravity["equilibrium_relative"], LIMITS["solver_relative"])
        q = 360000.0 * GRAVITY_M_S2 / 36.0
        self.assertAlmostEqual(gravity["floor_load_n_m2"][DEAD][0], q, delta=1e-9 * q)
        pieces = intensities(frame, tributary(frame), floor_loads(frame, OFFICE)[DEAD])[0]
        np.testing.assert_allclose(pieces, pieces[::-1], rtol=1e-14)
        beams = np.array(gravity["cases"][DEAD]["beams"])
        fixed = fixed_end_moment(pieces, 6.0)
        np.testing.assert_allclose(np.abs(beams[:, 1]), fixed, rtol=1e-4)
        np.testing.assert_allclose(np.abs(beams[:, 2]), fixed, rtol=1e-4)
        np.testing.assert_allclose(np.abs(beams[:, 3]), simple_midspan(pieces, 6.0) - np.abs(beams[:, 1]), rtol=1e-9)
        triangle = 5 * (3.0 * q) * 6.0**2 / 96
        self.assertAlmostEqual(fixed / triangle, 1 - 0.003125, delta=1e-9)
        np.testing.assert_allclose(np.abs(beams[:, 0]), 9.0 * q / 2, rtol=1e-9)
        columns = np.array(gravity["cases"][DEAD]["columns"])
        np.testing.assert_allclose(columns[:, 0], -360000.0 * GRAVITY_M_S2 / 4, rtol=1e-9)
        self.assertEqual(gravity["cases"][LIVE]["beams"], [[0.0] * len(BEAM_FORCES)] * 4)
        self.assertEqual(gravity["construction"], STAGES)
        self.assertEqual(gravity["cases"][DEAD_STAGED], gravity["cases"][DEAD])

    def test_floor_by_floor_dead_load_is_each_floor_placed_on_the_building_as_tall_as_that_floor(self):
        import numpy as np
        import openseespy.opensees as ops
        from windforma.load_combinations import floor_loads, gravity_case, gravity_forces, intensities, tributary
        from windforma.time_history import building_frame, read_building

        frame, _ = building_frame(read_building(model(**UNEVEN)))
        ops.wipe()
        gravity = gravity_forces(ops, frame, OFFICE)
        self.assertLessEqual(gravity["equilibrium_relative"], LIMITS["solver_relative"])
        columns = {member[1:]: np.zeros(len(COLUMN_FORCES)) for member in frame.columns}
        beams = {member[1:]: np.zeros(len(BEAM_FORCES)) for member in frame.beams}
        for count in range(1, len(frame.zs) + 1):
            lower, _ = building_frame(read_building(model(**{
                **UNEVEN, "story_heights_m": UNEVEN["story_heights_m"][:count],
                "story_mass_kg": UNEVEN["story_mass_kg"][:count], "modes": 3})))
            load = floor_loads(lower, OFFICE)[DEAD]
            placed = intensities(lower, tributary(lower), [0.0] * (count - 1) + [load[-1]])
            part_columns, part_beams, error = gravity_case(ops, lower, placed)
            self.assertLessEqual(error, LIMITS["solver_relative"])
            for member, values in zip(lower.columns, part_columns, strict=True):
                columns[member[1:]] += values
            for member, values in zip(lower.beams, part_beams, strict=True):
                beams[member[1:]] += values
        staged = gravity["cases"][DEAD_STAGED]
        scale = gravity["total_load_n"][DEAD]
        np.testing.assert_allclose(staged["columns"], [columns[member[1:]] for member in frame.columns], atol=1e-10 * scale)
        np.testing.assert_allclose(staged["beams"], [beams[member[1:]] for member in frame.beams], atol=1e-10 * scale)
        one_step = np.array(gravity["cases"][DEAD]["columns"])
        staged_columns = np.array(staged["columns"])
        levels = np.array([level for _, level, _, _ in frame.columns])
        weights = np.array(UNEVEN["story_mass_kg"]) * GRAVITY_M_S2
        for level in range(1, len(frame.zs) + 1):
            above = weights[level - 1:].sum()
            for case in (one_step, staged_columns):
                self.assertAlmostEqual(case[levels == level, 0].sum(), -above, delta=1e-9 * above)
        top = levels == len(frame.zs)
        self.assertGreater(np.abs(one_step[top] - staged_columns[top]).max(), 1e-4 * weights[-1])

    def test_uneven_frame_balances_every_story_and_combines_in_the_design_values(self):
        import numpy as np
        from windforma.spectrum_analysis import analyze_response_spectrum

        report = analyze_response_spectrum(model(**UNEVEN), SPECTRUM, design=SUITE_DESIGN, gravity_loads=OFFICE)
        self.assertTrue(report["verified"], report["checks"])
        self.assertTrue(report["checks"]["gravity_equilibrium"])
        gravity = report[KEY]
        self.assertAlmostEqual(gravity["total_load_n"][DEAD], 710000.0 * GRAVITY_M_S2, delta=1e-9 * 7e6)
        self.assertAlmostEqual(gravity["total_load_n"][LIVE], 2 * 2500.0 * 13.0 * 13.0, delta=1e-6)
        self.assertAlmostEqual(gravity["total_load_n"][ROOF_LIVE], 1000.0 * 13.0 * 13.0, delta=1e-6)
        columns = np.array(gravity["cases"][DEAD]["columns"])
        ground = [index for index, member in enumerate(report[MEMBERS_KEY]["columns"]) if member["story"] == "L01"]
        self.assertAlmostEqual(columns[ground, 0].sum(), -gravity["total_load_n"][DEAD], delta=1e-9 * 7e6)
        combos = report[SEISMIC_KEY][DESIGN_KEY]
        self.assertEqual((combos["code"], combos["clause"], combos["live_load_factor"]), ("KDS 41 12 00", "1.7.1", 0.5))
        rows = list(csv.DictReader(StringIO(combination_csv(report, report[SEISMIC_KEY]))))
        self.assertEqual(len(rows), len(report[MEMBERS_KEY]["columns"]) * len(COLUMN_FORCES)
                         + len(report[MEMBERS_KEY]["beams"]) * len(BEAM_FORCES))
        check_rows(self, rows)
        for story in combos["stories"]:
            compression = story["columns"]["compression_n"]
            member = report[MEMBERS_KEY]["columns"][compression["member"]]
            listed = [row for row in rows if row["member"] == "column" and row["story_id"] == story["id"]
                      and row["force"] == "axial_n"]
            self.assertEqual(member["story"], story["id"])
            self.assertAlmostEqual(compression["value"], -min(float(row["smallest"]) for row in listed), delta=1e-6)
            self.assertEqual(compression["combination"], min(listed, key=lambda row: float(row["smallest"]))["smallest_by"])

    def test_load_combinations_need_the_design_values(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        with self.assertRaisesRegex(ValueError, "design values"):
            analyze_response_spectrum(model(**SQUARE), SPECTRUM, gravity_loads=OFFICE)


class BundledRecordTests(unittest.TestCase):
    def test_bundled_record_combines_the_member_forces_with_gravity(self):
        self.assertEqual(RECORD[KEY]["inputs"], SPECTRUM_GRAVITY)
        self.assertTrue(RECORD["checks"]["gravity_equilibrium"])
        self.assertLessEqual(RECORD["errors"]["gravity_equilibrium_relative"], LIMITS["solver_relative"])
        combos = RECORD[SEISMIC_KEY][DESIGN_KEY]
        self.assertEqual([row["equation"] for row in combos["combinations"]], [name for name, _ in COMBINATIONS])
        self.assertEqual(len(combos["stories"]), len(RECORD["levels"]))
        self.assertEqual(RECORD[KEY]["segments_per_beam"], SEGMENTS)
        self.assertEqual(RECORD[KEY]["construction"], STAGES)
        self.assertEqual(sorted(RECORD[KEY]["cases"]), sorted((DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, "live@whole_one_floor", *(
            f"{case}@{axis}_alternate_{first}{alone}" for case, alone in ((LIVE, ""), (LIVE, "_one_floor"), (ROOF_LIVE, ""))
            for axis in "xy" for first in (1, 2)))))


if __name__ == "__main__":
    unittest.main()
