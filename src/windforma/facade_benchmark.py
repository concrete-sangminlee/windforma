"""Compare observed facade-area mean coefficients with native box results."""

import csv
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import json
from math import isfinite
from pathlib import Path

from .config import Job
from .facade_stl_benchmark import INLET_CP_DEFINITION, rotated_facade_summary
from .mesh import FACADES
from .observation_stats import DATASET_KINDS, error_statistics
from .stl_observations import CP_DEFINITION


def read_observed_means(raw: bytes) -> dict[str, float]:
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = table.fieldnames or []
    if len(columns) != len(set(columns)) or not {"facade", "observed_area_mean_cp"}.issubset(columns):
        raise ValueError("facade observations require unique facade and observed_area_mean_cp columns")
    means = {}
    for row in table:
        try:
            facade = row["facade"].strip()
            coefficient = float(row["observed_area_mean_cp"])
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"invalid facade observation on line {table.line_num}") from error
        if facade not in FACADES or facade in means or not isfinite(coefficient):
            raise ValueError(f"unknown, repeated or invalid facade on line {table.line_num}")
        means[facade] = coefficient
    if not means:
        raise ValueError("facade observations contain no area means")
    return means


def benchmark_facades(case: Path, observations: Path, source: str, kind: str,
                      rotation: float | None = None, *, inlet_reference: bool = False,
                      launcher: str | None = None) -> dict:
    if not source.strip() or kind not in DATASET_KINDS:
        raise ValueError("provide a source citation and a wind_tunnel, field, or synthetic dataset kind")
    observed = observations.read_bytes()
    means = read_observed_means(observed)
    inputs = (case / "inputs.json").read_bytes()
    input_digest = sha256(inputs).hexdigest()
    job = Job.from_mapping(json.loads(inputs))
    if rotation is None:
        if inlet_reference:
            raise ValueError("inlet reference pressure requires a rectangular STL building frame")
        summary = (case / "summary.json").read_bytes()
        report = json.loads(summary)
        if not isinstance(report, dict) or report.get("analysis") != "steady_incompressible_rans_k_epsilon":
            raise ValueError("facade mean benchmarking requires a solved rectangular building case")
        provenance = report.get("provenance", {})
        fingerprints = provenance.get("case_file_sha256_at_report_time", {}) if isinstance(provenance, dict) else None
        if not isinstance(fingerprints, dict):
            raise ValueError("invalid rectangular result provenance")
        recorded = fingerprints.get("inputs.json")
        if recorded is not None and recorded != input_digest:
            raise ValueError("case inputs differ from the recorded facade result")
        building = job.building
        pressures = report.get("facade_pressure", {})
        model = {"geometry": "rectangular_block_mesh", "mesh_cells": report.get("mesh_cells"),
                 "iterations": job.solver.iterations}
    else:
        report, summary, building, pressures, model = rotated_facade_summary(
            case, job, rotation, input_digest, inlet_reference=inlet_reference, launcher=launcher,
        )
    model.update({
        "turbulence_model": job.solver.turbulence_model,
        "turbulence_advection": job.solver.turbulence_advection,
        "inlet_roughness_length_m": job.wind.roughness_length_m,
        "ground_roughness_length_m": job.wind.effective_ground_roughness_length_m,
    })
    rows = []
    if not isinstance(pressures, dict):
        raise ValueError("invalid facade pressure statistics")
    for facade, expected in means.items():
        statistics = pressures.get(facade, {})
        if not isinstance(statistics, dict):
            raise ValueError(f"invalid facade pressure statistics for {facade}")
        area, predicted = statistics.get("area_m2"), statistics.get("cp_area_weighted")
        if (type(area) not in (int, float) or not isfinite(area) or area <= 0
                or type(predicted) not in (int, float) or not isfinite(predicted)):
            raise ValueError(f"the result is missing finite area-mean pressure for {facade}")
        row = {"facade": facade, "surface_area_m2": area, "modeled_area_mean_cp": predicted,
               "observed_area_mean_cp": expected, "modeled_minus_observed_cp": predicted - expected}
        if "area_fraction_of_ideal" in statistics:
            row["surface_area_fraction_of_ideal"] = statistics["area_fraction_of_ideal"]
        rows.append(row)
    bias, mae, rmse = error_statistics([row["modeled_minus_observed_cp"] for row in rows])
    quality = report.get("quality", {})
    return {
        "schema_version": 1, "kind": "steady_rans_facade_mean_benchmark", "observation_source": source,
        "observation_dataset_kind": kind, "observation_averaging": "reported_area_mean_per_facade",
        "cp_definition": INLET_CP_DEFINITION if inlet_reference else CP_DEFINITION, "conditions": {
            "building": asdict(building), "wind_from_deg": (job.wind.from_deg + (rotation or 0)) % 360,
            "reference_speed_m_s": job.wind.reference_speed_m_s, "reference_height_m": job.wind.reference_height_m,
        },
        "model": model,
        "screening_status": quality.get("status") if isinstance(quality, dict) else None,
        "metrics_equal_facade_weight": {"facade_count": len(rows), "bias_cp": bias, "mae_cp": mae, "rmse_cp": rmse},
        "facades": rows, "observations_sha256": sha256(observed).hexdigest(),
        "solver_summary_sha256": sha256(summary).hexdigest(), "inputs_sha256": input_digest,
    }
