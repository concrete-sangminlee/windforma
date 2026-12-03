from hashlib import sha256
from math import cos, fsum, pi
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.wind_record import analyze_wind_record, wind_record


class WindRecordTests(unittest.TestCase):
    def test_uniform_record_agrees_with_direct_autocorrelation_and_moving_mean(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "wind.csv"
            speeds = [11 + 2 * cos(2 * pi * i / 11) for i in range(132)]
            path.write_text("time_s,along_wind_m_s\n" + "".join(f"{i/4},{v}\n" for i, v in enumerate(speeds)))
            r = wind_record(path, "periodic fixture", "synthetic", 20, 1)
            self.assertEqual(r["source_sha256"], sha256(path.read_bytes()).hexdigest())
            self.assertAlmostEqual(r["turbulence_intensity"], 2**0.5 / 11)
            self.assertAlmostEqual(r["maximum_window_mean"]["speed_m_s"],
                                   max(fsum(speeds[i:i+4]) / 4 for i in range(len(speeds)-3)))
            x = [value - 11 for value in speeds]
            energy = fsum(v*v for v in x)
            acf = [fsum(a*b for a, b in zip(x, x[i:])) / energy for i in range(5)]
            self.assertLess(acf[3], 0)
            fraction = acf[2] / (acf[2] - acf[3])
            integral = ((acf[0] + 2*acf[1] + acf[2]) + acf[2]*fraction) / 8
            self.assertAlmostEqual(r["first_zero_lag_s"], (2 + fraction) / 4)
            self.assertAlmostEqual(r["longitudinal_length_m"], integral * 11)

    def test_plot_preserves_isolated_extrema_without_downsampling_the_analysis(self):
        speeds = [10] * 4000
        speeds[211] = 125
        speeds[212] = -25
        data = ("time_s,along_wind_m_s\n" + "".join(f"{t},{u}\n" for t, u in enumerate(speeds))).encode()
        report = analyze_wind_record(data, "probe", "synthetic", 12, 1, preview=True)
        self.assertIn((211, 125), report["preview"])
        self.assertIn((212, -25), report["preview"])
        self.assertLessEqual(len(report["preview"]), 258)
        self.assertEqual(report["maximum_window_mean"]["first_sample_time_s"], 211)
        self.assertEqual(report["sample_count"], 4000)

    def test_constant_unresolved_gapped_and_fractional_window(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.csv"
            def write(values):
                path.write_text("time_s,along_wind_m_s\n" + "".join(f"{i},{v}\n" for i, v in enumerate(values)))
            write([10]*32)
            self.assertEqual(wind_record(path, "anemometer", "field", 10, None)["integral_scale_status"], "constant_record")
            write([10 + i/32 for i in range(64)])
            self.assertIsNone(wind_record(path, "series", "synthetic", 10, None)["longitudinal_length_m"])
            with self.assertRaisesRegex(ValueError, "whole number"):
                wind_record(path, "series", "synthetic", 10, 1.5)
            path.write_text(path.read_text().replace("5,10.15625\n", ""))
            with self.assertRaisesRegex(ValueError, "uniformly"):
                wind_record(path, "series", "synthetic", 10, 2)
