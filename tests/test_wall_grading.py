import unittest

from windforma.mesh import grading_for_first_cell, horizontal_axis


class WallGradingTest(unittest.TestCase):
    def test_geometric_grading_hits_first_cell_target(self):
        length, cells = 40, 8
        for first in (0.4, 1, 5, 12):
            with self.subTest(first=first):
                expansion = grading_for_first_cell(length, cells, first, "first height")
                ratio = expansion ** (1 / (cells - 1))
                self.assertAlmostEqual(first * sum(ratio**i for i in range(cells)), length)
        self.assertEqual(grading_for_first_cell(length, cells, 5, "first height"), 1)
        with self.assertRaisesRegex(ValueError, "smaller than"):
            grading_for_first_cell(length, cells, length, "first height")

    def test_facade_grading_keeps_small_cells_at_both_building_faces(self):
        bounds, counts, grades = horizontal_axis(20, 40, 1, 8, first_wall_cell=1.5)
        self.assertLess(grades[0], 1.0)
        self.assertGreater(grades[2], 1.0)
        for count, expansion, length in (
            (counts[0], 1 / grades[0], bounds[1] - bounds[0]),
            (counts[2], grades[2], bounds[3] - bounds[2]),
        ):
            ratio = expansion ** (1 / (count - 1))
            self.assertAlmostEqual(1.5 * sum(ratio**i for i in range(count)), length)
