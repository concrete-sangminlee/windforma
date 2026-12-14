import copy
import csv
from importlib.util import find_spec
from io import StringIO
import json
from math import sqrt
import unittest

from windforma.member_forces import (
    AMPLIFIED_PART, BEAM_FORCES, COLUMN_FORCES, EACH_DIRECTION, HUNDRED_THIRTY, KEY, ORTHOGONAL_SHARE, SRSS, TORSION_PART,
    combined, design_block, member_csv, orthogonal,
)
from windforma.seismic_design import KEY as DESIGN_KEY, spectrum_design_values
from windforma.time_history import LIMITS
from windforma.workspace_example import SPECTRUM, SPECTRUM_RECORD, SUITE_DESIGN

from test_time_history import model


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(SPECTRUM_RECORD.read_bytes())
SQUARE = {"story_heights_m": [4.0], "story_mass_kg": [400000.0], "modes": 3, "column_lines_x_m": [-3.0, 3.0],
          "column_lines_y_m": [-3.0, 3.0]}
BOTH = {"record_scale": {"x": 1.0, "y": 1.0}}
NARROW = {"column_lines_x_m": [-28.0, -21.0, -14.0, -7.0, 0.0, 7.0, 14.0, 21.0, 28.0], "column_lines_y_m": [-3.5, 3.5],
          "modes": 9, **BOTH}
LOW = {"sds_g": 0.2, "sd1_g": 0.08, "long_period_s": 5.0}


