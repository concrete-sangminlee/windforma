from math import dist
from random import Random
import unittest

from windforma.stl_taps import WallPolygon, WallTree


class STLTapGeometryTest(unittest.TestCase):
    def test_projects_inside_a_wall_and_respects_a_concave_edge(self):
        face = WallPolygon.from_vertices([(0, 0, 0), (2, 0, 0), (2, 1, 0),
                                         (1, 1, 0), (1, 2, 0), (0, 2, 0)])
        self.assertEqual(face.nearest((0.5, 1.5, 0.2)), (0.5, 1.5, 0.0))
        self.assertEqual(face.nearest((1.7, 1.3, 0.2)), (1.7, 1.0, 0.0))

    def test_index_agrees_with_full_search_for_warped_faces_and_ties(self):
        polygons = [WallPolygon.from_vertices([(x, 0, 0), (x + 1, 0, 0),
                                               (x + 1, 1, 0.1), (x, 1, 0)]) for x in range(24)]
        polygons.append(polygons[0])
        tree = WallTree.build(polygons)
        random = Random(9271)
        points = [(0.5, 0.5, 0.1), (1.0, 0.0, 0.0)]
        points.extend((random.uniform(-1, 25), random.uniform(-1, 2), random.uniform(-0.1, 0.1))
                      for _ in range(60))
        for point in points:
            projections = [polygon.nearest(point) for polygon in polygons]
            expected = min((dist(point, hit), index, hit) for index, hit in enumerate(projections))
            self.assertEqual(tree.nearest(point, polygons), expected)
