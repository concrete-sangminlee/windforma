from math import fsum
import unittest

from windforma.abl_flux import mean_profile_speed
from windforma.abl_profile import inlet_sample
from windforma.config import Wind


class InletFluxTest(unittest.TestCase):
    def test_tabulated_speed_integrates_across_knots_and_clamped_end(self):
        wind = Wind(270, 2, 1, 0.1, inlet_velocity_profile=((0, 0), (1, 2), (2, 1)))
        self.assertAlmostEqual(mean_profile_speed(wind, 0, 3, 1, 1), 7 / 6)
        self.assertAlmostEqual(mean_profile_speed(wind, 0, 3, 1, 4), 53 / 45)

    def test_weighted_height_integration_matches_independent_quadrature(self):
        wind = Wind(270, 20, 40, 0.1)
        for bottom, top in ((0, 25), (20, 20.000001)):
            samples = [(index + 0.5) / 20000 for index in range(20000)]
            weights = [3 + 2 * point for point in samples]
            expected = fsum(
                weight * inlet_sample(wind, bottom + (top - bottom) * point)["mean_speed_m_s"]
                for weight, point in zip(weights, samples, strict=True)
            ) / fsum(weights)
            self.assertAlmostEqual(mean_profile_speed(wind, bottom, top, 3, 5), expected, places=6)
