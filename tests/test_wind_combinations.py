from contextlib import redirect_stderr, redirect_stdout
import csv
from importlib.util import find_spec
from io import StringIO
import json
import unittest

from windforma.cli import main
from windforma.frame_analysis import GRAVITY_LIMIT, LIMITS, Frame, analyze_frame, member_csv, solve_static, transfer_loads
from windforma.load_combinations import DEAD, DESIGN_KEY, KEY, LIVE, ROOF_LIVE, WIND, factors
from windforma.member_forces import BEAM_FORCES, COLUMN_FORCES, read
from windforma.rc_beams import ERROR as BEAM_ERROR
from windforma.rc_columns import ERROR as COLUMN_ERROR
from windforma.rc_joints import ERROR as JOINT_ERROR
from windforma.wind_combinations import (
    COMBINATIONS, EQUATIONS, MULTIPLIER, combination_csv, design_block, envelope, read_inputs, wind_forces,
)
from windforma.workspace_example import FRAME_COMBINATION, FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, TOWER

from test_load_combinations import live_range
from test_frame_analysis import SMALL, STORIES


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(FRAME_RECORD.read_bytes())
OPTIONS = ["--live-load", "2.5", "--roof-live-load", "1", "--wind-load-multiplier", "2"]


def column(axial, shear=0.0, moment=0.0):
    return {"story": "L01", "x_m": 0.0, "y_m": 0.0, "axial_n": axial, "shear_x_n": shear, "shear_y_n": 0.0, "torsion_nm": 0.0,
            "moment_bottom_xy_nm": [0.0, moment], "moment_top_xy_nm": [0.0, 0.0]}


def beam(shear, start, end, direction="x"):
    return {"level": "L01", "direction": direction, "start_xy_m": [0.0, 0.0],
            "end_xy_m": [6.0, 0.0] if direction == "x" else [0.0, 8.0], "shear_z_n": shear, "moment_start_nm": start,
            "moment_end_nm": end}


def gravity(dead, live, roof, live_factor=0.5):
    def case(axial):
        return {"columns": [[axial] + [0.0] * 7], "beams": [[0.0] * 4]}

    return {"live_load_factor": live_factor, "cases": {DEAD: case(dead), LIVE: case(live), ROOF_LIVE: case(roof)}}


def check_rows(case, rows, live_factor):
    for row in rows:
        wind = float(row["wind_design"])
        live, roof = (live_range(row, key) for key in ("live", "roof_live"))
        dead = [float(row[key]) for key in ("dead", "dead_staged") if key in row]
        most, least = max(dead), min(dead)

        def worst(*terms):
            return (1.2 * most + sum(factor * high for factor, (high, _) in terms), 1.2 * least + sum(factor * low for factor, (_, low) in terms))

        blown = max(wind, 0.0), min(wind, 0.0)

        expected = {
            "1.7-1": (1.4 * most, 1.4 * least), "1.7-2": worst((1.6, live), (0.5, roof)),
            "1.7-3": worst((1.6, roof), (live_factor, live)), "1.7-3W": worst((1.6, roof), (0.5, blown)),
            "1.7-4": worst((1.0, blown), (live_factor, live), (0.5, roof)), "1.7-6": (0.9 * most + max(wind, 0.0), 0.9 * least + min(wind, 0.0)),
        }
        size = max(abs(most), abs(least), *map(abs, live), *map(abs, roof), abs(wind), 1.0)
        for name, (high, low) in expected.items():
            case.assertAlmostEqual(float(row[f"{name}_largest"]), high, delta=1e-9 * size)
            case.assertAlmostEqual(float(row[f"{name}_smallest"]), low, delta=1e-9 * size)
        case.assertAlmostEqual(float(row["largest"]), max(high for high, _ in expected.values()), delta=1e-9 * size)
        case.assertAlmostEqual(float(row["smallest"]), min(low for _, low in expected.values()), delta=1e-9 * size)
        case.assertIn(row["largest_by"], expected)
        case.assertAlmostEqual(expected[row["largest_by"]][0], float(row["largest"]), delta=2e-9 * size)
        case.assertAlmostEqual(expected[row["smallest_by"]][1], float(row["smallest"]), delta=2e-9 * size)


