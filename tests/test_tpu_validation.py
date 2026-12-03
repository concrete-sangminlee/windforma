from copy import deepcopy
from importlib.resources import files
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.facade_comparison import assemble_facade_comparison
from windforma.facade_stl_benchmark import INLET_CP_DEFINITION
from windforma.stl_observations import CP_DEFINITION
from windforma.tpu_mat import inspect_tpu_mat
from windforma.workspace_validation import render_validation, validation_csv

try:
    import numpy as np
    from scipy.io import savemat
except ImportError:
    np = None


class FacadeComparisonTests(unittest.TestCase):
    def test_compares_rotated_model_dimensions_with_tolerance_and_recomputes_metrics(self):
        first = {
            "kind": "steady_rans_facade_mean_benchmark", "schema_version": 1,
            "observation_source": "Test", "observations_sha256": "0" * 64,
            "observation_dataset_kind": "synthetic", "observation_averaging": "reported_area_mean_per_facade",
            "cp_definition": CP_DEFINITION, "solver_summary_sha256": "1" * 64, "inputs_sha256": "2" * 64,
            "conditions": {"building": {"width_m": 0.1, "depth_m": 0.1, "height_m": 0.4},
                           "reference_speed_m_s": 11, "reference_height_m": 0.4, "wind_from_deg": 300},
            "facades": [{"facade": "west", "observed_area_mean_cp": 0.5, "modeled_area_mean_cp": 0.75}],
        }
        second = deepcopy(first)
        second["conditions"]["building"]["width_m"] += 1e-10
        second["facades"][0]["modeled_area_mean_cp"] = 0.625
        results = [("Baseline", first, b"baseline"), ("Candidate", second, b"candidate")]
        comparison = assemble_facade_comparison(results)
        self.assertEqual([model["metrics"]["rmse_cp"] for model in comparison["models"]], [0.25, 0.125])
        second["cp_definition"] = INLET_CP_DEFINITION
        with self.assertRaisesRegex(ValueError, "different observation provenance or experimental conditions"):
            assemble_facade_comparison(results)
        second["cp_definition"] = CP_DEFINITION
        second["facades"][0]["observed_area_mean_cp"] = 0.25
        with self.assertRaisesRegex(ValueError, "different facade coverage or observed values"):
            assemble_facade_comparison(results)
        second["conditions"]["wind_from_deg"] = 270
        with self.assertRaisesRegex(ValueError, "different observation provenance or experimental conditions"):
            assemble_facade_comparison(results)

    def test_bundled_reports_render_and_reject_invalid_selection(self):
        report = json.loads(files("windforma").joinpath("workspace_assets/tpu-facade-validation.json").read_bytes())
        markup = render_validation(report, {"candidate": ["2"], "metric": ["error"]}, local=False)
        self.assertIn("Signed error (ΔCp) by facade", markup)
        self.assertIn("Candidate pressure has the opposite sign on North.", markup)
        self.assertIn(b"north,-0.6301,", validation_csv(report, {}))
        self.assertIn("bias_cp", report["models"][0]["metrics"])
        with self.assertRaisesRegex(ValueError, "Choose a model"):
            render_validation(report, {"candidate": ["999"]}, local=True)


@unittest.skipIf(np is None, "requires the optional TPU dependencies")
class TPURecordTests(unittest.TestCase):
    def test_retains_native_coordinate_and_azimuth_for_each_family(self):
        fields = {
            "Building_breadth": 0.1, "Building_depth": 0.1, "Building_height": 0.4,
            "Sample_period": 0.25, "Sample_frequency": 8,
            "Wind_direction_angle": 30, "Wind_azimuth": 45,
            "Location_of_measured_points": np.array([[20, -7], [1, 2], [8, 3], [4, 2]]),
            "Wind_pressure_coefficients": np.array([[1, -0.5], [3, -0.5]], dtype=np.float32),
        }
        with TemporaryDirectory() as folder:
            record = Path(folder) / "taps.mat"
            savemat(record, fields, do_compression=True)
            for family, direction in (("high-rise", 30), ("isolated-low-rise", 30), ("surrounded-low-rise", 45)):
                result = inspect_tpu_mat(record, family)
                self.assertEqual(result["wind_angle_native_deg"], direction)
                self.assertEqual(result["sample_count"], 2)
                self.assertEqual(result["taps"][0], {
                    "tap_id": 8, "face_id": 4, "native_x": 20, "native_y": 1,
                    "mean_cp": 2, "rms_fluctuation_cp": 1, "sample_min_cp": 1, "sample_max_cp": 3,
                })
            fields["Wind_pressure_coefficients"][1, 0] = np.nan
            savemat(record, fields)
            with self.assertRaisesRegex(ValueError, "non-finite"):
                inspect_tpu_mat(record, "high-rise")
            record.write_bytes(b"short record")
            with self.assertRaisesRegex(ValueError, "readable MATLAB"):
                inspect_tpu_mat(record, "high-rise")
