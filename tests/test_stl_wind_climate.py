import unittest

from windforma.stl_wind_climate import direction_brackets


class WindClimateDirectionTest(unittest.TestCase):
    def test_interpolates_across_north_with_an_explicit_gap_limit(self):
        angles = [10, 350, 180]
        brackets = direction_brackets(angles, {0, 10}, 20)
        self.assertEqual(brackets[0], (350, 10, 0.5))
        self.assertAlmostEqual(brackets[0].blend({350: 0.6, 10: 1.2}), 0.9)
        self.assertEqual(brackets[10].blend({10: 1.2}), 1.2)
        with self.assertRaisesRegex(ValueError, "exceeding the interpolation limit"):
            direction_brackets(angles, {0}, 19)
