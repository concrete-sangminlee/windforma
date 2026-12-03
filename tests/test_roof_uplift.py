import csv
from copy import deepcopy
from io import StringIO
from math import sqrt
import tomllib
import unittest

from windforma.wind_design import ASCE, KDS, calculate_wind_design, wind_design_csv
from windforma.workspace_cladding import example_setup, setup_worksheet, worksheet_fields
from windforma.workspace_design import calculate_worksheet, design_template


class RoofUpliftTests(unittest.TestCase):
    def setUp(self):
        self.text = design_template(KDS, roof=True)
        self.data = tomllib.loads(self.text)

    def test_reference_panels_match_hand_calculations_and_guided_csv(self):
        roof = calculate_worksheet(self.text)["roof_uplift"]
        self.assertAlmostEqual(roof["roof_velocity_pressure_pa"], 980)
        self.assertEqual(roof["edge_width_m"], 2)
        for row, (zone, coefficient, first, second) in zip(roof["panels"], (
            (1, -2.1, -2450, -1470), (2, -3.9, -4214, -3234), (3, -6.0, -6272, -5292),
        ), strict=True):
            self.assertEqual((row["zone"], row["external_negative"]), (zone, coefficient))
            self.assertAlmostEqual(row["positive_internal_net_pa"], first)
            self.assertAlmostEqual(row["negative_internal_net_pa"], second)
            self.assertAlmostEqual(row["signed_force_n"], first)
        values = example_setup(KDS, roof=True)
        with self.assertRaisesRegex(ValueError, "Confirm"):
            setup_worksheet(KDS, values, roof=True)
        values["scope_confirmed"] = "yes"
        text = setup_worksheet(KDS, values, roof=True)
        self.assertEqual(tomllib.loads(text), self.data)
        self.assertEqual(setup_worksheet(KDS, worksheet_fields(text, roof=True), roof=True), text)
        self.assertEqual(wind_design_csv(calculate_worksheet(text), roof_loads=True),
                         wind_design_csv(calculate_worksheet(self.text), roof_loads=True))

    def test_corners_extents_transitions_and_coefficient_limits(self):
        panel = self.data["roof_panels"][2]
        self.data["roof_panels"] = [panel]
        for x, y, zone in ((0, 0, 3), (29, 0, 3), (0, 19, 3), (29, 19, 3), (2, 2, 1),
                           (27, 17, 1), (28, 8, 2), (4, 18, 2), (1, 4, 2)):
            panel.update(x_min_m=x, x_max_m=x+1, y_min_m=y, y_max_m=y+1)
            self.assertEqual(calculate_wind_design(self.data)["roof_uplift"]["panels"][0]["zone"], zone)
        for area, coefficient in ((0.5, -3.9), (sqrt(10), -3.075), (10, -2.25), (50, -2.25)):
            panel["effective_area_m2"] = area
            row = calculate_wind_design(self.data)["roof_uplift"]["panels"][0]
            self.assertAlmostEqual(row["external_negative"], coefficient)
            self.assertAlmostEqual(row["signed_force_n"], area * row["design_uplift_pa"])
        panel.update(x_min_m=1.99, x_max_m=2.01)
        with self.assertRaisesRegex(ValueError, "crosses"):
            calculate_wind_design(self.data)
        panel.update(x_min_m=-0.01, x_max_m=0.99)
        with self.assertRaisesRegex(ValueError, "inside the roof"):
            calculate_wind_design(self.data)

    def test_field_trace_terrain_minimum_and_incompatible_inputs(self):
        panel = self.data["roof_panels"][0]
        self.data["roof_panels"] = [panel]
        panel["effective_area_m2"] = 20
        self.assertEqual(calculate_wind_design(self.data)["roof_uplift"]["panels"][0]["external_negative"], -1.8)
        panel["effective_area_m2"] = 2
        with self.assertRaisesRegex(ValueError, "reviewed field coefficient"):
            calculate_wind_design(self.data)
        panel.update(external_negative=-2.0, external_coefficient_source="Checked at 2 m², field zone", id="=panel")
        self.data["factors"].update(terrain="B", directionality_speed_factor=0.85)
        self.data["basic_speed_m_s"] = 5
        report = calculate_wind_design(self.data)
        roof = report["roof_uplift"]
        self.assertEqual((roof["factors"]["terrain"], roof["factors"]["directionality_speed_factor"]), ("C", 1))
        row = next(csv.DictReader(StringIO(wind_design_csv(report, roof_loads=True).decode())))
        self.assertEqual((row["id"], row["governing"]), ("'=panel", "minimum_pressure"))
        self.assertEqual(float(row["signed_force_n"]), -1350)
        self.data["factors"]["terrain"] = "D"
        self.assertEqual(calculate_wind_design(self.data)["roof_uplift"]["factors"]["terrain"], "D")
        for key, value in (("roof_type","gable"), ("scope_confirmed",False), ("enclosure","open")):
            invalid = deepcopy(self.data)
            invalid["roof_case"][key] = value
            with self.assertRaisesRegex(ValueError, "regular enclosed KDS flat roof"):
                calculate_wind_design(invalid)
        self.data["mean_roof_height_m"] = self.data["levels"][0]["height_m"] = 20
        with self.assertRaisesRegex(ValueError, "below 20"):
            calculate_wind_design(self.data)

    def test_unverified_areas_shapes_and_mixed_worksheets(self):
        panel = self.data["roof_panels"][2]
        self.data["roof_panels"] = [panel]
        panel["effective_area_m2"] = sqrt(10)
        row = calculate_wind_design(self.data)["roof_uplift"]["panels"][0]
        self.assertAlmostEqual(row["external_negative"], -4.125)
        for area in (0.49, 50.01):
            panel["effective_area_m2"] = area
            with self.assertRaisesRegex(ValueError, "0.5 to 50"):
                calculate_wind_design(self.data)
        panel["effective_area_m2"] = 1
        panel.update(external_negative=-0.1, external_coefficient_source="Unrelated project")
        with self.assertRaisesRegex(ValueError, "table lookup"):
            calculate_wind_design(self.data)
        foreign = tomllib.loads(design_template(ASCE))
        foreign["roof_case"] = self.data["roof_case"]
        foreign["roof_panels"] = [panel]
        with self.assertRaisesRegex(ValueError, "KDS flat roof"):
            calculate_wind_design(foreign)
        wall = design_template(KDS, cladding=True)
        mixed = self.text + "\n" + wall[wall.index("[cladding_case]"):]
        for roof in (True, False):
            with self.assertRaisesRegex(ValueError, "TOML editor"):
                worksheet_fields(mixed, roof=roof)
