import unittest

from windforma.abl_profile import inlet_profile
from windforma.config import Wind


class InletProfileTest(unittest.TestCase):
    def test_matches_reference_speed_and_neutral_k_epsilon_scaling(self):
        wind = Wind(270, 20, 40, 0.1)
        ground, low, reference = inlet_profile(wind, [0, 10, 40])["samples"]
        self.assertEqual(ground["mean_speed_m_s"], 0)
        self.assertAlmostEqual(reference["velocity_xyz_m_s"][0], 20)
        self.assertEqual(reference["velocity_xyz_m_s"][1], 0)
        self.assertLess(low["mean_speed_m_s"], reference["mean_speed_m_s"])
        self.assertEqual(low["k_m2_s2"], reference["k_m2_s2"])
        self.assertAlmostEqual(low["epsilon_m2_s3"] / reference["epsilon_m2_s3"], 40.1 / 10.1)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            inlet_profile(wind, [-1])
