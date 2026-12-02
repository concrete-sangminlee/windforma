from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.case import prepare_case
from windforma.config import Job, TransientPlan
from windforma.provenance import case_checksums
from windforma.transient import EXECUTION_INPUTS, EXECUTION_MESH, LOADS_FOLDER, PLAN_FILE, SUMMARY_FILE, write_json
from windforma.transient_force_benchmark import COEFFICIENT, COLUMNS, benchmark_transient_force


class TransientForceBenchmarkTests(unittest.TestCase):
    def test_equal_blocks_use_pressure_components_and_verify_both_sources(self):
        job = Job.read(Path("examples/transient-box.toml"))
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            case = folder / "case"
            prepare_case(job, case, transient=TransientPlan(0.1, 8))
            (case / PLAN_FILE).touch()
            (case / EXECUTION_MESH[0]).parent.mkdir(parents=True, exist_ok=True)
            for name in EXECUTION_MESH:
                (case / name).touch()
            (case / LOADS_FOLDER).mkdir(parents=True)
            force, moment = (LOADS_FOLDER / name for name in ("force.dat", "moment.dat"))
            coefficients = (-99, 1, 4, -1, 5, 99, 17, -8)
            scale = job.wind.dynamic_pressure_pa * job.building.depth_m * job.building.height_m
            (case / force).write_text("".join(f"{i / 10} 10 0 0 {cp * scale} 0 0 0 0 0\n"
                                              for i, cp in enumerate(coefficients, 1)))
            (case / moment).write_text("".join(f"{i / 10} 0 0 0 0 0 0 0 0 0\n" for i in range(1, 9)))
            write_json(case / SUMMARY_FILE, {
                "schema_version": 1, "kind": "transient_urans_execution", "geometry": "box",
                "plan": {"time_step_s": 0.1, "steps": 8},
                "input_sha256": case_checksums(case, EXECUTION_INPUTS), "mesh_sha256": case_checksums(case, EXECUTION_MESH),
                "pressure_and_viscous_load_sha256": case_checksums(case, (force.as_posix(), moment.as_posix())),
            })
            series, metadata_file = folder / "reference.csv", folder / "reference.json"
            data = (",".join(COLUMNS) + "\n0.1,0.5\n0.2,1.5\n0.3,0.5\n0.4,3.5\n").encode()
            series.write_bytes(data)
            metadata = {
                "schema_version": 1, "source": "Synthetic regression fixture", "source_kind": "commercial_cfd",
                "time_basis": "model_seconds", "time_step_s": 0.1, "coefficient_definition": COEFFICIENT,
                "series_sha256": sha256(data).hexdigest(),
                "conditions": {"width_m": 1, "depth_m": 0.7, "height_m": 1.5, "wind_from_deg": 270,
                               "reference_speed_m_s": 4, "reference_height_m": 1.5},
            }
            write_json(metadata_file, metadata)
            args = (case, series, metadata_file)
            windows = {"model_start": 0.1, "reference_start": 0, "duration": 0.2, "blocks": 2}
            report = benchmark_transient_force(*args, **windows)
            self.assertEqual(report["samples_per_block"], 2)
            self.assertAlmostEqual(report["model"]["blocks"][1]["minimum"], -1)
            self.assertAlmostEqual(report["model_minus_reference_block_medians"]["maximum"], 2)
            self.assertEqual(report["cfd_execution"]["sampled_time_range_s"], (0.2, 0.5))
            detailed = benchmark_transient_force(*args, **windows, spectrum_segment_samples=4,
                                                 band_edges_hz=(0, 2.5, 5), duration_sweep_s=(0.2, 0.4))
            self.assertNotIn("diagnostics", report)
            self.assertEqual(detailed["diagnostics"]["spectrum"]["segment_count"], 1)
            self.assertEqual(detailed["diagnostics"]["duration_sweep"][0]["block_count"], 2)
            with self.assertRaisesRegex(ValueError, "multiple of the common model time step"):
                benchmark_transient_force(*args, **{**windows, "duration": 0.21})
            series.write_bytes(data.replace(b"0.3,0.5", b"0.2,0.5"))
            with self.assertRaisesRegex(ValueError, "differs from the metadata checksum"):
                benchmark_transient_force(*args, **windows)
            metadata["series_sha256"] = sha256(series.read_bytes()).hexdigest()
            write_json(metadata_file, metadata)
            with self.assertRaisesRegex(ValueError, "invalid at CSV row 4"):
                benchmark_transient_force(*args, **windows)
            metadata["time_step_s"] = 0.15
            write_json(metadata_file, metadata)
            with self.assertRaisesRegex(ValueError, "reference sampling interval must be a nonnegative multiple"):
                benchmark_transient_force(*args, **windows)
            coarser_csv = (",".join(COLUMNS) + "\n0.2,1\n0.4,-1\n0.6,99\n0.8,-8\n").encode()
            series.write_bytes(coarser_csv)
            metadata.update(time_step_s=0.2, series_sha256=sha256(coarser_csv).hexdigest())
            write_json(metadata_file, metadata)
            report = benchmark_transient_force(*args, **{**windows, "model_start": 0, "duration": 0.4})
            self.assertEqual(report["native_samples_per_reference_interval"], 2)
            for value in report["model_minus_reference_block_medians"].values():
                self.assertAlmostEqual(value, 0)
