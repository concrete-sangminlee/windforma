from dataclasses import asdict
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.config import Job
from windforma.facade_benchmark import benchmark_facades, read_observed_means


class FacadeBenchmarkTest(unittest.TestCase):
    def test_reports_equal_facade_errors_and_rejects_different_inputs(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp)
            data = json.dumps(asdict(Job.read(Path("examples/box.toml")))).encode()
            (case / "inputs.json").write_bytes(data)
            observations = case / "observations.csv"
            observations.write_text("facade,observed_area_mean_cp\nwest,0.3\neast,-0.3\n")
            summary = {
                "analysis": "steady_incompressible_rans_k_epsilon",
                "quality": {"status": "review_required"},
                "provenance": {"case_file_sha256_at_report_time": {"inputs.json": sha256(data).hexdigest()}},
                "facade_pressure": {"west": {"cp_area_weighted": 0.6, "area_m2": 2},
                                    "east": {"cp_area_weighted": -0.2, "area_m2": 100}},
            }
            (case / "summary.json").write_text(json.dumps(summary))
            report = benchmark_facades(case, observations, "Synthetic demonstration", "synthetic")
            self.assertEqual(report["screening_status"], "review_required")
            self.assertAlmostEqual(report["metrics_equal_facade_weight"]["bias_cp"], 0.2)
            self.assertAlmostEqual(report["metrics_equal_facade_weight"]["rmse_cp"], sqrt(0.05))
            self.assertEqual(report["facades"][1]["surface_area_m2"], 100)
            self.assertEqual(report["observations_sha256"], sha256(observations.read_bytes()).hexdigest())
            (case / "inputs.json").write_bytes(data + b"\n")
            with self.assertRaisesRegex(ValueError, "differ from the recorded facade result"):
                benchmark_facades(case, observations, "Synthetic demonstration", "synthetic")

    def test_repeated_or_unknown_facades_and_nonfinite_values_fail(self):
        for rows in ("west,1\nwest,2", "wall,1", "roof,nan"):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "unknown, repeated or invalid"):
                read_observed_means(f"facade,observed_area_mean_cp\n{rows}\n".encode())
