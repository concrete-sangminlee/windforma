from math import cos, pi
import unittest

from windforma.wind_coherence import analyze_coherence
from windforma.wind_record import read_velocity_samples


def record(velocity, start=0):
    return ("time_s,along_wind_m_s\n" + "".join(f"{i/4},{u}\n" for i, u in enumerate(velocity, start))).encode()


class WindCoherenceTests(unittest.TestCase):
    def setUp(self):
        self.a = record([11 + cos(i*pi/4) for i in range(128)])
        self.b = record([8 + 2*cos((i-2)*pi/4) for i in range(128)])

    def analyze(self, a, b, segment=32):
        return analyze_coherence(a, b, "harmonic probe pair", "synthetic", 10, "lateral", segment)

    def test_identical_scaled_delayed_and_swapped_probes(self):
        cases = [(self.a, self.a, 1, 0), (self.a, self.b, 0, -1), (self.b, self.a, 0, 1)]
        for a, b, co, quad in cases:
            report = self.analyze(a, b)
            row = report["bins"][report["strongest_joint_power_bin"]]
            self.assertAlmostEqual(row["frequency_hz"], 0.5)
            self.assertAlmostEqual(row["co_coherence"], co)
            self.assertAlmostEqual(row["quadrature_coherence"], quad)
            self.assertAlmostEqual(row["magnitude_squared_coherence"], 1)
            self.assertAlmostEqual(row["phase_deg"], quad * 90)
            self.assertEqual(report["segment_count"], 7)
            self.assertEqual(report["overlap_samples"], 16)
            self.assertEqual(report["bins"][-1]["frequency_hz"], 2)

    def test_silent_bins_tail_and_automatic_segment_size(self):
        a = record([3]*131)
        report = self.analyze(a, a, None)
        self.assertIsNone(report["strongest_joint_power_bin"])
        self.assertEqual(report["segment_samples"], 64)
        self.assertEqual(report["unused_tail_samples"], 3)
        self.assertTrue(all(row["phase_deg"] is None and row["co_coherence"] is None for row in report["bins"]))
        self.assertIsNone(self.analyze(self.a, self.b)["bins"][-1]["magnitude_squared_coherence"])

    def test_time_alignment_invalid_rows_and_insufficient_averages(self):
        _, u, _ = read_velocity_samples(self.b)
        for other in (record(u, 1), record(u[:-1])):
            with self.assertRaisesRegex(ValueError, "timestamps must match"):
                self.analyze(self.a, other)
        for segment in (7, 12, 128, 8192):
            with self.assertRaises(ValueError):
                self.analyze(self.a, self.b, segment)
        with self.assertRaisesRegex(ValueError, "Invalid velocity"):
            self.analyze(self.a, self.b.replace(b"8.0", b"nan", 1))
        with self.assertRaisesRegex(ValueError, "positive probe separation"):
            analyze_coherence(self.a, self.b, "test", "synthetic", 0, "vertical")
