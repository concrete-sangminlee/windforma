import csv
import json
from io import StringIO
import unittest

from windforma import load_combinations, rc_bars, rc_columns, rc_cutoffs, rc_special, snow_load, wind_combinations, workspace_frame, workspace_snow
from windforma import workspace_combinations, workspace_time_history, workspace_wind_combinations
from windforma.load_combinations import DEAD, DESIGN_KEY, KEY, LIVE, ROOF_LIVE, SEISMIC, SNOW, WIND
from windforma.member_forces import KEY as MEMBERS_KEY
from windforma.seismic_design import KEY as SEISMIC_KEY

import test_rc_bars
from test_load_combinations import live_range
from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, OPTIONS


TOWN = {"ground_snow_kn_m2": 3.0, "exposure": "c", "heated": True, "importance": "1"}
OFFICE = {"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
FORM = {"ground_snow": "3", "snow_exposure": "c", "snow_heating": "yes", "snow_importance": "1"}


class RoofSnowTests(unittest.TestCase):
    def test_flat_roofs_worked_out_by_hand(self):
        for values, flat, least, load, governs in (
                (TOWN, 0.7 * 1.1 * 3, 1.1, 2.31, "flat_roof_snow"),
                ({**TOWN, "ground_snow_kn_m2": 0.5}, 0.385, 1.0, 1.0, "least_flat_roof_snow"),
                ({**TOWN, "ground_snow_kn_m2": 1.0}, 0.77, 1.1, 1.1, "least_flat_roof_snow"),
                ({"ground_snow_kn_m2": 1.0, "exposure": "d", "heated": False, "importance": "special"}, 1.10880, 1.2, 1.3588,
                 "flat_roof_snow_with_rain"),
                ({**TOWN, "ground_snow_kn_m2": 1.01}, 0.7777, 1.1, 1.1, "least_flat_roof_snow"),
                ({"ground_snow_kn_m2": 7.0, "exposure": "e", "heated": False, "importance": "special"}, 8.4672, 1.2, 8.4672, "flat_roof_snow"),
                ({"ground_snow_kn_m2": 2.0, "exposure": "a", "heated": True, "importance": "3"}, 0.896, 0.8, 0.896, "flat_roof_snow")):
            with self.subTest(values):
                found = snow_load.flat_roof(snow_load.read_inputs(values))
                self.assertAlmostEqual(found["flat_roof_kn_m2"], flat)
                self.assertAlmostEqual(found["least_kn_m2"], least)
                self.assertAlmostEqual(found["roof_snow_kn_m2"], load)
                self.assertEqual(found["governed_by"], governs)
                self.assertEqual(found["rain_kn_m2"], 0.25 if values["ground_snow_kn_m2"] <= 1 else 0.0)
                self.assertEqual(found["part_of_seismic_weight"], flat > 1.5)

    def test_wrong_inputs_are_refused(self):
        for change, message in (({"ground_snow_kn_m2": 0.4}, "at least 0.5"), ({"ground_snow_kn_m2": float("nan")}, "at least 0.5"),
                                ({"ground_snow_kn_m2": "1"}, "at least 0.5"), ({"exposure": "f"}, "exposure"), ({"heated": 1}, "heated"),
                                ({"importance": "4"}, "importance"), ({"extra": 1}, "needs the ground snow load")):
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                snow_load.read_inputs({**TOWN, **change})
        with self.assertRaisesRegex(ValueError, "at least 0.5"):
            load_combinations.read_gravity({**OFFICE, "snow": {**TOWN, "ground_snow_kn_m2": 0.1}})
        self.assertNotIn("snow", load_combinations.read_gravity(OFFICE))
        self.assertEqual(wind_combinations.read_inputs({**OFFICE, "snow": TOWN, "wind_load_multiplier": 2})["snow"], TOWN)


class CombinationTests(unittest.TestCase):
    def test_snow_takes_the_place_of_the_roof_live_load(self):
        block = {"live_load_factor": 0.5, "cases": dict.fromkeys((DEAD, LIVE, ROOF_LIVE, SNOW))}
        found = dict(load_combinations.combinations_of(block))
        self.assertEqual(found, {
            "1.7-1": {DEAD: 1.4}, "1.7-2": {DEAD: 1.2, LIVE: 1.6, ROOF_LIVE: 0.5}, "1.7-2S": {DEAD: 1.2, LIVE: 1.6, SNOW: 0.5},
            "1.7-3": {DEAD: 1.2, ROOF_LIVE: 1.6, LIVE: 0.5}, "1.7-3S": {DEAD: 1.2, SNOW: 1.6, LIVE: 0.5},
            "1.7-5": {DEAD: 1.2, SEISMIC: 1.0, LIVE: 0.5, SNOW: 0.2}, "1.7-7": {DEAD: 0.9, SEISMIC: 1.0}})
        self.assertFalse(any(ROOF_LIVE in terms and SNOW in terms for terms in found.values()))
        windy = dict(load_combinations.combinations_of({**block, "live_load_factor": 1.0}, wind_combinations.COMBINATIONS))
        self.assertEqual({name: terms for name, terms in windy.items() if SNOW in terms}, {
            "1.7-2S": {DEAD: 1.2, LIVE: 1.6, SNOW: 0.5}, "1.7-3S": {DEAD: 1.2, SNOW: 1.6, LIVE: 1.0}, "1.7-3WS": {DEAD: 1.2, SNOW: 1.6, WIND: 0.5},
            "1.7-4S": {DEAD: 1.2, WIND: 1.0, LIVE: 1.0, SNOW: 0.5}})
        del block["cases"][SNOW]
        self.assertEqual(load_combinations.combinations_of(block), load_combinations.factors(0.5))

    def test_rows_name_the_equation_of_the_code(self):
        block = {"live_load_factor": 0.5, "cases": dict.fromkeys((DEAD, SNOW))}
        rows = {row["equation"]: row for row in load_combinations.rows_of(load_combinations.combinations_of(block))}
        self.assertEqual((rows["1.7-3S"]["clause_equation"], rows["1.7-3S"]["formula"]), ("1.7-3", "1.2D + 1.6S + 0.5L"))
        self.assertNotIn("clause_equation", rows["1.7-3"])
        self.assertEqual(rows["1.7-5"]["formula"], "1.2D + 1.0E + 0.5L + 0.2S")
        windy = {row["equation"]: row for row in load_combinations.rows_of(
            load_combinations.combinations_of(block, wind_combinations.COMBINATIONS), wind_combinations.EQUATIONS)}
        self.assertEqual((windy["1.7-3WS"]["clause_equation"], windy["1.7-3WS"]["formula"]), ("1.7-3", "1.2D + 1.6S + 0.5W"))
        self.assertEqual(windy["1.7-4S"]["clause_equation"], "1.7-4")

    @unittest.skipUnless(HAS_NUMPY, "requires numpy")
    def test_member_designs_count_the_snow(self):
        import numpy as np

        cases = {DEAD: np.array([[-100.0]]), LIVE: np.array([[-20.0]]), ROOF_LIVE: np.array([[-5.0]]), SNOW: np.array([[-30.0]])}
        combos = load_combinations.combinations_of({"live_load_factor": 0.5, "cases": cases})
        table = rc_columns.cases_of(cases, combos, [("x", np.array([[7.0]]))])
        steady = {name: min(float(value[0, 0]) for value, other in zip(table["steady"], table["names"]) if other == name) for name, _ in combos}
        self.assertEqual({name: round(value, 9) for name, value in steady.items()},
                         {"1.7-1": -140.0, "1.7-2": -154.5, "1.7-2S": -167.0, "1.7-3": -138.0, "1.7-3S": -178.0, "1.7-5": -136.0, "1.7-7": -90.0})
        loads = {case: np.full((1, 16), size) for case, size in ((DEAD, 20e3), (LIVE, 0.0), (ROOF_LIVE, 0.0), (SNOW, 10e3))}
        found = rc_special.gravity_shears(loads, combos, np.array([6.0]), np.array([0.7]), 1.4)
        self.assertTrue(np.allclose(found["ends"], (1.2 * 20 + 0.2 * 10) * 5.3 / 2 * 1000))
        self.assertIn(SNOW, rc_cutoffs.LOADED)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class SnowyFrameTests(unittest.TestCase):
    run_command = test_rc_bars.LayoutCommandTests.run_command
    LOADS = ("--live-load", "2.5", "--roof-live-load", "1", *OPTIONS, "--column-bars", "4")
    SNOW = ("--ground-snow", "3", "--importance", "1")
    QUAKE = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i")
    BLOWN = ("analyze-frame", "--wind-load-multiplier", "2")

    @classmethod
    def setUpClass(cls):
        cls.reports = {name: json.loads(cls.run_command(cls(), *base, *cls.LOADS, *cls.SNOW)[1])
                       for name, base in (("earthquake", cls.QUAKE), ("wind", cls.BLOWN))}

    def test_the_snow_reaches_the_ground_and_every_check(self):
        for name, report in self.reports.items():
            gravity = report[KEY]
            area = report["frame"]["plan_m"][0] * report["frame"]["plan_m"][1]
            self.assertTrue(report["verified"], name)
            self.assertEqual(gravity["floor_load_n_m2"][SNOW][:-1], [0.0] * (len(report["levels"]) - 1))
            self.assertAlmostEqual(gravity["floor_load_n_m2"][SNOW][-1], 2310.0)
            self.assertAlmostEqual(gravity["total_load_n"][SNOW], 2310.0 * area, delta=1e-3)
            members = report.get("members") or report[MEMBERS_KEY]
            ground = [force[0] for force, column in zip(gravity["cases"][SNOW]["columns"], members["columns"], strict=True)
                      if column["story"] == report["levels"][0]["id"]]
            self.assertAlmostEqual(sum(ground), -2310.0 * area, delta=1e-3)
            for snow, roof in zip(gravity["cases"][SNOW]["beams"], gravity["cases"][ROOF_LIVE]["beams"], strict=True):
                for one, other in zip(snow, roof, strict=True):
                    self.assertAlmostEqual(one, 2.31 * other, delta=1e-3)
            for part in ("beam_design_strength", "column_design_strength", "bar_layout_strength", "bar_cutoff_moments", "gravity_equilibrium"):
                self.assertTrue(report["checks"][part], (name, part))
            self.assertTrue(rc_bars.KEY in report)

    def test_half_of_the_snow_may_be_missing_from_some_bays(self):
        import numpy as np

        for name, report in self.reports.items():
            cases, sets = report[KEY]["cases"], report[KEY]["live_arrangements"]["sets"]
            self.assertEqual({case for case in cases if case.startswith("snow@")}, {f'snow@{row["name"]}' for row in sets}, name)
            for row in sets:
                for kind in ("columns", "beams"):
                    snow, roof, placed, whole = (np.array(cases[key][kind]) for key in (
                        f'snow@{row["name"]}', SNOW, f'roof_live@{row["name"]}', ROOF_LIVE))
                    np.testing.assert_allclose(snow, 2.31 * (whole + placed) / 2, atol=1e-7 * np.abs(roof).max())
            middle = [np.array(cases[key]["beams"])[:, 3] for key in (SNOW, *(f'snow@{row["name"]}' for row in sets))]
            self.assertGreater(np.max(np.abs(middle[1:])), 1.02 * np.max(np.abs(middle[0])))

    def test_the_roof_beams_follow_the_snow(self):
        for name, report in self.reports.items():
            combos = report[DESIGN_KEY] if name == "wind" else report[SEISMIC_KEY][DESIGN_KEY]
            roof = combos["stories"][-1]["beams"]["midspan_moment_nm"]
            self.assertEqual(roof["combination"], "1.7-3S", name)

    def test_the_table_lists_the_snow_and_its_combinations(self):
        report = self.reports["wind"]
        rows = list(csv.DictReader(StringIO(wind_combinations.combination_csv(report))))
        for row in rows[::7]:
            dead, staged, wind = (float(row[key]) for key in ("dead", "dead_staged", "wind_design"))
            live, snow = live_range(row, "live"), live_range(row, "snow")
            size = max(map(abs, (dead, *live, *snow, wind, 1.0)))
            for equation, share, terms in (("1.7-2S", 1.2, (*(1.6 * part for part in live), *(0.5 * part for part in snow))),
                                           ("1.7-3S", 1.2, (*(1.6 * part for part in snow), *(0.5 * part for part in live))),
                                           ("1.7-3WS", 1.2, (*(1.6 * part for part in snow), 0.5 * wind)),
                                           ("1.7-4S", 1.2, (wind, *(0.5 * part for part in (*live, *snow))))):
                self.assertAlmostEqual(float(row[f"{equation}_largest"]), share * max(dead, staged) + sum(max(term, 0) for term in terms),
                                       delta=1e-9 * size)
                self.assertAlmostEqual(float(row[f"{equation}_smallest"]), share * min(dead, staged) + sum(min(term, 0) for term in terms),
                                       delta=1e-9 * size)

    def test_the_pages_explain_the_snow(self):
        for report, module in ((self.reports["earthquake"], workspace_combinations), (self.reports["wind"], workspace_wind_combinations)):
            section = " ".join(module.combinations_section(report).split())
            for expected in ("Snow S is <strong>2.31 kN/m²</strong> on the roof, from 3 kN/m² on the ground: 0.7 × 1 × 1 × 1.1 × 3 = 2.31",
                             "<span>Eq. 1.7-3</span> 1.2D + 1.6S + 0.5L", "either the snow or the roof live load",
                             "half of it removed from every second bay", "drifts against a parapet"):
                self.assertIn(expected, section)
            for expected in ("does not contain it: add it to the roof mass", "47 kg/m²"):
                (self.assertIn if module is workspace_combinations else self.assertNotIn)(expected, section)
            self.assertNotIn("snow, rain", section)
            self.assertIn(" · S 2.31 kN/m²", workspace_combinations.facts_row(report)[1])
            self.assertIn("Snow S 360 kN" if module is workspace_combinations else "Snow S ", workspace_combinations.check_item(report)[2])

    def test_the_command_passes_every_choice_on(self):
        code, output, _ = self.run_command(*self.QUAKE, "--live-load", "2.5", "--ground-snow", "0.8", "--importance", "1", "--unheated",
                                           "--snow-exposure", "d")
        gravity = json.loads(output)[KEY]
        self.assertEqual((code, gravity["inputs"]["snow"]),
                         (0, {"ground_snow_kn_m2": 0.8, "exposure": "d", "heated": False, "importance": "1"}))
        self.assertAlmostEqual(gravity["snow_load"]["roof_snow_kn_m2"], 0.7 * 1.1 * 1.2 * 1.1 * 0.8 + 0.25)

    def test_commands_ask_for_what_the_snow_needs(self):
        for options, message in ((("--live-load", "2.5", "--ground-snow", "3"), "give --importance"),
                                 (("--ground-snow", "3", "--importance", "1"), "--ground-snow needs --live-load"),
                                 (("--live-load", "2.5", "--unheated"), "need --ground-snow"),
                                 (("--live-load", "2.5", "--ground-snow", "0.2", "--importance", "1"), "at least 0.5"),
                                 (("--live-load", "2.5", "--ground-snow", "3", "--importance", "3"), "--seismic-class i belongs to importance 1")):
            code, _, errors = self.run_command(*self.QUAKE, *options)
            self.assertEqual(code, 1)
            self.assertIn(message, errors)


class SnowPageTests(unittest.TestCase):
    def test_the_least_load_and_the_rain_are_explained(self):
        for change, expected in (({"ground_snow_kn_m2": 0.5}, "raised to the least load of a flat roof, 1.00 kN/m² (4.3.5)"),
                                 ({"ground_snow_kn_m2": 1.0, "exposure": "d", "heated": False, "importance": "special"},
                                  "plus 0.25 kN/m² for rain on the snow")):
            values = {**TOWN, **change}
            text = workspace_snow.sentence({KEY: {"inputs": {"snow": values}, "snow_load": snow_load.flat_roof(values)}})
            self.assertIn(expected, text)
            self.assertNotIn("roof mass", text)
        self.assertEqual((workspace_snow.sentence({KEY: {}}), workspace_snow.scope({}), workspace_snow.fact({KEY: {}})), ("", "", ""))

    def test_form_entries_become_options(self):
        self.assertEqual(workspace_snow.options(FORM, True), ["--ground-snow", "3.0", "--snow-exposure", "c", "--importance", "1"])
        self.assertEqual(workspace_snow.options({**FORM, "snow_heating": "no", "snow_exposure": "a", "snow_importance": "special"}, True),
                         ["--ground-snow", "3.0", "--snow-exposure", "a", "--importance", "special", "--unheated"])
        self.assertEqual(workspace_snow.options({**FORM, "ground_snow": " "}, False), [])
        for values, loads, message in ((FORM, False, "enter the live load"), ({**FORM, "ground_snow": "deep"}, True, "must be a number"),
                                       ({**FORM, "ground_snow": "0.4"}, True, "at least 0.5"), ({**FORM, "ground_snow": "inf"}, True, "at least 0.5"),
                                       ({**FORM, "snow_importance": ""}, True, "Importance of the building: choose"),
                                       ({**FORM, "snow_exposure": "z"}, True, "Wind on the roof: choose")):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                workspace_snow.options(values, loads)

    def test_both_forms_ask_for_the_snow_and_keep_the_entries(self):
        loaded = {**FORM, "live_load": "2.5", "wind_multiplier": "2", "snow_importance": "2"}
        self.assertEqual(workspace_frame.combination_options(loaded)[-6:], ["--ground-snow", "3.0", "--snow-exposure", "c", "--importance", "2"])
        self.assertEqual(workspace_time_history.gravity_choice(loaded, ["x"])[-6:], ["--ground-snow", "3.0", "--snow-exposure", "c", "--importance", "2"])
        self.assertTrue(set(workspace_snow.NAMES) <= set(workspace_time_history.FIELD_NAMES))
        stories = [{"id": "L01", "node_xyz_m": (0, 0, 4)}]
        for form in (workspace_time_history.setup_form("token", loaded), workspace_frame.setup_form("a", "b", "c", stories, loaded)):
            self.assertIn('name="ground_snow" type="number" step="any" min="0.5"\n        value="3"', form)
        self.assertIn('<option value="2" selected>2</option>', form)
        self.assertNotIn('name="snow_importance"', workspace_time_history.setup_form("token", loaded))
        for grade, importance in (("special", "special"), ("i", "1"), ("ii", "2")):
            options = workspace_time_history.gravity_choice({**loaded, "snow_importance": "", "seismic_class": grade}, ["x"])
            self.assertEqual(options[options.index("--importance") + 1], importance)


if __name__ == "__main__":
    unittest.main()
