from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.abl_observations import fit_inlet_roughness
from windforma.abl_profile import inlet_sample
from windforma.config import Wind


class InletFitTests(unittest.TestCase):
    def test_recovers_known_roughness_and_reports_points_outside_the_fit(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "profile.csv"
            prior = Wind(270, 4, 10, .1)
            source = replace(prior, roughness_length_m=.2)
            heights = [1, 4, 8, 10, 16]
            rows = [f"{height},{inlet_sample(source, height)['mean_speed_m_s']:.17g}" for height in heights]
            path.write_text("height_m,mean_speed_m_s\n" + "\n".join(rows) + "\n", encoding="utf-8")
            result = fit_inlet_roughness(prior, path, (.01, 1.), (1, 10))
            self.assertAlmostEqual(result["fitted_roughness_length_m"], .2, places=7)
            self.assertEqual(result["outside_fit_window"]["sample_count"], 1)
            self.assertLess(result["outside_fit_window"]["after_rmse_m_s"], 1e-7)
            self.assertFalse(result["solution_on_search_boundary"])
            capped = fit_inlet_roughness(prior, path, (.01, .05), None)
            self.assertEqual(capped["fitted_roughness_length_m"], .05)
            self.assertTrue(capped["solution_on_search_boundary"])
