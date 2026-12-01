import unittest

from windforma.stl_pressure import polygon_area_center


class ImportedPressureTest(unittest.TestCase):
    def test_integrates_concave_polygon_with_oriented_area(self):
        points = [(0, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0)]
        normal, center = polygon_area_center(points)
        self.assertEqual(normal, (0, 0, 3))
        self.assertAlmostEqual(center[0], 5 / 6)
        self.assertAlmostEqual(center[1], 5 / 6)
        reversed_normal, reversed_center = polygon_area_center(points[::-1])
        self.assertEqual(reversed_normal, (0, 0, -3))
        self.assertEqual(center, reversed_center)
