import unittest

from windforma.stl_yplus import yplus_coverage


class STLYPlusTest(unittest.TestCase):
    def test_weights_wall_faces_by_area(self):
        result = yplus_coverage([5, 10, 20, 100], [1, 2, 3, 4], 10, 20)
        self.assertEqual(result["wall_area_m2"], 10)
        self.assertAlmostEqual(result["area_weighted_y_plus"], 48.5)
        self.assertEqual(result["wall_area_percent"], {"below": 10, "within": 50, "above": 40})
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            yplus_coverage([-1], [1], 0, 20)
