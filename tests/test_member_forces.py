from contextlib import redirect_stdout
import copy
import csv
from importlib.util import find_spec
from io import StringIO
import json
from math import sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from windforma import member_forces
from windforma.cli import main
from windforma.member_forces import (
    AMPLIFIED_PART, BEAM_FORCES, COLUMN_FORCES, EACH_DIRECTION, HUNDRED_THIRTY, KEY, ORTHOGONAL_SHARE, PEAK, SIMULTANEOUS, SRSS,
    TIME_HISTORY, TORSION_PART, combined, design_block, design_forces, envelope_error, history_member_csv, history_peaks, influence,
    first_largest, first_largest_along, largest, member_csv, orthogonal, simultaneous,
)
from windforma.seismic_design import KEY as DESIGN_KEY, spectrum_design_values
from windforma.time_history import GRAVITY_KEY, LIMITS, analyze_ground_motion
from windforma.workspace_example import SEISMIC_RECORD, SPECTRUM, SPECTRUM_RECORD, SUITE_DESIGN

from test_time_history import model, pulse


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORD = json.loads(SPECTRUM_RECORD.read_bytes())
SQUARE = {"story_heights_m": [4.0], "story_mass_kg": [300000.0], "modes": 3, "column_lines_x_m": [-3.0, 3.0],
          "column_lines_y_m": [-3.0, 3.0]}
