import unittest

from windforma.grid_study import estimate_grid_uncertainty


class GridStudyTest(unittest.TestCase):
    def test_recovers_second_order_on_unequal_ratios(self):
        sizes = (1.0, 1.5, 3.0)
        result = estimate_grid_uncertainty(sizes, [10 + 2 * size**2 for size in sizes])
        self.assertEqual(result["status"], "estimated")
        self.assertAlmostEqual(result["observed_order"], 2)
        self.assertAlmostEqual(result["richardson_extrapolated"], 10)
        self.assertAlmostEqual(result["fine_grid_gci_percent"], 125 / 6)

    def test_declines_unresolved_orders(self):
        sizes = (1.0, 2.0, 4.0)
        for values, status in (
            ((10, 10, 11), "changes_too_small_to_fit_order"),
            ((10, 11, 10), "non_monotonic"),
            ((10, 14, 15), "no_positive_order_fit"),
        ):
            with self.subTest(values=values):
                self.assertEqual(estimate_grid_uncertainty(sizes, values)["status"], status)
