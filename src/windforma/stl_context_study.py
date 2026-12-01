"""Pair isolated and surrounded building results by their solved wind direction."""

from pathlib import Path

from .directional_envelope import angular_coverage, range_with_angles
from .stl_comparison import compare_stl_solves
from .stl_directional import stl_study_cases


def compare_context_studies(baseline: Path, candidate: Path, maximum_gap_deg: float | None = None) -> dict:
    first = {job.wind.from_deg: case for case, job in stl_study_cases(baseline)}
    second = {job.wind.from_deg: case for case, job in stl_study_cases(candidate)}
    if first.keys() != second.keys():
        raise ValueError("surroundings study requires the same wind directions in both studies")
    coverage = angular_coverage([{"wind_from_deg": angle} for angle in first], maximum_gap_deg)

    directions = []
    for angle, case in first.items():
        change = compare_stl_solves(case, second[angle], context_experiment=True)
        directions.append({"wind_from_deg": angle, "baseline_case": case.name,
                           "candidate_case": second[angle].name, **change})
    metrics = ("along_wind_force_n", "overturning_moment_nm")
    limits = {
        name: range_with_angles([(row["wind_from_deg"], row["changes"][name]["difference"])
                                for row in directions], name)
        for name in metrics
    }
    return {
        "schema_version": 1, "kind": "stl_directional_surroundings_comparison",
        "canonical_surface_sha256": directions[0]["canonical_surface_sha256"],
        "angular_coverage": coverage, "directions": directions, "change_envelope": limits,
        "screening_pass_count": sum(row["both_screening_passed"] for row in directions),
    }
