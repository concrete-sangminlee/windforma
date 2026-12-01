from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.grid_study import analyze_grid_study, estimate_grid_uncertainty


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

    def test_rejects_different_wall_spacing_in_grid_study(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        inputs = asdict(Job.read(example))
        with tempfile.TemporaryDirectory() as tmp:
            cases = [Path(tmp) / name for name in ("fine", "mid", "coarse")]
            for case, spacing in zip(cases, (None, None, 0.1), strict=True):
                case.mkdir()
                inputs["solver"]["facade_first_cell_m"] = spacing
                (case / "inputs.json").write_text(json.dumps(inputs))
            with self.assertRaisesRegex(ValueError, "identical wall spacing"):
                analyze_grid_study(cases)
