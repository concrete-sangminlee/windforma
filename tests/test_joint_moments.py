from importlib.util import find_spec
from itertools import product
import json
import unittest

from windforma import joint_moments, load_combinations, member_forces, rc_columns, seismic_design, wind_combinations
from windforma.load_combinations import DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, SEISMIC, WIND
from windforma.rc_beams import JOINTS_KEY, KEY
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import building_frame
from windforma.workspace_example import FRAME_RECORD, SPECTRUM_RECORD, SUITE_RECORD

from test_rc_beams import record_frame


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORDS = {name: json.loads(path.read_bytes()) for name, path in (("wind", FRAME_RECORD), ("response spectrum", SPECTRUM_RECORD),
                                                                  ("record suite", SUITE_RECORD))}
TOPS = {"x": 7, "y": 6}
BOTTOMS = {"x": 5, "y": 4}


def frame_of(report):
    return building_frame(report["model"])[0] if SEISMIC_KEY in report else record_frame()


def state_of(report, frame=None):
    return rc_columns.state_of(frame or frame_of(report), report[KEY][JOINTS_KEY]["sway_flexibility_per_n"])


def parts(report):
    gravity = report[load_combinations.KEY]["cases"]
    if SEISMIC_KEY not in report:
        multiplier = report[load_combinations.DESIGN_KEY][wind_combinations.MULTIPLIER]
        columns, beams = (multiplier * values for values in wind_combinations.wind_forces(report["members"]))
        return report["members"], gravity, report[load_combinations.DESIGN_KEY]["combinations"], [columns], beams
    values = report[SEISMIC_KEY][member_forces.KEY]
    choice = (values["force_factor"], values["torsion"] == member_forces.AMPLIFIED_PART, values[seismic_design.CATEGORY_KEY])
    result = member_forces.design_forces(report[member_forces.KEY], *choice)
    lateral = [array for _, array in member_forces.lateral_sets(result, "columns")]
    beams = load_combinations.seismic_forces(report, *choice)[0]["beams"]
    return (report[member_forces.KEY], gravity, report[SEISMIC_KEY][load_combinations.DESIGN_KEY]["combinations"], lateral, beams)


def expected_raises(report):
    members, gravity, combinations, lateral, _ = parts(report)
    columns, beams = members["columns"], members["beams"]
    frame = frame_of(report)
    model, flexibility, factors = report["model"], report[KEY][JOINTS_KEY]["sway_flexibility_per_n"], rc_columns.sway_factors(frame)
    stories = [level["id"] for level in report["levels"]]
    place = {(stories.index(row["story"]), row["x_m"], row["y_m"]): index for index, row in enumerate(columns)}
    width = {"x": model["column_width_x_m"], "y": model["column_depth_y_m"]}
    result = {}
    for combo in combinations:
        terms = combo["factors"]
        if not {SEISMIC, WIND} & set(terms):
            result[combo["equation"]] = [(0.0,) * 4] * len(beams)
            continue
        weights = [0.0] * len(stories)
        for dead, live, roof in product((DEAD, DEAD_STAGED), (0, 1), (0, 1)):
            total = [0.0] * len(stories)
            for index, row in enumerate(columns):
                carried = terms[DEAD] * gravity[dead]["columns"][index][0]
                carried += live * terms.get(LIVE, 0.0) * gravity[LIVE]["columns"][index][0]
                carried += roof * terms.get(ROOF_LIVE, 0.0) * gravity[ROOF_LIVE]["columns"][index][0]
                total[stories.index(row["story"])] -= carried
            weights = [max(pair) for pair in zip(weights, total, strict=True)]

        def more(index, axis):
            level = stories.index(columns[index]["story"])
            k = "xy".index(axis)
            pushed = weights[level] * flexibility[level][k]
            ratio = factors[index][k] * (frame.heights[level] - model["beam_depth_m"]) / (0.3 * width[axis])
            return 1.0 / (1.0 - pushed) - 1.0 if pushed > 0.05 and ratio > 22 else 0.0

        rows = []
        for beam in beams:
            axis, level = beam["direction"], stories.index(beam["level"])
            along = "xy".index(axis)
            length = beam["end_xy_m"][along] - beam["start_xy_m"][along]
            best = None
            for forces in lateral:
                ends = []
                for joint in (beam["start_xy_m"], beam["end_xy_m"]):
                    added = 0.0
                    for storey, pick in ((level, TOPS[axis]), (level + 1, BOTTOMS[axis])):
                        index = place.get((storey, *joint))
                        if index is not None:
                            moment = float(forces[index][pick])
                            added += more(index, axis) * (moment if WIND in terms else abs(moment))
                    here = [other for other in beams if other["level"] == beam["level"] and other["direction"] == axis
                            and joint in (other["start_xy_m"], other["end_xy_m"])]
                    spans = [other["end_xy_m"][along] - other["start_xy_m"][along] for other in here]
                    ends.append(added / length / sum(1.0 / span for span in spans))
                if WIND in terms:
                    start, end = -ends[0], -ends[1]
                    row = ((start + end) / length * (1 if axis == "x" else -1), start, end, (end - start) / 2)
                else:
                    row = (sum(ends) / length, *ends, abs(ends[0] - ends[1]) / 2)
                best = row if best is None else tuple(max(pair) for pair in zip(best, row, strict=True))
            rows.append(best)
        result[combo["equation"]] = rows
    return result


