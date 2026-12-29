import json
from types import SimpleNamespace
import unittest

from windforma import load_combinations, rc_columns, rc_cutoffs, workspace_combinations
from windforma.load_combinations import DEAD, DEAD_STAGED, KEY, LIVE, ONE_FLOOR, ROOF_LIVE, SNOW

from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, RECORDS
from test_time_history import model


OFFICE = {"live_load_kn_m2": 4.0, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
LONG = {"story_heights_m": [4.0, 3.5, 3.5], "story_mass_kg": [250000.0, 250000.0, 180000.0], "modes": 9,
        "column_lines_x_m": [0.0, 6.0, 13.0, 18.0], "column_lines_y_m": [0.0, 5.0, 12.0], "column_width_x_m": 0.4, "column_depth_y_m": 0.4}


def lines(x, y):
    return SimpleNamespace(xs=x, ys=y)


class ArrangementTests(unittest.TestCase):
    def test_every_second_bay_and_two_bays_side_by_side(self):
        found = {row["name"]: (row["direction"], row["kind"], row["spans"]) for row in load_combinations.arrangements(lines([0, 1, 2, 3, 4], [0, 1, 2]))}
        self.assertEqual(found, {"x_alternate_1": ("x", "alternate", [0, 2]), "x_alternate_2": ("x", "alternate", [1, 3]),
                                 "x_adjacent_1": ("x", "adjacent", [0, 1]), "x_adjacent_2": ("x", "adjacent", [1, 2]),
                                 "x_adjacent_3": ("x", "adjacent", [2, 3]), "y_alternate_1": ("y", "alternate", [0]),
                                 "y_alternate_2": ("y", "alternate", [1])})
        self.assertEqual(load_combinations.arrangements(lines([0, 1], [0, 1])), [])
        self.assertEqual({row["direction"] for row in load_combinations.arrangements(lines([0, 1], [0, 1, 2]))}, {"y"})

    @unittest.skipUnless(HAS_NUMPY, "requires numpy")
    def test_sums_for_columns_pair_the_moment_of_one_bay_with_all_of_the_weight(self):
        import numpy as np

        def row(axial, moment):
            return np.array([[axial, 0.0, 0.0, 0.0, moment, 0.0, 0.0, 0.0]])

        cases = {DEAD: row(-100, 1), LIVE: row(-20, 2), ROOF_LIVE: row(-4, 0), SNOW: row(-6, 0), "live@x_alternate_1": row(-9, 7),
                 "roof_live@x_alternate_1": row(-3, 1), "live@x_adjacent_1": row(-1, 99)}
        terms = {DEAD: 1.2, LIVE: 1.0, ROOF_LIVE: 0.5}
        sums = {tuple(value[0, [0, 4]]) for value in rc_columns.live_sums(cases, terms, np.zeros((1, 8)))}
        self.assertEqual(sums, {(0, 0), (-20, 2), (-2, 0), (-22, 2), (-9, 7), (-1.5, 0.5), (-10.5, 7.5), (-20, 7), (-2, 0.5), (-22, 7.5)})
        snowy = {tuple(value[0, [0, 4]]) for value in rc_columns.live_sums(cases, {DEAD: 1.2, LIVE: 1.0, SNOW: 0.5}, np.zeros((1, 8)))}
        self.assertEqual(snowy, {(0, 0), (-20, 2), (-3, 0), (-23, 2), (-9, 7), (-12, 7), (-20, 7), (-23, 7)})
        self.assertEqual(len(rc_columns.live_sums({DEAD: cases[DEAD], LIVE: cases[LIVE]}, {DEAD: 1.2, LIVE: 1.0}, np.zeros((1, 8)))), 2)

    @unittest.skipUnless(HAS_NUMPY, "requires numpy")
    def test_a_combination_takes_the_worst_arrangement_of_each_load(self):
        import numpy as np

        cases = {DEAD: np.array([[10.0, 10.0]]), LIVE: np.array([[3.0, -1.0]]), "live@x_alternate_1": np.array([[5.0, 2.0]]),
                 "live@x_alternate_2": np.array([[-2.0, -3.0]]), ROOF_LIVE: np.array([[1.0, 1.0]])}
        high, low = load_combinations.extremes(cases, None, {DEAD: 1.0, LIVE: 2.0, ROOF_LIVE: 1.0})
        np.testing.assert_allclose((high, low), ([[21.0, 15.0]], [[6.0, 4.0]]))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class PlacedLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from windforma.time_history import building_frame, read_building
        import openseespy.opensees as ops

        cls.frame = building_frame(read_building(model(**LONG)))[0]
        cls.gravity = load_combinations.gravity_forces(ops, cls.frame, OFFICE)

    def test_only_the_named_bays_carry_the_load(self):
        applied = load_combinations.every_intensity(self.frame, self.gravity["floor_load_n_m2"])
        widths = {"x": [6.0, 7.0, 5.0], "y": [5.0, 7.0]}
        for row in self.gravity["live_arrangements"]["sets"]:
            across = 12.0 if row["direction"] == "x" else 18.0
            area = across * sum(widths[row["direction"]][bay] for bay in row["spans"])
            intensity = applied[f'live@{row["name"]}']
            total = 0.0
            for values, (_, level, i, j, direction) in zip(intensity, self.frame.beams, strict=True):
                length = widths[direction][i if direction == "x" else j]
                total += float(values.sum()) * length / load_combinations.SEGMENTS
                if level == 3:
                    self.assertFalse(values.any())
                if direction == row["direction"]:
                    self.assertEqual(bool(values.any()), level < 3 and (i if direction == "x" else j) in row["spans"], row["name"])
            self.assertAlmostEqual(total, 2 * 4000.0 * area, delta=1e-6 * total)

    def test_the_two_halves_of_a_floor_add_up_to_the_whole(self):
        import numpy as np

        cases = self.gravity["cases"]
        for case in (LIVE, ROOF_LIVE):
            for kind in ("columns", "beams"):
                whole = np.array(cases[case][kind])
                for axis in "xy":
                    halves = sum(np.array(cases[f"{case}@{axis}_alternate_{first}"][kind]) for first in (1, 2))
                    np.testing.assert_allclose(halves, whole, atol=1e-8 * np.abs(whole).max())
                pairs = sum(np.array(cases[f"{case}@x_adjacent_{first}"][kind]) for first in (1, 2))
                middle = np.array(cases[f"{case}@x_alternate_2"][kind])
                np.testing.assert_allclose(pairs - middle, whole, atol=1e-8 * np.abs(whole).max())
        self.assertLess(self.gravity["equilibrium_relative"], 1e-9)

    def test_the_load_of_one_floor_alone_bends_its_beams_more_than_the_same_bays_on_every_floor(self):
        import numpy as np
        import openseespy.opensees as ops

        applied = load_combinations.every_intensity(self.frame, self.gravity["floor_load_n_m2"])
        levels = np.array([level for _, level, _, _, _ in self.frame.beams])
        cases, heavier = self.gravity["cases"], 0
        names = [name for name in cases if name.endswith(ONE_FLOOR)]
        self.assertEqual(len(names), len(self.gravity["live_arrangements"]["sets"]) + 1)
        self.assertEqual(names[0], "live@whole_one_floor")
        self.assertFalse([name for name in names if not name.startswith("live@")])
        for name in names:
            stored, together = (np.array(cases[key]["beams"]) for key in (name, name.removesuffix("@whole" + ONE_FLOOR).removesuffix(ONE_FLOOR)))
            for level in (1, 2):
                here = levels == level
                _, alone, _ = load_combinations.solve_case(ops, self.frame, np.where(here[:, None], applied[name], 0.0))
                np.testing.assert_allclose(stored[here], alone[here], atol=1e-9 * np.abs(alone).max())
                heavier += int(np.sum(np.abs(alone[here][:, 3]) > 1.02 * np.abs(together[here][:, 3])))
            np.testing.assert_array_equal(stored[levels == 3], together[levels == 3])
        self.assertGreater(heavier, 20)

    def test_a_roof_in_use_carries_ordinary_live_load_with_the_earthquake(self):
        import openseespy.opensees as ops

        terrace = {**OFFICE, "roof_live_load_kn_m2": 5.0}
        used = load_combinations.gravity_forces(ops, self.frame, {**terrace, "roof_in_use": True})
        self.assertEqual((used["floor_load_n_m2"][LIVE], used["floor_load_n_m2"][ROOF_LIVE]), ([4000.0, 4000.0, 5000.0], [0.0, 0.0, 0.0]))
        self.assertEqual(used["live_load_factor"], 0.5)
        self.assertEqual(load_combinations.live_factor({**terrace, "roof_live_load_kn_m2": 5.1, "roof_in_use": True}), 1.0)
        self.assertEqual(load_combinations.live_factor({**terrace, "roof_live_load_kn_m2": 5.1}), 0.5)
        unused = load_combinations.floor_loads(self.frame, terrace)
        self.assertEqual((unused[LIVE], unused[ROOF_LIVE]), ([4000.0, 4000.0, 0.0], [0.0, 0.0, 5000.0]))

    def test_a_loaded_bay_beside_empty_ones_bends_more_at_midspan(self):
        import numpy as np

        cases, names = self.gravity["cases"], self.frame.beams
        middle = [index for index, (_, level, i, _, direction) in enumerate(names) if direction == "x" and i == 1 and level < 3]
        whole, alone = (np.abs(np.array(cases[name]["beams"])[middle, 3]) for name in (LIVE, "live@x_alternate_2"))
        self.assertTrue((alone > 1.05 * whole).all(), alone / whole)
        inner = [index for index, (_, level, i, _) in enumerate(self.frame.columns) if i == 1 and level < 3]
        bent, plain = (np.abs(np.array(cases[name]["columns"])[inner][:, [5, 7]]).max(axis=1) for name in ("live@x_alternate_2", LIVE))
        self.assertTrue((bent > 1.2 * plain).all(), bent / plain)

    def test_the_loads_along_the_beams_match_the_solved_ends(self):
        import numpy as np

        applied, totals = (work(self.frame, self.gravity["floor_load_n_m2"]) for work in
                           (load_combinations.every_intensity, load_combinations.beam_totals))
        spans = np.array([load_combinations.beam_length(self.frame, i, j, direction) for _, _, i, j, direction in self.frame.beams])
        self.assertEqual(set(totals), set(self.gravity["cases"]))
        for name, forces in self.gravity["cases"].items():
            if name == DEAD_STAGED:
                continue
            self.assertEqual("columns" in forces, not name.endswith(ONE_FLOOR), name)
            values = rc_cutoffs.rc_beams.components(forces["beams"], totals[name], [beam[4] for beam in self.frame.beams])
            moment, _ = rc_cutoffs.curves(values, applied[name], spans, np.column_stack((spans, spans / 2)))
            np.testing.assert_allclose(moment, values[:, [3, 4]], atol=1e-6 * np.abs(values).max())

    def test_no_live_load_and_single_bays_need_no_arrangements(self):
        from windforma.time_history import building_frame, read_building
        import openseespy.opensees as ops

        empty = load_combinations.gravity_forces(ops, self.frame, {**OFFICE, "live_load_kn_m2": 0.0, "roof_live_load_kn_m2": 0.0})
        single = load_combinations.gravity_forces(ops, building_frame(read_building(model(**{
            **LONG, "column_lines_x_m": [0.0, 6.0], "column_lines_y_m": [0.0, 5.0]})))[0], OFFICE)
        for gravity, alone in ((empty, set()), (single, {"live@whole_one_floor"})):
            self.assertNotIn("live_arrangements", gravity)
            self.assertEqual(set(gravity["cases"]), {DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, *alone})

    def test_a_single_bay_bends_more_when_only_its_floor_is_loaded(self):
        from windforma.time_history import building_frame, read_building
        import numpy as np
        import openseespy.opensees as ops

        tall = {**LONG, "column_lines_x_m": [0.0, 9.0], "column_lines_y_m": [0.0, 9.0], "story_heights_m": [3.5] * 5, "story_mass_kg": [80000.0] * 5,
                "column_width_x_m": 0.6, "column_depth_y_m": 0.6, "beam_width_m": 0.4, "beam_depth_m": 0.7}
        frame, _ = building_frame(read_building(model(**tall)))
        cases = load_combinations.gravity_forces(ops, frame, {**OFFICE, "live_load_kn_m2": 12.0})["cases"]
        inner = [row for row, (_, level, *_) in enumerate(frame.beams) if level == 3]
        alone, together = (np.abs(np.array(cases[name]["beams"]))[inner, 3] for name in ("live@whole_one_floor", LIVE))
        self.assertTrue((alone > 1.05 * together).all(), alone / together)

    def test_outer_walls_stand_on_the_beams_at_the_edge(self):
        from windforma import floor_weight
        from windforma.time_history import building_frame, read_building
        import numpy as np

        entered = {"frame": "concrete", "slab_mm": 150.0, "finishes_kn_m2": 1.5, "roof_finishes_kn_m2": 1.5, "partitions_kn_m2": 1.0, "facade_kn_m2": 3.0}
        building = json.loads(model(**LONG))
        weighed = {**LONG, "story_mass_kg": floor_weight.masses_kg(building, entered), "floor_build_up": entered}
        frame, _ = building_frame(read_building(model(**weighed)))
        plain, _ = building_frame(read_building(model(**{key: value for key, value in weighed.items() if key != "floor_build_up"})))
        loads = load_combinations.floor_loads(frame, OFFICE)
        found, spread = (load_combinations.every_intensity(built, loads)[DEAD] for built in (frame, plain))
        steps = np.array([load_combinations.beam_length(frame, i, j, direction) / 16 for _, _, i, j, direction in frame.beams])
        levels = np.array([level for _, level, _, _, _ in frame.beams])
        rows = floor_weight.breakdown(building, entered)
        around = 2 * sum(frame.plan)
        for level, row in enumerate(rows, 1):
            here = levels == level
            self.assertAlmostEqual((found[here].sum(axis=1) * steps[here]).sum(), (spread[here].sum(axis=1) * steps[here]).sum(), delta=1e-3)
            share = 1 - row["facade_kn"] / sum(row.values())
            for index in np.flatnonzero(here):
                _, _, i, j, direction = frame.beams[index]
                edge = (j in (0, len(frame.ys) - 1)) if direction == "x" else (i in (0, len(frame.xs) - 1))
                np.testing.assert_allclose(found[index], share * spread[index] + (1000 * row["facade_kn"] / around if edge else 0.0), rtol=1e-9)
        typed, _ = building_frame(read_building(model(**{**weighed, "story_mass_kg": [mass * 1.1 for mass in weighed["story_mass_kg"]]})))
        self.assertEqual(load_combinations.edge_walls(typed), [0.0] * len(typed.zs))


class PageTests(unittest.TestCase):
    def test_results_say_whether_the_live_load_was_placed(self):
        report = json.loads(json.dumps(RECORDS["response spectrum"]))
        section = " ".join(workspace_combinations.combinations_section(report).split())
        self.assertIn("on every second bay and on any two bays side by side", section)
        self.assertIn("once with only the floor of the beam loaded", section)
        self.assertIn("in each of 4 arrangements", workspace_combinations.check_item(report)[2])
        for name in [name for name in report[KEY]["cases"] if "@" in name]:
            del report[KEY]["cases"][name]
        del report[KEY]["live_arrangements"]
        section = " ".join(workspace_combinations.combinations_section(report).split())
        self.assertIn("saved before Windforma placed the live load on part of the floor", section)
        self.assertIn("every live load covers a whole floor", section)
        self.assertNotIn("arrangements", workspace_combinations.check_item(report)[2])
        report["frame"].update(column_lines_x_m=[0, 6], column_lines_y_m=[0, 6])
        self.assertEqual(workspace_combinations.placement(report), "")

    @unittest.skipUnless(HAS_NUMPY, "requires numpy")
    def test_old_results_still_give_their_table(self):
        report = json.loads(json.dumps(RECORDS["response spectrum"]))
        for name in [name for name in report[KEY]["cases"] if "@" in name]:
            del report[KEY]["cases"][name]
        head = load_combinations.combination_csv(report, report["seismic_design"]).splitlines()[0]
        self.assertIn("dead,dead_staged,live,roof_live,seismic_design", head)
        head = load_combinations.combination_csv(RECORDS["response spectrum"], RECORDS["response spectrum"]["seismic_design"]).splitlines()[0]
        self.assertIn("live,live_largest,live_smallest,roof_live,roof_live_largest,roof_live_smallest,seismic_design", head)


if __name__ == "__main__":
    unittest.main()
