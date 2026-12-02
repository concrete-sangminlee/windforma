"""Compare independently sampled along-wind pressure forces on equal time blocks."""

import csv
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import json
from math import isclose, isfinite
from pathlib import Path
import re
from statistics import fmean, median, pstdev

from .config import Job
from .force_diagnostics import duration_extrema, force_spectrum
from .provenance import case_checksums
from .transient import EXECUTION_MESH, read_transient_execution, transient_input_files
from .transient_loads import load_samples


COEFFICIENT = "along_wind_pressure_force_over_reference_dynamic_pressure_and_frontal_area"
TIME_BASIS = "model_seconds"
SOURCES = ("wind_tunnel", "field", "commercial_cfd")
COLUMNS = ("model_time_s", "along_wind_pressure_force_coefficient")
FORCE_DIAGNOSTICS_FILE = "force-diagnostics.json"


def step_index(value: float, dt: float, label: str) -> int:
    ratio = value / dt
    if not isfinite(ratio) or value < 0 or not isclose(ratio, round(ratio), rel_tol=0, abs_tol=1e-7):
        raise ValueError(f"{label} must be a nonnegative multiple of the common model time step")
    return round(ratio)


def reference_series(raw: bytes, dt: float) -> list[float]:
    rows = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""))
    if tuple(next(rows, ())) != COLUMNS:
        raise ValueError(f"reference CSV must contain {', '.join(COLUMNS)} in that order")
    values = []
    for step, row in enumerate(rows, 1):
        try:
            time, coefficient = map(float, row)
        except ValueError as error:
            raise ValueError(f"invalid reference load at CSV row {step + 1}") from error
        if not isclose(time, step * dt, rel_tol=1e-9, abs_tol=dt * 1e-9) or not isfinite(coefficient):
            raise ValueError(f"reference time or force coefficient is invalid at CSV row {step + 1}")
        values.append(coefficient)
    return values


def history_blocks(values: list[float], start: float, duration: float, size: int) -> dict:
    blocks = []
    for offset in range(0, len(values), size):
        portion = values[offset:offset + size]
        block_start = start + len(blocks) * duration
        blocks.append({"start_s": block_start, "end_s": block_start + duration, "mean": fmean(portion),
                       "standard_deviation": pstdev(portion), "minimum": min(portion), "maximum": max(portion)})
    statistics = {}
    for key in ("mean", "standard_deviation", "minimum", "maximum"):
        values_by_block = [block[key] for block in blocks]
        statistics[key] = {"median": median(values_by_block), "range": (min(values_by_block), max(values_by_block))}
    return {"blocks": blocks, "statistics_across_blocks": statistics}


