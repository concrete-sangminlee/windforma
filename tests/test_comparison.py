from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from windforma.comparison import compare_cases
from windforma.config import Job
from windforma.mesh import FACADES


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/box.toml"


class ComparisonTest(unittest.TestCase):
    def test_compares_loads_and_rejects_different_wind_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "baseline"
            candidate = Path(tmp) / "candidate"
            inputs = asdict(Job.read(EXAMPLE))
            for directory, cells, force in ((baseline, 100, 200), (candidate, 800, 210)):
                directory.mkdir()
                (directory / "inputs.json").write_text(json.dumps(inputs))
                (directory / "summary.json").write_text(json.dumps({
                    "schema_version": 1,
                    "analysis": "steady_incompressible_rans_k_epsilon",
                    "mesh_cells": cells,
                    "force_n": {"along_wind": force},
                    "base_moment_nm": {"overturning_resultant": 0},
                    "quality": {"status": "screening_checks_passed"},
                    "facade_pressure": {name: {"cp_area_weighted": 0.2} for name in FACADES},
                }))
            result = compare_cases(baseline, candidate)
            self.assertEqual(result["quantities"]["along_wind_force_n"]["percent_change"], 5)
            self.assertIsNone(result["quantities"]["overturning_moment_nm"]["percent_change"])
            self.assertEqual(result["mesh_cells"]["difference"], 700)
            self.assertEqual(len(result["area_weighted_cp"]), 5)

            inputs["wind"]["reference_speed_m_s"] += 1
            (candidate / "inputs.json").write_text(json.dumps(inputs))
            with self.assertRaisesRegex(ValueError, "identical building and wind"):
                compare_cases(baseline, candidate)