class InputTests(unittest.TestCase):
    def test_inputs_are_checked(self):
        self.assertEqual(read_inputs({**FRAME_COMBINATION, MULTIPLIER: 2}), {**FRAME_COMBINATION, MULTIPLIER: 2.0})
        gravity_only = {key: value for key, value in FRAME_COMBINATION.items() if key != MULTIPLIER}
        for wrong in (gravity_only, {**FRAME_COMBINATION, MULTIPLIER: 0}, {**FRAME_COMBINATION, MULTIPLIER: -1.5},
                      {**FRAME_COMBINATION, MULTIPLIER: "2"}, {**FRAME_COMBINATION, MULTIPLIER: True},
                      {**FRAME_COMBINATION, MULTIPLIER: float("inf")}, {**FRAME_COMBINATION, "live_load_kn_m2": -1.0},
                      {**FRAME_COMBINATION, "extra": 1}, [FRAME_COMBINATION]):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                read_inputs(wrong)

    def test_combinations_follow_the_code_and_reduce_the_live_load_only_where_it_allows(self):
        self.assertEqual(dict(COMBINATIONS), {
            "1.7-1": {DEAD: 1.4}, "1.7-2": {DEAD: 1.2, LIVE: 1.6, ROOF_LIVE: 0.5}, "1.7-3": {DEAD: 1.2, ROOF_LIVE: 1.6, LIVE: 1.0},
            "1.7-3W": {DEAD: 1.2, ROOF_LIVE: 1.6, WIND: 0.5}, "1.7-4": {DEAD: 1.2, WIND: 1.0, LIVE: 1.0, ROOF_LIVE: 0.5},
            "1.7-6": {DEAD: 0.9, WIND: 1.0}})
        self.assertEqual(EQUATIONS, {"1.7-3W": "1.7-3"})
        reduced = dict(factors(0.5, COMBINATIONS))
        self.assertEqual([reduced[name][LIVE] for name in ("1.7-2", "1.7-3", "1.7-4")], [1.6, 0.5, 0.5])
        self.assertEqual(dict(factors(1.0, COMBINATIONS)), dict(COMBINATIONS))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class EnvelopeTests(unittest.TestCase):
    def test_wind_keeps_its_sign_and_is_left_off_where_that_is_worse(self):
        members = {"columns": [column(30.0)], "beams": [beam(0.0, 0.0, 0.0)]}
        loads = gravity(-100.0, -20.0, -5.0)
        wind, table = envelope(members, loads, 2.0)
        self.assertEqual(wind["columns"][0, 0], 60.0)
        rows = {name: (high[0, 0], low[0, 0]) for name, high, low in table["columns"]["combinations"]}
        expected = {"1.7-1": (-140.0, -140.0), "1.7-2": (-120.0, -154.5), "1.7-3": (-120.0, -138.0), "1.7-3W": (-90.0, -128.0),
                    "1.7-4": (-60.0, -132.5), "1.7-6": (-30.0, -90.0)}
        for name, (high, low) in expected.items():
            with self.subTest(name=name):
                self.assertAlmostEqual(rows[name][0], high)
                self.assertAlmostEqual(rows[name][1], low)
        block = design_block(members, loads, 2.0)
        story = block["stories"][0]["columns"]
        self.assertEqual((story["compression_n"]["value"], story["compression_n"]["combination"]), (154.5, "1.7-2"))
        self.assertIsNone(story["tension_n"])
        self.assertEqual((block[MULTIPLIER], block["live_load_factor"]), (2.0, 0.5))
        self.assertEqual([(row["equation"], row["clause_equation"], row["formula"]) for row in block["combinations"]][3:],
                         [("1.7-3W", "1.7-3", "1.2D + 1.6Lr + 0.5W"), ("1.7-4", "1.7-4", "1.2D + 1.0W + 0.5L + 0.5Lr"),
                          ("1.7-6", "1.7-6", "0.9D + 1.0W")])
        lifted = design_block(members, loads, 4.0)["stories"][0]["columns"]["tension_n"]
        self.assertEqual((lifted["value"], lifted["combination"], lifted["sense"]), (30.0, "1.7-6", "largest"))
        pressed = design_block({**members, "columns": [column(-30.0)]}, loads, 2.0)["stories"][0]["columns"]["compression_n"]
        self.assertEqual((pressed["value"], pressed["combination"]), (120.0 + 60.0 + 10.0 + 2.5, "1.7-4"))

    def test_midspan_moment_of_an_unloaded_beam_follows_from_its_end_forces(self):
        import numpy as np

        members = {"columns": [column(1.0, 2.0, 3.0)], "beams": [beam(10.0, -40.0, 20.0), beam(10.0, 40.0, -40.0, "y")]}
        columns, beams = wind_forces(members)
        np.testing.assert_allclose(columns, [[1.0, 2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0]])
        np.testing.assert_allclose(beams, [[10.0, -40.0, 20.0, 70.0], [10.0, 40.0, -40.0, -80.0]])
        self.assertEqual((columns.shape[1], beams.shape[1]), (len(COLUMN_FORCES), len(BEAM_FORCES)))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedCombinationTests(unittest.TestCase):
    def test_bundled_record_combines_the_wind_with_gravity(self):
        combos, loads = RECORD[DESIGN_KEY], RECORD[KEY]
        self.assertTrue(RECORD["verified"])
        self.assertTrue(RECORD["checks"]["gravity_equilibrium"])
        self.assertLessEqual(RECORD["errors"]["gravity_equilibrium_relative"], GRAVITY_LIMIT)
        self.assertEqual({key: value for key, value in RECORD["tolerances"].items()
                          if key not in (BEAM_ERROR, COLUMN_ERROR, JOINT_ERROR, "bar_layout_strength_relative", "bar_cutoff_moments_relative")},
                         {**LIMITS, "gravity_equilibrium_relative": GRAVITY_LIMIT})
        self.assertEqual((combos[MULTIPLIER], combos["live_load_factor"], loads["inputs"]),
                         (FRAME_COMBINATION[MULTIPLIER], 0.5, {key: FRAME_COMBINATION[key] for key in loads["inputs"]}))
        self.assertEqual(combos, design_block(RECORD["members"], loads, FRAME_COMBINATION[MULTIPLIER]))
        self.assertEqual([row["id"] for row in combos["stories"]], [level["id"] for level in RECORD["levels"]])
        rows = list(csv.DictReader(StringIO(combination_csv(RECORD))))
        count = len(RECORD["members"]["columns"]) * len(COLUMN_FORCES) + len(RECORD["members"]["beams"]) * len(BEAM_FORCES)
        self.assertEqual(len(rows), count)
        check_rows(self, rows, combos["live_load_factor"])
        listed = {(row["x_m"], row["y_m"], row["story_or_level"]): row for row in csv.DictReader(StringIO(member_csv(RECORD)))
                  if row["member"] == "column"}
        for row in rows:
            if row["member"] == "column" and row["force"] in ("axial_n", "shear_x_n", "torsion_nm"):
                source = listed[(row["x_m"], row["y_m"], row["story_id"])]
                self.assertAlmostEqual(float(row["wind_design"]), combos[MULTIPLIER] * float(source[row["force"]]), delta=1e-6)
        for story in combos["stories"]:
            own = [row for row in rows if row["member"] == "column" and row["story_id"] == story["id"] and row["force"] == "axial_n"]
            self.assertAlmostEqual(story["columns"]["compression_n"]["value"], -min(float(row["smallest"]) for row in own),
                                   delta=1e-6)

    def test_bundled_tower_shows_what_placing_the_dead_load_floor_by_floor_changes(self):
        cases, members = RECORD[KEY]["cases"], RECORD["members"]
        self.assertEqual(RECORD[KEY]["construction"], "dead_load_also_placed_floor_by_floor_on_the_frame_built_so_far")

        def column(story, x, y):
            index = next(place for place, member in enumerate(members["columns"])
                         if (member["story"], member["x_m"], member["y_m"]) == (story, x, y))
            return [-cases[case]["columns"][index][0] / 1000.0 for case in ("dead", "dead_staged")]

        def hogging(level):
            index = next(place for place, member in enumerate(members["beams"])
                         if (member["level"], member["start_xy_m"], member["end_xy_m"]) == (level, [-3.0, -6.5], [-3.0, 0.0]))
            once, staged = (cases[case]["beams"][index] for case in ("dead", "dead_staged"))
            return [value / 1000.0 for value in (once[1], staged[1], -once[2], -staged[2])]

        for found, expected in ((column("L01", -3.0, 0.0), (4421, 4944)), (column("L01", -9.0, -6.5), (1584, 1423)),
                                (hogging("L01"), (193, 183, 185, 187)), (hogging("L05"), (258, 225, 119, 139)),
                                (hogging("L09"), (289, 189, 90, 177))):
            for value, listed in zip(found, expected, strict=True):
                self.assertAlmostEqual(value, listed, delta=0.5)
        for story in {member["story"] for member in members["columns"]}:
            rows = [place for place, member in enumerate(members["columns"]) if member["story"] == story]
            once, staged = (sum(cases[case]["columns"][place][0] for place in rows) for case in ("dead", "dead_staged"))
            self.assertAlmostEqual(staged, once, delta=1e-9 * abs(once))
        pressed = RECORD[DESIGN_KEY]["stories"][0]["columns"]["compression_n"]
        self.assertAlmostEqual(pressed["value"], 1.2 * 4943.5e3 + 1.6 * 737.4e3 + 0.5 * 30.1e3, delta=500.0)
        self.assertEqual((pressed["combination"], members["columns"][pressed["member"]]["x_m"]), ("1.7-2", -3.0))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesCombinationTests(unittest.TestCase):
    def test_wind_forces_rebuilt_from_the_record_match_what_opensees_reports(self):
        import numpy as np
        import openseespy.opensees as ops

        frame = Frame(SMALL, STORIES)
        loads, _ = transfer_loads(frame, STORIES)
        try:
            _, _, _, columns, beams, _ = solve_static(ops, frame, loads)
            ops.wipe()
            frame.build(ops)
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            frame.apply(ops, loads)
            ops.integrator("LoadControl", 1.)
            ops.analysis("Static")
            self.assertEqual(ops.analyze(1), 0)
            expected_columns, expected_beams = read(ops, frame)
        finally:
            ops.wipe()
        rebuilt_columns, rebuilt_beams = wind_forces({"columns": columns, "beams": beams})
        np.testing.assert_allclose(rebuilt_columns, expected_columns, rtol=1e-9, atol=1e-6)
        np.testing.assert_allclose(rebuilt_beams, expected_beams, rtol=1e-9, atol=1e-6)
        self.assertGreater(np.abs(expected_beams[:, 3]).max(), 1.0)

    def test_tower_analysis_reproduces_the_recorded_combinations(self):
        report = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                               combination=FRAME_COMBINATION)
        self.assertTrue(report["verified"], report["checks"])
        self.assertEqual(list(report["checks"])[-1], "gravity_equilibrium")
        for story, saved in zip(report[DESIGN_KEY]["stories"], RECORD[DESIGN_KEY]["stories"], strict=True):
            for kind in ("columns", "beams"):
                for quantity, entry in story[kind].items():
                    kept = saved[kind][quantity]
                    if entry is None:
                        self.assertIsNone(kept)
                        continue
                    self.assertEqual((entry["member"], entry["combination"], entry["sense"]),
                                     (kept["member"], kept["combination"], kept["sense"]))
                    self.assertAlmostEqual(entry["value"], kept["value"], delta=1e-6 * max(1.0, kept["value"]))
        plain = analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes())
        self.assertEqual(plain["tolerances"], LIMITS)
        for key in (KEY, DESIGN_KEY):
            self.assertNotIn(key, plain)
        self.assertNotIn("gravity_equilibrium", plain["checks"])
        self.assertEqual(plain["members"], report["members"])
        with self.assertRaisesRegex(ValueError, "multiplier of the CFD wind loads"):
            analyze_frame(TOWER, FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes(),
                          combination={**FRAME_COMBINATION, MULTIPLIER: 0.0})

    def test_command_writes_the_record_and_the_combination_table(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["analyze-frame", *OPTIONS]), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report[DESIGN_KEY][MULTIPLIER], 2.0)
        self.assertEqual(report[KEY]["inputs"], {key: FRAME_COMBINATION[key] for key in report[KEY]["inputs"]})
        table = StringIO()
        with redirect_stdout(table):
            self.assertEqual(main(["analyze-frame", *OPTIONS, "--format", "combinations-csv"]), 0)
        self.assertEqual(table.getvalue(), combination_csv(report))
        heavy = StringIO()
        with redirect_stdout(heavy):
            self.assertEqual(main(["analyze-frame", "--live-load", "6", "--parking-or-assembly", "--wind-load-multiplier", "1.8"]), 0)
        report = json.loads(heavy.getvalue())
        self.assertEqual((report[DESIGN_KEY]["live_load_factor"], report[KEY]["inputs"]["roof_live_load_kn_m2"],
                          report[DESIGN_KEY][MULTIPLIER]), (1.0, 0.0, 1.8))

    def test_command_refuses_half_a_combination(self):
        for options, message in (
                (["--live-load", "2.5"], "need both --live-load and --wind-load-multiplier"),
                (["--wind-load-multiplier", "2"], "need both --live-load and --wind-load-multiplier"),
                (["--roof-live-load", "1"], "need both --live-load and --wind-load-multiplier"),
                (["--parking-or-assembly"], "need both --live-load and --wind-load-multiplier"),
                (["--format", "combinations-csv"], "requires --live-load and --wind-load-multiplier"),
                (["--live-load", "2.5", "--wind-load-multiplier", "0"], "multiplier of the CFD wind loads"),
                (["--live-load", "-1", "--wind-load-multiplier", "2"], "live load and the roof live load")):
            errors = StringIO()
            with self.subTest(options=options), redirect_stderr(errors), redirect_stdout(StringIO()):
                self.assertEqual(main(["analyze-frame", *options]), 1)
                self.assertIn(message, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