def check_reference(metadata: dict, conditions: dict, reference_sha256: str) -> float:
    if (not isinstance(metadata, dict) or metadata.get("schema_version") != 1
            or metadata.get("time_basis") != TIME_BASIS or metadata.get("coefficient_definition") != COEFFICIENT
            or metadata.get("source_kind") not in SOURCES or not isinstance(metadata.get("source"), str)
            or not metadata["source"].strip()):
        raise ValueError("reference metadata must identify the source, coefficient definition and model time basis")
    if metadata.get("series_sha256") != reference_sha256:
        raise ValueError("reference CSV differs from the metadata checksum")
    raw_digest = metadata.get("source_data_sha256")
    if raw_digest is not None and (not isinstance(raw_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", raw_digest)):
        raise ValueError("reference source_data_sha256 must be a lowercase SHA-256 digest")
    reference_conditions = metadata.get("conditions")
    for name, expected in conditions.items():
        actual = reference_conditions.get(name) if isinstance(reference_conditions, dict) else None
        if type(actual) not in (int, float) or not isclose(actual, expected, rel_tol=1e-8):
            raise ValueError(f"reference and CFD differ in {name}")
    dt = metadata.get("time_step_s")
    if type(dt) not in (int, float) or not isfinite(dt) or dt <= 0:
        raise ValueError("reference metadata must specify a finite positive time_step_s")
    return dt


def benchmark_transient_force(case: Path, series: Path, metadata_file: Path, *, model_start: float,
                              reference_start: float, duration: float, blocks: int,
                              spectrum_segment_samples: int | None = None, band_edges_hz: tuple[float, ...] = (),
                              duration_sweep_s: tuple[float, ...] = ()) -> dict:
    if band_edges_hz and spectrum_segment_samples is None:
        raise ValueError("frequency bands require a spectrum segment length")
    raw, execution, plan = read_transient_execution(case)
    if execution.get("geometry") != "box":
        raise ValueError("the benchmark requires a completed rectangular transient case")
    inputs = case_checksums(case, transient_input_files(execution["kind"]))
    if inputs != execution.get("input_sha256") or case_checksums(case, EXECUTION_MESH) != execution.get("mesh_sha256"):
        raise ValueError("transient inputs or native mesh differ from the recorded execution")
    job = Job.read_case(case)
    if case_checksums(case, ("inputs.json",))["inputs.json"] != inputs["inputs.json"]:
        raise ValueError("transient case inputs changed while reading")

    wind = job.wind
    conditions = {**asdict(job.building), "wind_from_deg": wind.from_deg,
                  "reference_speed_m_s": wind.reference_speed_m_s, "reference_height_m": wind.reference_height_m}
    raw_series, raw_metadata = series.read_bytes(), metadata_file.read_bytes()
    csv_digest = sha256(raw_series).hexdigest()
    metadata = json.loads(raw_metadata)
    dt = check_reference(metadata, conditions, csv_digest)
    stride = step_index(dt, plan.time_step_s, "reference sampling interval")
    if stride < 1:
        raise ValueError("the reference sampling interval must cover at least one native CFD time step")
    model_offset = step_index(model_start, dt, "CFD window start")
    reference_offset = step_index(reference_start, dt, "reference window start")
    size = step_index(duration, dt, "block duration")
    if type(blocks) is not int or blocks < 2 or size < 2:
        raise ValueError("use at least two blocks with at least two samples per block")
    count = size * blocks
    if (model_offset + count) * stride > plan.steps:
        raise ValueError("the CFD execution is shorter than the requested blocks")

    reference = reference_series(raw_series, dt)[reference_offset:reference_offset + count]
    if len(reference) != count:
        raise ValueError("the reference history is shorter than the requested blocks")
    samples, evidence = load_samples(case, (model_offset + 1) * dt, (model_offset + count) * dt, pressure_only=True)
    if len(samples) != (count - 1) * stride + 1 or sha256(raw).hexdigest() != evidence["transient_summary_sha256"]:
        raise ValueError("the recorded CFD source or sampled window changed during comparison")

    dx, dy = wind.direction
    building = job.building
    area = building.height_m * (building.depth_m * abs(dx) + building.width_m * abs(dy))
    scale = wind.dynamic_pressure_pa * area
    modeled = [(dx * force[0] + dy * force[1]) / scale for _, force, _ in samples[::stride]]
    model_report = history_blocks(modeled, model_offset * dt, size * dt, size)
    reference_report = history_blocks(reference, reference_offset * dt, size * dt, size)
    differences = {key: stat["median"] - reference_report["statistics_across_blocks"][key]["median"]
                   for key, stat in model_report["statistics_across_blocks"].items()}
    result = {
        "schema_version": 1, "kind": "transient_pressure_force_benchmark", "time_basis": TIME_BASIS,
        "coefficient_definition": COEFFICIENT, "conditions": conditions, "projected_frontal_area_m2": area,
        "time_step_s": dt, "native_samples_per_reference_interval": stride, "blocks_per_series": blocks,
        "samples_per_block": size, "block_duration_s": size * dt,
        "model": model_report, "reference": reference_report, "model_minus_reference_block_medians": differences,
        "source": {"kind": metadata["source_kind"], "description": metadata["source"], "series_sha256": csv_digest,
                   "metadata_sha256": sha256(raw_metadata).hexdigest(), "declared_raw_sha256": metadata.get("source_data_sha256")},
        "cfd_execution": {**evidence, "mesh_quality": execution.get("mesh_quality"),
                          "run": execution.get("run")},
    }
    diagnostics = {}
    if spectrum_segment_samples is not None:
        diagnostics["spectrum"] = force_spectrum(modeled, reference, dt, spectrum_segment_samples, band_edges_hz)
    if duration_sweep_s:
        steps = [step_index(value, dt, "peak duration") for value in duration_sweep_s]
        diagnostics["duration_sweep"] = duration_extrema(modeled, reference, dt, steps)
    if diagnostics:
        result["diagnostics"] = diagnostics
    return result