def factors(code):
    return {axis: code["force_factor"] * row["correction_factor"] for axis, row in code["directions"].items()}


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class CombinationTests(unittest.TestCase):
    def test_hundred_thirty_takes_the_larger_sum_and_srss_the_root(self):
        import numpy as np

        first, second = np.array([[10.0, 2.0]]), np.array([[3.0, 5.0]])
        values, leading = orthogonal(first, second, HUNDRED_THIRTY)
        self.assertEqual(ORTHOGONAL_SHARE, 0.3)
        np.testing.assert_allclose(values, [[10.9, 5.6]], rtol=1e-15)
        self.assertEqual(leading.tolist(), [["x", "y"]])
        values, _ = orthogonal(first, second, SRSS)
        np.testing.assert_allclose(values, [[sqrt(109), sqrt(29)]], rtol=1e-15)

    def test_torsion_is_added_on_the_unfavourable_side_and_the_category_picks_the_rule(self):
        import numpy as np

        def direction(column, twist, raised):
            return {"columns": [column], "beams": [[1.0, -2.0, 3.0]],
                    TORSION_PART: {"columns": [twist], "beams": [[0.0, 0.0, 0.0]]},
                    AMPLIFIED_PART: {"columns": [raised], "beams": [[0.0, 0.0, 0.0]]}}

        block = {"directions": {"x": direction([-10.0] * 8, [1.0] * 8, [2.0] * 8),
                                "y": direction([4.0] * 8, [-1.0] * 8, [-3.0] * 8)}}
        result = combined(block, {"x": 0.5, "y": 0.25}, False, "D")
        np.testing.assert_allclose(result["effects"]["x"]["columns"][0], [5.5] * 8)
        np.testing.assert_allclose(result["effects"]["y"]["columns"][0], [1.25] * 8)
        self.assertEqual(result["governing"], HUNDRED_THIRTY)
        np.testing.assert_allclose(result["rules"]["columns"][HUNDRED_THIRTY][0][0], [5.5 + 0.3 * 1.25] * 8)
        raised = combined(block, {"x": 0.5, "y": 0.25}, True, "C")
        self.assertEqual((raised["torsion"], raised["governing"]), (AMPLIFIED_PART, EACH_DIRECTION))
        np.testing.assert_allclose(raised["rules"]["columns"][EACH_DIRECTION][0][0], [6.0] * 8)
        single = combined(block, {"y": 0.25}, False, "D")
        self.assertEqual((single["axes"], list(single["rules"]["columns"]), single["governing"]), (["y"], [EACH_DIRECTION],
                                                                                                    EACH_DIRECTION))


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedMemberForceTests(unittest.TestCase):
    def test_record_lists_every_member_and_balances_the_floors(self):
        block = RECORD[KEY]
        frame = RECORD["frame"]
        self.assertEqual((len(block["columns"]), len(block["beams"])), (frame["column_count"], frame["beam_count"]))
        self.assertEqual((block["column_forces"], block["beam_forces"]), (list(COLUMN_FORCES), list(BEAM_FORCES)))
        self.assertTrue(RECORD["checks"]["member_equilibrium"])
        self.assertLessEqual(block["equilibrium_relative"], LIMITS["solver_relative"])
        self.assertEqual(block["equilibrium_relative"], RECORD["errors"]["member_equilibrium_relative"])
        for axis in ("x", "y"):
            direction = block["directions"][axis]
            self.assertEqual(set(direction), {"columns", "beams", TORSION_PART})
            self.assertTrue(all(value >= 0 for row in direction["columns"] for value in row))

    def test_bundled_design_combines_the_directions_by_hundred_thirty_in_category_d(self):
        import numpy as np

        code = RECORD[DESIGN_KEY]
        members = code[KEY]
        self.assertEqual((members["seismic_design_category"], members["clause"], members["governing_rule"]),
                         ("D", "8.1.3.3", HUNDRED_THIRTY))
        self.assertEqual(members, design_block(RECORD, factors(code), code["accidental_torsion"]["amplified"], "D"))
        self.assertEqual(members["force_factor"], factors(code))
        x, y = (RECORD[KEY]["directions"][axis] for axis in ("x", "y"))
        first = members["stories"][0]["columns"]["axial_n"][HUNDRED_THIRTY]
        index = first["member"]
        design_x = members["force_factor"]["x"] * (abs(x["columns"][index][0]) + abs(x[TORSION_PART]["columns"][index][0]))
        design_y = members["force_factor"]["y"] * (abs(y["columns"][index][0]) + abs(y[TORSION_PART]["columns"][index][0]))
        self.assertAlmostEqual(first["value"], max(design_x + 0.3 * design_y, 0.3 * design_x + design_y), delta=1e-6)
        column = RECORD[KEY]["columns"][index]
        self.assertEqual((column["story"], abs(column["x_m"]), abs(column["y_m"])), ("L01", 6.0, 6.5))
        alone = members["stories"][0]["columns"]["axial_n"][EACH_DIRECTION]["value"]
        self.assertGreater(first["value"], 1.2 * alone)
        axial = np.array([row["columns"]["axial_n"][HUNDRED_THIRTY]["value"] for row in members["stories"]])
        self.assertTrue(np.all(np.diff(axial) < 0))

    def test_csv_lists_every_component_of_every_member(self):
        rows = list(csv.DictReader(StringIO(member_csv(RECORD, RECORD[DESIGN_KEY]))))
        frame = RECORD["frame"]
        self.assertEqual(len(rows), frame["column_count"] * len(COLUMN_FORCES) + frame["beam_count"] * len(BEAM_FORCES))
        self.assertEqual({row["governing_rule"] for row in rows}, {HUNDRED_THIRTY})
        for row in rows:
            x, y = float(row["design_x_direction"]), float(row["design_y_direction"])
            self.assertAlmostEqual(float(row["combined_100_30"]), max(x + 0.3 * y, 0.3 * x + y), delta=1e-9 * max(x, y, 1))
            self.assertAlmostEqual(float(row["combined_srss"]), sqrt(x * x + y * y), delta=1e-9 * max(x, y, 1))
            self.assertEqual(row["governing_value"], row["combined_100_30"])
        first = RECORD[DESIGN_KEY][KEY]["stories"][0]["columns"]["axial_n"][HUNDRED_THIRTY]
        place = RECORD[KEY]["columns"][first["member"]]
        match = [row for row in rows if row["member"] == "column" and row["story_id"] == "L01" and row["force"] == "axial_n"
                 and float(row["x_m"]) == place["x_m"] and float(row["y_m"]) == place["y_m"]]
        self.assertEqual(float(match[0]["combined_100_30"]), first["value"])

    def test_record_without_member_forces_still_gives_design_values(self):
        report = copy.deepcopy(RECORD)
        del report[KEY], report[DESIGN_KEY]
        block = spectrum_design_values(report, SUITE_DESIGN)
        self.assertNotIn(KEY, block)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesMemberForceTests(unittest.TestCase):
    def test_square_one_story_frame_by_hand(self):
        import numpy as np
        from windforma.spectrum_analysis import analyze_response_spectrum

        report = analyze_response_spectrum(model(**SQUARE), SPECTRUM)
        self.assertTrue(report["verified"], report["checks"])
        columns = np.array(report[KEY]["directions"]["x"]["columns"])
        shear = report["directions"]["x"]["base_shear_n"] / 4
        np.testing.assert_allclose(columns[:, 1], shear, rtol=1e-9)
        np.testing.assert_allclose(columns[:, 2], 0.0, atol=1e-9 * shear)
        np.testing.assert_allclose(columns[:, 5] + columns[:, 7], shear * 4.0, rtol=1e-9)
        axial = columns[:, 0]
        np.testing.assert_allclose(axial, axial[0], rtol=1e-9)
        np.testing.assert_allclose(4 * columns[:, 5] + 4 * 3.0 * axial, 4 * shear * 4.0, rtol=1e-9)

    def test_square_frame_in_category_d_combines_and_in_category_b_does_not(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        raw = model(**SQUARE, **BOTH)
        strong = analyze_response_spectrum(raw, SPECTRUM, design=SUITE_DESIGN)
        self.assertTrue(strong["verified"], strong["checks"])
        members = strong[DESIGN_KEY][KEY]
        self.assertEqual((members["seismic_design_category"], members["governing_rule"]), ("D", HUNDRED_THIRTY))
        axial = members["stories"][0]["columns"]["axial_n"]
        self.assertAlmostEqual(axial[HUNDRED_THIRTY]["value"], 1.3 * axial[EACH_DIRECTION]["value"], delta=1e-6 * axial[
            EACH_DIRECTION]["value"])
        self.assertAlmostEqual(axial[SRSS]["value"], sqrt(2) * axial[EACH_DIRECTION]["value"], delta=1e-6 * axial[
            EACH_DIRECTION]["value"])
        weak = analyze_response_spectrum(raw, LOW, design={"system": "rc_intermediate_moment_frame", "seismic_class": "ii"})
        members = weak[DESIGN_KEY][KEY]
        self.assertEqual((members["seismic_design_category"], members["clause"], members["governing_rule"]),
                         ("B", "8.1.3.1", EACH_DIRECTION))

    def test_amplified_torsion_feeds_the_member_forces_of_an_irregular_plan(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        report = analyze_response_spectrum(model(**NARROW), SPECTRUM, design=SUITE_DESIGN)
        self.assertTrue(report["verified"], report["checks"])
        self.assertIn(AMPLIFIED_PART, report[KEY]["directions"]["y"])
        self.assertTrue(report[DESIGN_KEY]["accidental_torsion"]["amplified"])
        self.assertEqual(report[DESIGN_KEY][KEY]["torsion"], AMPLIFIED_PART)
        self.assertLessEqual(report["errors"]["member_equilibrium_relative"], LIMITS["solver_relative"])

    def test_p_delta_frame_still_balances(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        report = analyze_response_spectrum(model(**BOTH, p_delta_gravity_factor=1.0), SPECTRUM)
        self.assertTrue(report["checks"]["member_equilibrium"], report["errors"])
        self.assertLessEqual(report["errors"]["member_equilibrium_relative"], 1e-9)


if __name__ == "__main__":
    unittest.main()