def worst_moments(report, raises, index):
    members, gravity, combinations, _, pushed = parts(report)
    sense = 1.0 if members["beams"][index]["direction"] == "x" else -1.0
    found = {}
    for location, pick, sign in (("start", 1, sense), ("end", 2, -sense), ("midspan", 3, -sense)):
        sagging, hogging = {}, {}
        for combo in combinations:
            terms, name = combo["factors"], combo["equation"]
            extra = raises[name][index][pick]
            values = []
            crowds = [[None, *(name for name in gravity if name.split("@")[0] == case)] if case in terms else [None]
                      for case in (LIVE, ROOF_LIVE)]
            for dead, live, roof, push in product((DEAD, DEAD_STAGED), *crowds, (-1, 0, 1)):
                value = terms[DEAD] * gravity[dead]["beams"][index][pick]
                value += terms[LIVE] * gravity[live]["beams"][index][pick] if live else 0.0
                value += terms[ROOF_LIVE] * gravity[roof]["beams"][index][pick] if roof else 0.0
                if SEISMIC in terms:
                    value += push * terms[SEISMIC] * (float(pushed[index][pick]) + extra)
                elif WIND in terms:
                    value += abs(push) * terms[WIND] * (float(pushed[index][pick]) + extra)
                values.append(sign * value)
            sagging[name], hogging[name] = max(values), -min(values)
        found[location] = {"bottom": sagging, "top": hogging}
    return found


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedJointTests(unittest.TestCase):
    def test_every_recorded_moment_is_the_worst_load_with_the_raise_of_its_joints(self):
        for name, report in RECORDS.items():
            raises, raised = expected_raises(report), 0
            for index, row in enumerate(report[KEY]["beams"]):
                worst = worst_moments(report, raises, index)
                for location, faces in row["flexure"].items():
                    for face, entry in faces.items():
                        most = max(max(worst[location][face].values()), 0.0)
                        with self.subTest(record=name, beam=index, location=location, face=face):
                            self.assertAlmostEqual(entry["moment_nm"], most, delta=1e-6 * max(most, 1.0))
                            self.assertGreaterEqual(entry["sway_raise_nm"], 0.0)
                            if most:
                                self.assertAlmostEqual(entry["moment_nm"], worst[location][face][entry["combination"]],
                                                       delta=1e-6 * most)
                            raised += entry["sway_raise_nm"] > 0
            self.assertGreater(raised, 40, name)

    def test_only_beams_at_a_swaying_story_are_raised_and_the_story_rows_say_why(self):
        for name, report in RECORDS.items():
            block = report[KEY][JOINTS_KEY]
            members = parts(report)[0]
            with self.subTest(record=name):
                self.assertEqual((block["code"], block["clause"], block["raise_limit"], block["beyond_limit"]),
                                 ("KDS 14 20 20", "4.4.7 (5)", 1.4, []))
                sways = {row["id"] for row in block["stories"] if max(row["sway_factor"].values()) > 1}
                self.assertEqual(sways, {"L02", "L03", "L04", "L05"})
                for row in block["stories"]:
                    for axis, factor in row["sway_factor"].items():
                        index = row["stability_index"][axis]
                        self.assertAlmostEqual(factor, 1.0 / (1.0 - index) if index > 0.05 else 1.0, places=12)
                touched = {beam["level"] for beam, row in zip(members["beams"], report[KEY]["beams"], strict=True)
                           if any(entry["sway_raise_nm"] > 0 for faces in row["flexure"].values() for entry in faces.values())}
                self.assertEqual(touched, sways | {"L01"})


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class SharingTests(unittest.TestCase):
    COLUMNS = [{"story": story, "x_m": x, "y_m": 0.0} for story in ("L01", "L02") for x in (0.0, 4.0, 10.0)]
    BEAMS = [{"level": story, "direction": "x", "start_xy_m": [a, 0.0], "end_xy_m": [b, 0.0]}
             for story in ("L01", "L02") for a, b in ((0.0, 4.0), (4.0, 10.0))]

    def forces(self):
        import numpy as np

        values = np.zeros((6, 8))
        values[:, 5] = [90e3, 95e3, 85e3, -20e3, 30e3, 25e3]
        values[:, 7] = [60e3, 80e3, 50e3, 40e3, 55e3, 35e3]
        factors = np.ones((6, 2))
        factors[:, 0] = [1.0, 1.0, 1.0, 1.10, 1.10, 1.10]
        factors[:3, 0] = 1.20
        return values, factors

    def test_what_the_columns_gain_at_a_joint_is_what_its_beams_take(self):
        values, factors = self.forces()
        layout = joint_moments.joints(self.COLUMNS, self.BEAMS)
        rows = joint_moments.shared(layout, values, factors, True)
        inner = 0.2 * 80e3 + 0.1 * 30e3
        self.assertAlmostEqual(-rows[0][2], inner * 0.6, places=6)
        self.assertAlmostEqual(-rows[1][1], inner * 0.4, places=6)
        self.assertAlmostEqual(-rows[0][1], 0.2 * 60e3 - 0.1 * 20e3, places=6)
        self.assertAlmostEqual(-rows[1][2], 0.2 * 50e3 + 0.1 * 25e3, places=6)
        self.assertAlmostEqual(-rows[2][1], 0.1 * 40e3, places=6)
        for row, span in zip(rows, (4.0, 6.0, 4.0, 6.0), strict=True):
            self.assertAlmostEqual(row[0], (row[1] + row[2]) / span, places=6)
            self.assertAlmostEqual(row[3], (row[2] - row[1]) / 2, places=6)
        unsigned = joint_moments.shared(layout, values, factors, False)
        self.assertAlmostEqual(unsigned[0][1], 0.2 * 60e3 + 0.1 * 20e3, places=6)
        self.assertAlmostEqual(unsigned[0][0], (unsigned[0][1] + unsigned[0][2]) / 4.0, places=6)
        self.assertAlmostEqual(unsigned[0][3], abs(unsigned[0][1] - unsigned[0][2]) / 2, places=6)
        self.assertGreaterEqual(float(unsigned.min()), 0.0)

    def test_a_beam_along_y_turns_the_sense_of_its_shear(self):
        import numpy as np

        columns = [{"story": "L01", "x_m": 0.0, "y_m": y} for y in (0.0, 5.0)]
        beams = [{"level": "L01", "direction": "y", "start_xy_m": [0.0, 0.0], "end_xy_m": [0.0, 5.0]}]
        values = np.zeros((2, 8))
        values[:, 6] = [-30e3, -20e3]
        row = joint_moments.shared(joint_moments.joints(columns, beams), values, np.full((2, 2), 1.1), True)[0]
        self.assertEqual([round(float(value), 6) for value in row], [-1000.0, 3000.0, 2000.0, -500.0])

    def test_no_raise_is_taken_beyond_the_limit_of_the_code(self):
        values, factors = self.forces()
        layout = joint_moments.joints(self.COLUMNS, self.BEAMS)
        far = joint_moments.shared(layout, values, factors * 0 + 1e6, True)
        limit = joint_moments.shared(layout, values, factors * 0 + 1.4, True)
        self.assertEqual(far.tolist(), limit.tolist())
        report = RECORDS["response spectrum"]
        state = state_of(report)
        soft = {**state, "flexibility": [[6 * value for value in row] for row in state["flexibility"]]}
        columns, lateral = seismic_design.column_forces(report)
        combos = [(row["equation"], row["factors"]) for row in report[SEISMIC_KEY][load_combinations.DESIGN_KEY]["combinations"]]
        members = report[member_forces.KEY]
        found = joint_moments.raises(members["columns"], members["beams"], columns, combos, soft, report["model"], lateral)
        self.assertEqual(found["block"]["beyond_limit"], ["L02", "L03", "L04", "L05"])
        self.assertEqual(set(found["extra"]), {"1.7-5", "1.7-7"})


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class SecondOrderTests(unittest.TestCase):
    def test_recorded_sway_flexibility_is_that_of_the_cracked_frame(self):
        import openseespy.opensees as ops

        report = RECORDS["response spectrum"]
        fresh = rc_columns.sway_flexibility(ops, frame_of(report), 40.0)
        for row, kept in zip(fresh, report[KEY][JOINTS_KEY]["sway_flexibility_per_n"], strict=True):
            for value, stored in zip(row, kept, strict=True):
                self.assertAlmostEqual(value / stored, 1.0, places=9)

    def test_raised_beam_moments_follow_a_second_order_analysis_of_the_cracked_frame(self):
        import numpy as np
        import openseespy.opensees as ops

        from windforma import p_delta
        from windforma.frame_analysis import section_properties

        report = RECORDS["response spectrum"]
        members, gravity = report[member_forces.KEY], report[load_combinations.KEY]["cases"]
        stories = [level["id"] for level in report["levels"]]
        frame = frame_of(report)
        frame.model["youngs_modulus_pa"] = 8500.0 * (40.0 + 4.0) ** (1 / 3) * 1e6
        frame.sections = section_properties(frame.model)
        for kind, share in (("column", 0.7), ("beam", 0.35)):
            frame.sections[kind] = {key: value * share if key.startswith("inertia") else value
                                    for key, value in frame.sections[kind].items()}
        weight = np.zeros(len(stories))
        for index, row in enumerate(members["columns"]):
            weight[stories.index(row["story"])] -= (1.2 * gravity[DEAD]["columns"][index][0] + gravity[LIVE]["columns"][index][0]
                                                    + 0.5 * gravity[ROOF_LIVE]["columns"][index][0])
        floors = weight - np.append(weight[1:], 0.0)
        layout = joint_moments.joints(members["columns"], members["beams"])
        level_of = [stories.index(row["story"]) for row in members["columns"]]
        index = weight[:, None] * np.array(report[KEY][JOINTS_KEY]["sway_flexibility_per_n"])
        for axis in (0, 1):
            pushes = np.zeros((len(stories), 6))
            pushes[:, axis] = np.array(frame.masses) * np.array(frame.zs)
            frame.apply = lambda solver, _, pushes=pushes: [solver.load(tag, *(float(value) for value in row))
                                                            for tag, row in zip(frame.masters, pushes, strict=True)]
            solved = []
            for load in (1e-9 * floors, floors):
                try:
                    p_delta.loaded_sway(ops, frame, load, None)
                    solved.append(member_forces.read(ops, frame))
                finally:
                    ops.wipe()
            (columns, first), (_, second) = solved
            ours = first + joint_moments.shared(layout, columns, (1.0 / (1.0 - index))[level_of], True)
            ruled = first + joint_moments.shared(layout, columns, np.where(index > 0.05, 1.0 / (1.0 - index), 1.0)[level_of], True)
            for beam, row in enumerate(members["beams"]):
                if row["direction"] == "xy"[axis]:
                    self.assertGreater(min(ruled[beam][pick] / second[beam][pick] for pick in (0, 1, 2)), 0.95)
                if row["direction"] != "xy"[axis] or row["level"] not in ("L01", "L02", "L03", "L04", "L05"):
                    continue
                for pick in (0, 1, 2):
                    with self.subTest(beam=beam, force=pick):
                        self.assertAlmostEqual(ours[beam][pick] / second[beam][pick], 1.0, delta=0.015)
                        self.assertGreater(second[beam][pick] / first[beam][pick], 1.04)


if __name__ == "__main__":
    unittest.main()
