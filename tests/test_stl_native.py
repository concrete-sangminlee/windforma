import unittest

from windforma.stl_native import read_surface_check


OUTPUT = """Build  : _87ed40d2-20251219 OPENFOAM=2512 version=2512
Triangles    : 12 in 1 region(s)
Surface has no illegal triangles.
Surface is closed. All edges connected to two faces.
Checking self-intersection.
Surface is not self-intersecting
"""


class NativeSTLTest(unittest.TestCase):
    def test_requires_explicit_native_self_intersection_pass(self):
        self.assertTrue(read_surface_check(OUTPUT)["native_checks_passed"])
        intersections = OUTPUT.replace("Surface is not self-intersecting", "Found intersecting triangles")
        self.assertFalse(read_surface_check(intersections)["native_checks_passed"])
        with self.assertRaisesRegex(ValueError, "triangle and region counts"):
            read_surface_check("End")
