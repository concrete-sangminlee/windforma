import unittest

from windforma.stl_taps import WallPolygon


class STLTapGeometryTest(unittest.TestCase):
    def test_projects_inside_a_wall_and_respects_a_concave_edge(self):
        face = WallPolygon.from_vertices([(0, 0, 0), (2, 0, 0), (2, 1, 0),
                                         (1, 1, 0), (1, 2, 0), (0, 2, 0)])
        self.assertEqual(face.nearest((0.5, 1.5, 0.2)), (0.5, 1.5, 0.0))
        self.assertEqual(face.nearest((1.7, 1.3, 0.2)), (1.7, 1.0, 0.0))
