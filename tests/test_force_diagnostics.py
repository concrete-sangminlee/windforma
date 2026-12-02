from math import pi, sin
import unittest

from windforma.force_diagnostics import duration_extrema, force_spectrum


class ForceDiagnosticsTests(unittest.TestCase):
    def test_one_sided_spectrum_recovers_frequency_and_power(self):
        reference = [sin(2 * pi * 8 * index / 64) for index in range(256)]
        model = [3 + 2 * value for value in reference]
        spectrum = force_spectrum(model, reference, 1 / 64, 64, (0, 6, 10, 32))
        self.assertEqual(spectrum["segment_count"], 7)
        self.assertEqual(spectrum["summary"]["model"]["peak_bin_hz"], 8)
        self.assertAlmostEqual(spectrum["summary"]["model"]["total_band_power_coefficient_squared"], 2)
        self.assertAlmostEqual(spectrum["summary"]["reference"]["total_band_power_coefficient_squared"], 0.5)
        self.assertAlmostEqual(spectrum["bands"][1]["model_to_reference"], 4)
        self.assertEqual(sum(band["bin_count"] for band in spectrum["bands"]), 33)

    def test_zero_padding_reports_bin_spacing_and_physical_resolution_separately(self):
        constant = [2.0] * 25
        zero = force_spectrum(constant, constant, 0.1, 9, (0, 5))
        self.assertEqual(zero["fft_samples"], 16)
        self.assertEqual(zero["overlap_samples"], 4)
        self.assertEqual(zero["unused_tail_samples"], 1)
        self.assertAlmostEqual(zero["nominal_resolution_hz"], 1 / 0.9)
        self.assertAlmostEqual(zero["bin_spacing_hz"], 1 / 1.6)
        self.assertIsNone(zero["summary"]["reference"]["peak_bin_hz"])
        self.assertIsNone(zero["bands"][0]["model_to_reference"])
        with self.assertRaisesRegex(ValueError, "Nyquist frequency"):
            force_spectrum(constant, constant, 0.1, 9, (0, 6))

    def test_duration_sweep_keeps_signed_extrema_and_counts_unused_samples(self):
        model = [-4, 1, 2, 6, 99]
        reference = [-8, -1, 0, 10, 99]
        short, long = duration_extrema(model, reference, 0.1, [4, 2])
        self.assertEqual(short["block_count"], 2)
        self.assertEqual(short["unused_tail_samples"], 1)
        self.assertEqual(short["model"]["maximum_range"], (1, 6))
        self.assertEqual(short["reference"]["median_minimum"], -4)
        self.assertEqual(long["model_minus_reference"], {"median_minimum": 4, "median_maximum": -4})
        with self.assertRaisesRegex(ValueError, "distinct peak durations"):
            duration_extrema(model, reference, 0.1, [2, 2])
