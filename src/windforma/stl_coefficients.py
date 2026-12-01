"""Normalize imported-building resultants with explicit design references."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from .config import Job
from .stl_provenance import verify_stl_inputs


def stl_coefficients(case: Path, area: float, length: float | None = None) -> dict:
    job = Job.read_case(case)
    reference_length = job.building.height_m if length is None else length
    if any(not isfinite(value) or value <= 0 for value in (area, reference_length)):
        raise ValueError("reference area and length must be finite and positive")

    source = (case / "stl-summary.json").read_bytes()
    report = json.loads(source)
    if (not isinstance(report, dict) or report.get("schema_version") != 1
            or report.get("kind") != "stl_steady_rans"
            or report.get("solver_iteration") != job.solver.iterations
            or report.get("wind_from_deg") != job.wind.from_deg):
        raise ValueError("imported solver report does not match case inputs")

    inputs = verify_stl_inputs(case)
    if inputs["status"] == "verified" and report.get("execution_inputs") != inputs:
        raise ValueError("imported solver report is not tied to this execution snapshot; regenerate it")
    q_ref = job.wind.dynamic_pressure_pa
    force_scale = q_ref * area
    moment_scale = force_scale * reference_length
    if not all(isfinite(value) and value > 0 for value in (force_scale, moment_scale)):
        raise ValueError("reference force or moment is outside the numeric range")

    def measure(result, scale):
        if type(result) not in (int, float) or not isfinite(result):
            raise ValueError("imported solver report contains invalid force or moment values")
        coefficient = result / scale
        if not isfinite(coefficient):
            raise ValueError("non-finite imported load coefficient")
        return coefficient

    def vector(section, key, scale):
        values = section[key]
        if not isinstance(values, list) or len(values) != 3:
            raise ValueError(f"imported loads require a three-component {key} vector")
        return [measure(value, scale) for value in values]

    try:
        force, moment = report["force_n"], report["base_moment_nm"]
        status = report["quality"]["status"]
        return {
            "schema_version": 1, "kind": "stl_load_coefficients",
            "source_summary_sha256": sha256(source).hexdigest(),
            "screening_status": status,
            "reference_dynamic_pressure_pa": q_ref,
            "reference_area_m2": area,
            "reference_length_m": reference_length,
            "force_coefficients": {
                **{key: vector(force, key, force_scale) for key in ("xyz", "pressure_xyz", "viscous_xyz")},
                "along_wind": measure(force["along_wind"], force_scale),
                "cross_wind_left": measure(force["cross_wind_left"], force_scale),
            },
            "moment_coefficients": {
                **{key: vector(moment, key, moment_scale) for key in ("xyz", "pressure_xyz", "viscous_xyz")},
                "overturning_resultant": measure(moment["overturning_resultant"], moment_scale),
                "torsion_z": measure(moment["torsion_z"], moment_scale),
            },
        }
    except (KeyError, TypeError) as error:
        raise ValueError("incomplete imported solver report") from error
