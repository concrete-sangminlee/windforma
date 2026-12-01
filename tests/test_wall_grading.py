import unittest

from windforma.mesh import grading_for_first_cell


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
