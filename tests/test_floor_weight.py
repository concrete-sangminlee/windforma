from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma import floor_weight, workspace_floor_weight, workspace_time_history
from windforma.cli import main
from windforma.time_history import read_building

from test_time_history import model


HOUSE = {"story_heights_m": [4.5, 3.5], "column_lines_x_m": [0.0, 6.0, 12.0], "column_lines_y_m": [0.0, 8.0], "column_width_x_m": 0.6,
         "column_depth_y_m": 0.5, "beam_width_m": 0.4, "beam_depth_m": 0.7, "story_mass_kg": [100000.0, 100000.0], "modes": 6}
LAYERS = {"slab_mm": 200.0, "finishes_kn_m2": 1.2, "roof_finishes_kn_m2": 2.0, "partitions_kn_m2": 1.0, "facade_kn_m2": 1.5}
FORM = {"stories": "2", "story_height": "3.5", "first_story_height": "4.5", "bays_x": "2", "bay_x": "6", "bays_y": "1", "bay_y": "8",
        "column_width": "0.6", "column_depth": "0.5", "beam_width": "0.4", "beam_depth": "0.7", "slab_mm": "200", "finishes_kn_m2": "1.2",
        "roof_finishes_kn_m2": "2", "partitions_kn_m2": "1", "facade_kn_m2": "1.5", "damping": "5", "gravity": "include", "gravity_factor": "1"}


class TakeOffTests(unittest.TestCase):
    def test_every_part_of_a_floor_by_hand(self):
        floor, roof = floor_weight.breakdown(json.loads(model(**HOUSE)), LAYERS)
        covered, around = 12.6 * 8.5, 2 * (12.6 + 8.5)
        beams = 24 * 0.4 * 0.5 * (2 * (2 * 5.4) + 3 * 7.5)
        for name, value in {"slab_kn": 24 * 0.2 * covered, "beams_kn": beams, "columns_kn": 24 * 6 * 0.3 * (4.3 + 3.3) / 2,
                            "finishes_kn": 1.2 * covered, "partitions_kn": covered, "facade_kn": 1.5 * around * 4.0}.items():
            self.assertAlmostEqual(floor[name], value, msg=name)
        for name, value in {"slab_kn": 24 * 0.2 * covered, "beams_kn": beams, "columns_kn": 24 * 6 * 0.3 * 3.3 / 2, "finishes_kn": 2.0 * covered,
                            "partitions_kn": 0.0, "facade_kn": 1.5 * around * 1.75}.items():
            self.assertAlmostEqual(roof[name], value, msg=name)
        masses = floor_weight.masses_kg(json.loads(model(**HOUSE)), LAYERS)
        self.assertAlmostEqual(masses[0], 1000 * sum(floor.values()) / 9.80665)
        steel = floor_weight.breakdown(json.loads(model(**HOUSE)), {**LAYERS, "frame": "steel"})[0]
        self.assertAlmostEqual(steel["beams_kn"] / beams, 77 / 24)
        self.assertAlmostEqual(steel["slab_kn"], floor["slab_kn"])

    def test_the_concrete_of_the_frame_is_the_volume_of_its_drawing(self):
        rows = floor_weight.breakdown(json.loads(model(**HOUSE)), {**LAYERS, "finishes_kn_m2": 0.0, "roof_finishes_kn_m2": 0.0, "partitions_kn_m2": 0.0,
                                                                  "facade_kn_m2": 0.0})
        volume = sum(sum(row.values()) for row in rows) / 24
        posts, slabs = 6 * 0.6 * 0.5 * 8.0, 2 * 12.6 * 8.5 * 0.2
        shared, ribs = 2 * 6 * 0.6 * 0.5 * 0.2, 2 * 0.4 * 0.5 * (4 * 5.4 + 3 * 7.5)
        base = 6 * 0.3 * 4.3 / 2
        self.assertAlmostEqual(volume, posts + slabs - shared + ribs - base)

    def test_wrong_layers_are_refused(self):
        for change, message in (({"slab_mm": 2000.0}, "millimetres"), ({"finishes_kn_m2": 150.0}, "enter it in kN/m²"), ({"partitions_kn_m2": 0.3}, "at least 0.5"),
                                ({"facade_kn_m2": -1.0}, "zero or more"), ({"slab_mm": float("nan")}, "finite"), ({"slab_mm": True}, "finite"),
                                ({"frame": "timber"}, "concrete or of steel"), ({"extra": 1.0}, "needs the slab thickness")):
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                floor_weight.read_build_up({**LAYERS, **change})
        with self.assertRaisesRegex(ValueError, "at least 0.5"):
            read_building(model(**HOUSE, floor_build_up={**LAYERS, "partitions_kn_m2": 0.2}))


