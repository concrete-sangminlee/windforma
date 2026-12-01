"""Compare numerical results for the same building and wind conditions."""

import json
from math import isfinite
from pathlib import Path

from .config import Job
from .mesh import FACADES


def read_summary(directory: Path) -> dict:
    path = directory / "summary.json"
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError(f"unsupported report schema in {path}")
    return data


def difference(baseline, candidate) -> dict:
    if not all(type(value) in (int, float) and isfinite(value) for value in (baseline, candidate)):
        raise ValueError("comparison requires finite numeric report quantities")
    delta = candidate - baseline
    return {
        "baseline": baseline,
        "candidate": candidate,
        "difference": delta,
        "percent_change": 100 * delta / abs(baseline) if baseline else None,
    }


def compare_cases(baseline: Path, candidate: Path) -> dict:
    first_job, second_job = Job.read_case(baseline), Job.read_case(candidate)
    if (first_job.building, first_job.wind) != (second_job.building, second_job.wind):
        raise ValueError("case comparison requires identical building and wind inputs")
    first, second = read_summary(baseline), read_summary(candidate)
    if not first.get("analysis") or first["analysis"] != second.get("analysis"):
        raise ValueError("case comparison requires the same analysis method")
    try:
        quantities = {
            "along_wind_force_n": difference(
                first["force_n"]["along_wind"], second["force_n"]["along_wind"]
            ),
            "overturning_moment_nm": difference(
                first["base_moment_nm"]["overturning_resultant"],
                second["base_moment_nm"]["overturning_resultant"],
            ),
        }
        face_cp = {
            name: difference(
                first["facade_pressure"][name]["cp_area_weighted"],
                second["facade_pressure"][name]["cp_area_weighted"],
            )
            for name in FACADES
        }
        return {
            "baseline": str(baseline),
            "candidate": str(candidate),
            "mesh_cells": difference(first["mesh_cells"], second["mesh_cells"]),
            "screening_status": {
                "baseline": first["quality"]["status"],
                "candidate": second["quality"]["status"],
            },
            "quantities": quantities,
            "area_weighted_cp": face_cp,
        }
    except (KeyError, TypeError) as error:
        raise ValueError(f"case comparison requires complete summaries: {error}") from error
