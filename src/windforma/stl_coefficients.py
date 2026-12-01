"""Normalize imported-building resultants with the selected reference area."""

from math import isfinite
from pathlib import Path

from .config import Job
from .stl_projection import project_stl
from .stl_summary import read_stl_summary


def stl_coefficients(case: Path, area: float | None, length: float | None = None) -> dict:
    job = Job.read_case(case)
    reference_length = job.building.height_m if length is None else length
    dimensions = (reference_length,) if area is None else (area, reference_length)
    if any(not isfinite(value) or value <= 0 for value in dimensions):
        raise ValueError("reference area and length must be finite and positive")

    report, source_hash = read_stl_summary(case, job)
    reference = {"kind": "user_defined"}
    if area is None:
        projection = project_stl(case / "constant/triSurface/building.stl", 1, [job.wind.from_deg])
        if projection["source_sha256"] != report.get("mesh", {}).get("canonical_sha256"):
            raise ValueError("projected STL checksum does not match the imported solver report")
        area = projection["directions"][0]["projected_area_m2"]
        reference = {"kind": "normalized_stl_silhouette", "projection": projection}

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
            "source_summary_sha256": source_hash,
            "screening_status": status,
            "reference_dynamic_pressure_pa": q_ref,
            "reference_area_m2": area,
            "reference_area_provenance": reference,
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