BOTH = {"record_scale": {"x": 1.0, "y": 1.0}}
NARROW = {"column_lines_x_m": [-28.0, -21.0, -14.0, -7.0, 0.0, 7.0, 14.0, 21.0, 28.0], "column_lines_y_m": [-3.5, 3.5],
          "modes": 9, "story_mass_kg": [250000.0, 230000.0, 200000.0], **BOTH}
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

    def test_peaks_are_the_largest_absolute_products_in_any_chunk_size(self):
        import numpy as np

        random = np.random.default_rng(3)
        matrix, displacement = random.normal(size=(5, 4, 6)), random.normal(size=(37, 6))
        expected = np.abs(np.einsum("ced,td->tce", matrix, displacement)).max(axis=0)
        for entries in (1, 20, 100, 480, 10**6):
            with self.subTest(entries), patch.object(member_forces, "PEAK_ENTRIES", entries):
                np.testing.assert_allclose(history_peaks(matrix, displacement), expected, rtol=1e-13)

    def test_influence_returns_the_forces_of_each_vibration_shape(self):
        import numpy as np

        random = np.random.default_rng(5)
        mass = random.uniform(1.0, 9.0, size=6)
        shapes = np.linalg.qr(random.normal(size=(6, 6)))[0] / np.sqrt(mass)[:, None]
        np.testing.assert_allclose(shapes.T @ (mass[:, None] * shapes), np.eye(6), atol=1e-13)
        modal = random.normal(size=(6, 3, 8))
        matrix = influence(modal, SimpleNamespace(mass=mass, reduced_shapes=shapes))
        self.assertEqual(matrix.shape, (3, 8, 6))
        for mode in range(6):
            np.testing.assert_allclose(matrix @ shapes[:, mode], modal[mode], atol=1e-12)
        weights = random.normal(size=6)
        np.testing.assert_allclose(matrix @ (shapes @ weights), np.einsum("m,mce->ce", weights, modal), atol=1e-12)

    def test_envelope_error_is_relative_to_the_largest_force_and_the_largest_moment(self):
        import numpy as np

        columns = np.tile([200.0, 20.0, 30.0, 5.0, 1000.0, 400.0, 300.0, 100.0], (2, 1))
        beams = np.tile([50.0, 600.0, 500.0, 70.0], (3, 1))
        self.assertEqual(envelope_error((columns.copy(), beams[:, :3].copy()), (columns, beams)), 0.0)
        measured_columns, measured_beams = columns.copy(), beams[:, :3].copy()
        measured_columns[1, 6] += 2.0
        self.assertAlmostEqual(envelope_error((measured_columns, measured_beams), (columns, beams)), 2.0 / 1000.0, places=15)
        measured_columns[0, 2] -= 1.0
        self.assertAlmostEqual(envelope_error((measured_columns, measured_beams), (columns, beams)), 1.0 / 200.0, places=15)
        measured_beams[2, 0] += 0.5
        self.assertAlmostEqual(envelope_error((measured_columns, measured_beams), (columns, beams)), 0.5 / 50.0, places=15)
        self.assertEqual(envelope_error((columns * 0, beams[:, :3] * 0), (columns * 0, beams * 0)), 0.0)

    def test_simultaneous_components_share_one_factor_and_add_the_larger_torsion(self):
        import numpy as np

        def twist(column, beam):
            return {"columns": [column], "beams": [beam]}

        block = {"source": TIME_HISTORY, "design": {"columns": [[10.0, 4.0] + [0.0] * 6], "beams": [[6.0, 0.0, 2.0, 1.0]]},
                 TORSION_PART: {"x": {TORSION_PART: twist([1.0, -3.0] + [0.0] * 6, [0.5, 0.0, 0.0, 0.0]),
                                      AMPLIFIED_PART: twist([2.0, -6.0] + [0.0] * 6, [1.0, 0.0, 0.0, 0.0])},
                                "y": {TORSION_PART: twist([-2.0, 1.0] + [0.0] * 6, [0.0, 0.0, -4.0, 0.0])}}}
        result = simultaneous(block, 0.5, False)
        self.assertEqual((result["axes"], result["torsion"], result["governing"], list(result["rules"]["columns"])),
                         (["x", "y"], TORSION_PART, SIMULTANEOUS, [SIMULTANEOUS]))
        values, governing = result["rules"]["columns"][SIMULTANEOUS]
        np.testing.assert_allclose(values[0][:2], [0.5 * (10.0 + 2.0), 0.5 * (4.0 + 3.0)])
        self.assertEqual(governing[0][:2].tolist(), ["y", "x"])
        np.testing.assert_allclose(result["rules"]["beams"][SIMULTANEOUS][0], [[3.25, 0.0, 3.0, 0.5]])
        raised = design_forces(block, 0.5, True, "D")
        self.assertEqual((raised["torsion"], raised["governing"]), (AMPLIFIED_PART, SIMULTANEOUS))
        np.testing.assert_allclose(raised["rules"]["columns"][SIMULTANEOUS][0][0][:2], [6.0, 5.0])
        np.testing.assert_allclose(raised["effects"]["columns"]["torsion"]["y"][0][:2], [1.0, 0.5])
        np.testing.assert_allclose(raised["effects"]["columns"]["records"][0][:2], [5.0, 2.0])

    def test_members_that_tie_within_a_billionth_keep_the_first_place(self):
        import numpy as np

        values = np.array([[1.0, 3.0], [3.0 + 1e-12, 2.0], [3.0 + 1e-6, 1.0]])
        self.assertEqual(tuple(map(int, first_largest(values[:2]))), (0, 1))
        self.assertEqual(tuple(map(int, first_largest(values[1::-1]))), (0, 0))
        self.assertEqual(tuple(map(int, first_largest(values))), (2, 0))
        self.assertEqual(largest(values[:2], ("first", "second"), [0, 1]), (0, "second", 3.0 + 1e-12))
        self.assertEqual(largest(values[1::-1], ("first", "second"), [0, 1]), (0, "first", 3.0 + 1e-12))
        self.assertEqual(first_largest_along(np.array([[2.0, 5.0, -1.0], [2.0 + 1e-12, 5.1, -1.0 - 1e-12]])).tolist(), [0, 1, 0])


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
        self.assertAlmostEqual(float(match[0]["combined_100_30"]), first["value"], delta=1e-9 * first["value"])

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

    def test_one_story_record_peaks_satisfy_statics_and_match_the_opensees_envelope(self):
        import numpy as np

        report = analyze_ground_motion(model(**SQUARE), {"x": pulse(0.02, 200, 0.4)})
        self.assertTrue(report["verified"], report["checks"])
        self.assertTrue(report["checks"]["member_equilibrium"] and report["checks"]["member_envelope"])
        block = report[KEY]
        self.assertEqual((block["equilibrium_relative"], block["envelope_relative"]),
                         (report["errors"]["member_equilibrium_relative"], report["errors"]["member_envelope_relative"]))
        self.assertLess(block["envelope_relative"], 1e-9)
        columns, beams = np.array(block[PEAK]["columns"]), np.array(block[PEAK]["beams"])
        shear = abs(report["base_shear_n"]["x"]["signed"]) / 4
        np.testing.assert_allclose(columns[:, 1], shear, rtol=1e-9)
        np.testing.assert_allclose(columns[:, 2], 0.0, atol=1e-9 * shear)
        np.testing.assert_allclose(columns[:, 5] + columns[:, 7], shear * 4.0, rtol=1e-9)
        np.testing.assert_allclose(4 * columns[:, 5] + 4 * 3.0 * columns[:, 0], 4 * shear * 4.0, rtol=1e-9)
        along = [index for index, beam in enumerate(block["beams"]) if beam["direction"] == "x"]
        np.testing.assert_allclose(beams[along, 0], 2 * beams[along, 1] / 6.0, rtol=1e-9)
        np.testing.assert_allclose(beams[along, 0], columns[0, 0], rtol=1e-9)
        np.testing.assert_allclose(beams[along, 1], columns[0, 7], rtol=1e-9)
        across = [index for index in range(len(beams)) if index not in along]
        np.testing.assert_allclose(beams[across], 0.0, atol=1e-9 * shear)
        doubled = analyze_ground_motion(model(**SQUARE, record_scale={"x": 2.0}), {"x": pulse(0.02, 200, 0.4)})
        np.testing.assert_allclose(doubled[KEY][PEAK]["columns"], 2 * columns, rtol=1e-9, atol=1e-9 * shear)
        np.testing.assert_allclose(doubled[KEY][PEAK]["beams"], 2 * beams, rtol=1e-9, atol=1e-9 * shear)
        rows = list(csv.DictReader(StringIO(history_member_csv(report))))
        self.assertEqual(len(rows), 4 * len(COLUMN_FORCES) + 4 * len(BEAM_FORCES))
        self.assertEqual([float(row["elastic_peak"]) for row in rows[:len(COLUMN_FORCES)]], block[PEAK]["columns"][0])
        self.assertEqual((rows[0]["member"], rows[0]["story_id"], rows[0]["force"]), ("column", "L01", "axial_n"))
        self.assertEqual((rows[-1]["member"], rows[-1]["force"], float(rows[-1]["elastic_peak"])),
                         ("beam_y", "moment_mid_nm", block[PEAK]["beams"][-1][-1]))

    def test_envelope_check_fails_when_the_rebuilt_forces_are_wrong(self):
        exact = member_forces.influence

        def skewed(modal, system):
            return exact(modal, system) * 1.001

        with patch.object(member_forces, "influence", skewed):
            report = analyze_ground_motion(model(**SQUARE), {"x": pulse(0.02, 200, 0.4)})
        self.assertFalse(report["verified"])
        self.assertFalse(report["checks"]["member_envelope"])
        self.assertTrue(report["checks"]["member_equilibrium"])
        self.assertAlmostEqual(report["errors"]["member_envelope_relative"], 0.001, delta=1e-6)

    def test_two_way_record_with_p_delta_matches_the_opensees_envelope(self):
        import numpy as np

        raw = model(**BOTH, **{GRAVITY_KEY: 1.0})
        records = {"x": pulse(0.02, 200, 0.4), "y": pulse(0.02, 200, 0.55, 0.15)}
        report = analyze_ground_motion(raw, records)
        self.assertTrue(report["verified"], report["checks"])
        self.assertLess(report["errors"]["member_envelope_relative"], 1e-9)
        self.assertLess(report["errors"]["member_equilibrium_relative"], LIMITS["solver_relative"])
        columns = np.array(report[KEY][PEAK]["columns"])
        self.assertGreater(columns[:, 1].min(), 0.0)
        self.assertGreater(columns[:, 2].min(), 0.0)
        ground = [index for index, column in enumerate(report[KEY]["columns"]) if column["story"] == "L01"]
        for axis, component in (("x", 1), ("y", 2)):
            self.assertGreaterEqual(columns[ground, component].sum(), abs(report["levels"][0]["peak_story_shear_n"][axis]["signed"]) * 0.9)

    def test_bundled_record_states_the_peak_of_every_member(self):
        import numpy as np

        saved = json.loads(SEISMIC_RECORD.read_bytes())
        block, frame = saved[KEY], saved["frame"]
        self.assertEqual((len(block[PEAK]["columns"]), len(block[PEAK]["beams"])), (frame["column_count"], frame["beam_count"]))
        self.assertLess(saved["errors"]["member_envelope_relative"], 1e-9)
        self.assertTrue(np.all(np.array(block[PEAK]["columns"]) >= 0))
        rows = member_forces.history_rows(block)
        self.assertEqual([row["id"] for row in rows], [level["id"] for level in saved["levels"]])
        axial = [row["columns"]["axial_n"][PEAK]["value"] for row in rows]
        self.assertEqual(axial, sorted(axial, reverse=True))

    def test_ground_motion_command_prints_the_member_peaks(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "building.json").write_bytes(model(**SQUARE))
            (folder / "motion.csv").write_bytes(pulse(0.02, 200, 0.4))
            options = ["analyze-ground-motion", "--model", str(folder / "building.json"), "--record-x", str(folder / "motion.csv")]
            output = StringIO()
            with redirect_stdout(output):
                code = main(options)
            report = json.loads(output.getvalue())
            output = StringIO()
            with redirect_stdout(output):
                listed = main([*options, "--format", "members-csv"])
        self.assertEqual((code, listed, output.getvalue()), (0, 0, history_member_csv(report)))

    def test_p_delta_frame_still_balances(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        report = analyze_response_spectrum(model(**BOTH, p_delta_gravity_factor=1.0), SPECTRUM)
        self.assertTrue(report["checks"]["member_equilibrium"], report["errors"])
        self.assertLessEqual(report["errors"]["member_equilibrium_relative"], 1e-9)


if __name__ == "__main__":
    unittest.main()
