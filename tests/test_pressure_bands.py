import unittest

from windforma.pressure_bands import clip_face
from windforma.results import PressureFace, pressure_resultant


class PressureBandTest(unittest.TestCase):
    def test_clipping_preserves_force_and_base_moment(self):
        face = PressureFace("west", 0, -3, 2, 2.5, 10, 100, 0.8)
        first = clip_face(face, (0, 5), 0, 2)
        second = clip_face(face, (0, 5), 2, 10)
        self.assertEqual(first.area_m2, 4)
        self.assertEqual(first.z_m, 1)
        self.assertIsNone(clip_face(face, (0, 5), 5, 10))
        self.assertEqual(pressure_resultant([first, second]), pressure_resultant([face]))
