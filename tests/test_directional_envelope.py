import json
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.directional import prepare_directions
from windforma.directional_envelope import directional_envelope


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/box.toml"


class DirectionalEnvelopeTest(unittest.TestCase):
    def test_ranges_preserve_global_sign_and_governing_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "study"
            study = prepare_directions(Job.read(EXAMPLE), path, [270, 90])
            for entry, fx, status in zip(
                study["cases"], [120, -180], ["screening_checks_passed", "review_required"],
                strict=True,
            ):
                summary = {
                    "schema_version": 1,
                    "wind_from_deg": entry["wind_from_deg"],
                    "mesh_cells": entry["mesh_cells"],
                    "analysis": "steady_incompressible_rans_k_epsilon",
                    "quality": {"status": status},
                    "force_n": {"xyz": [fx, 0, 0], "along_wind": abs(fx), "cross_wind_left": 0},
                    "base_moment_nm": {"xyz": [0, 10, 0], "overturning_resultant": 10},
                }
                (path / entry["directory"] / "summary.json").write_text(json.dumps(summary))
            report = directional_envelope(path)
            self.assertEqual(report["screening_pass_count"], 1)
            self.assertEqual(report["envelope"]["force_x_n"]["min"], {
                "wind_from_deg": 90, "value": -180,
            })
            self.assertEqual(report["envelope"]["along_wind_force_n"]["max"], {
                "wind_from_deg": 90, "value": 180,
            })