class FormTests(unittest.TestCase):
    def built(self, **changes):
        return json.loads(workspace_time_history.model_bytes({**FORM, **changes}, {"x": 1.0}))

    def test_empty_masses_are_worked_out_and_typed_ones_win(self):
        found = self.built()
        expected = floor_weight.masses_kg(json.loads(model(**HOUSE)), LAYERS)
        self.assertEqual(found["floor_build_up"], {"frame": "concrete", **LAYERS})
        for mass, value in zip(found["story_mass_kg"], expected, strict=True):
            self.assertAlmostEqual(mass, value, places=6)
        self.assertEqual(self.built(roof_mass="90")["story_mass_kg"], [found["story_mass_kg"][0], 90000.0])
        typed = self.built(floor_mass="120")
        self.assertEqual((typed["story_mass_kg"], "floor_build_up" in typed), ([120000.0, 120000.0], False))
        self.assertEqual(self.built(design_system="steel_special_moment_frame")["floor_build_up"]["frame"], "steel")
        with self.assertRaisesRegex(ValueError, "Partition walls count with at least"):
            self.built(partitions_kn_m2="0.2")
        with self.assertRaisesRegex(ValueError, "Did you enter millimetres"):
            self.built(column_width="600")

    def test_stiffness_follows_the_material(self):
        self.assertEqual(self.built()["youngs_modulus_pa"], 30e9)
        self.assertEqual(self.built(concrete_strength="27")["youngs_modulus_pa"], round(8500 * 31 ** (1 / 3)) * 1e6)
        self.assertEqual(self.built(concrete_strength="27", design_system="steel_special_moment_frame")["youngs_modulus_pa"], 205e9)
        self.assertEqual(self.built(concrete_strength="27", youngs_modulus="25")["youngs_modulus_pa"], 25e9)

    def test_the_form_shows_the_weight_while_it_is_filled_in(self):
        entries = {key: FORM[key] for key in workspace_time_history.FLOOR_WEIGHT_FIELDS if key in FORM}
        found = workspace_time_history.floor_weight_answer(entries)
        masses = floor_weight.masses_kg(json.loads(model(**HOUSE)), LAYERS)
        self.assertAlmostEqual(found["floor"]["mass_t"], masses[0] / 1000)
        self.assertAlmostEqual(found["floor"]["load_kn_m2"], masses[0] * 9.80665 / 1000 / 96)
        self.assertEqual((found["typed"], found["roof_mass_t"]), (False, found["roof"]["mass_t"]))
        typed = workspace_time_history.floor_weight_answer({**entries, "floor_mass": "150"})
        self.assertEqual((typed["typed"], typed["floor_mass_t"], typed["roof_mass_t"]), (True, 150.0, 150.0))

    def test_the_result_page_lists_the_parts(self):
        building = json.loads(model(**HOUSE, floor_build_up=LAYERS))
        building["story_mass_kg"] = floor_weight.masses_kg(building, LAYERS)
        report = {"model": building, "levels": [{"id": "L01"}, {"id": "L02"}]}
        section = " ".join(workspace_floor_weight.section(report).split())
        self.assertIn("a slab of 200 mm, finishes of 1.2 kN/m² (2 kN/m² on the roof)", section)
        self.assertIn(f"<td>{building['story_mass_kg'][0] / 1000:,.0f}</td></tr>", section)
        building["story_mass_kg"][1] = 90000.0
        section = " ".join(workspace_floor_weight.section(report).split())
        self.assertIn('<th scope="row">L02</th>' + "<td>–</td>" * 6 + "<td>9.19</td><td>90</td>", section)
        self.assertEqual(workspace_floor_weight.section({"model": json.loads(model(**HOUSE)), "levels": []}), "")


class CommandTests(unittest.TestCase):
    def test_command_prints_a_model_that_can_be_analysed(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "building.json"
            path.write_bytes(model(**HOUSE))
            output, messages = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(messages):
                code = main(["floor-weight", "--model", str(path), "--slab-mm", "200", "--finishes", "1.2", "--roof-finishes", "2", "--partitions", "1",
                             "--facade", "1.5"])
                wrong = main(["floor-weight", "--model", str(path), "--slab-mm", "2000", "--finishes", "1.2"])
        self.assertEqual((code, wrong), (0, 1))
        found = read_building(output.getvalue().encode())
        self.assertEqual(found["story_mass_kg"], floor_weight.masses_kg(json.loads(model(**HOUSE)), LAYERS))
        self.assertIn("enter it in millimetres", messages.getvalue())


if __name__ == "__main__":
    unittest.main()
