from copy import deepcopy
from hashlib import sha256
import tomllib
import unittest

from windforma.wind_design import ASCE, KDS, calculate_wind_design, wind_design_csv
from windforma.workspace_design import calculate_worksheet, design_template, render_design


class WindDesignTests(unittest.TestCase):
    def test_kds_uses_speed_factors_before_squaring_and_roof_q_for_walls(self):
        config = tomllib.loads(design_template(KDS))
        config["factors"].update(directionality_speed_factor=0.85, topographic_speed_factor=1.1,
                                 importance_class="2")
        report = calculate_wind_design(config)
        self.assertEqual([row["kzr"] for row in report["levels"][:2]], [1.0, 1.0])
        self.assertAlmostEqual(report["levels"][1]["velocity_pressure_pa"], 773.2083012500001)
        self.assertAlmostEqual(report["roof_velocity_pressure_pa"], 1081.3084127156462)
        row = report["wall_strip_loads"][1]
        self.assertEqual(row["external_pressure_reference_height_m"], 30)
        self.assertAlmostEqual(row["net_pressure_pa"], 1.8 * 1081.3084127156462 * 0.9)
        self.assertAlmostEqual(row["signed_strip_load_n"], row["net_pressure_pa"] * 12)

    def test_asce_excludes_directionality_from_q_and_keeps_internal_cases_separate(self):
        raw = design_template(ASCE)
        report = calculate_worksheet(raw)
        self.assertEqual(report["inputs_sha256"], sha256(raw.encode()).hexdigest())
        self.assertAlmostEqual(report["roof_velocity_pressure_pa"], 1930.95)
        windward, suction, leeward, _ = report["wall_strip_loads"]
        self.assertEqual(windward["external_pressure_reference_height_m"], 10)
        self.assertEqual(leeward["external_pressure_reference_height_m"], 30)
        self.assertEqual(windward["load_case"], leeward["load_case"])
        self.assertAlmostEqual(windward["net_pressure_pa"], 590.34965)
        self.assertAlmostEqual(suction["net_pressure_pa"], 1181.22035)
        self.assertAlmostEqual(leeward["net_pressure_pa"], -992.9910375)
        self.assertIn(b"negative_internal,12", wind_design_csv(report, wall_loads=True))
        self.assertIn("3-second gust", render_design(ASCE, raw, "csrf", report))

    def test_basis_and_method_mismatches_fail(self):
        config = tomllib.loads(design_template(ASCE))
        wrong = deepcopy(config)
        wrong["wind_speed_basis"] = KDS
        with self.assertRaisesRegex(ValueError, "wind speed basis"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["levels"][1]["height_m"] = 11
        with self.assertRaisesRegex(ValueError, "velocity pressure level at 10"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["factors"]["importance_speed_factor"] = 1.1
        with self.assertRaisesRegex(ValueError, "unsupported factors"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["wall_case"]["enclosure"] = "partially_enclosed"
        with self.assertRaisesRegex(ValueError, "enclosed building"):
            calculate_wind_design(wrong)
