from math import fsum
import unittest

from windforma.stl_bands import band_contributions
from windforma.stl_pressure import cross, polygon_area_center


class ImportedBandsTest(unittest.TestCase):
    def test_bands_preserve_sloped_resultants(self):
        points = [(0, 0, 0), (2, 0, 1), (2, 3, 4), (0, 3, 3)]
        pressure = 11
        loads = band_contributions(points, pressure, [0, 0.7, 2, 3.4, 4])
        normal, center = polygon_area_center(points)
        force = tuple(pressure * n for n in normal)
        expected = (*force, *cross(center, force))
        total = list(map(fsum, zip(*(row for band in loads for row in band))))
        for a, b in zip(total, expected, strict=True):
            self.assertAlmostEqual(a, b)

    def test_horizontal_face_belongs_to_one_band(self):
        points = [(0, 0, 2), (1, 0, 2), (0, 1, 2)]
        lower, upper = band_contributions(points, 10, [0, 2, 4])
        self.assertFalse(lower)
        self.assertAlmostEqual(fsum(row[2] for row in upper), 5)
