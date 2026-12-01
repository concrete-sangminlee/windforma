"""Compare downstream ABL errors for matched probe locations."""

from pathlib import Path

from .abl_drift import audit_profile_drift
from .comparison import difference
from .config import Job


def compare_profiles(
    baseline_case: Path, baseline_probes: Path,
    candidate_case: Path, candidate_probes: Path,
) -> dict:
    before = Job.read_case(baseline_case)
    after = Job.read_case(candidate_case)
    if (before.wind, before.building, before.domain) != (after.wind, after.building, after.domain):
        raise ValueError("ABL comparison requires identical wind, reference building, and domain")
    baseline = audit_profile_drift(baseline_case, baseline_probes)
    candidate = audit_profile_drift(candidate_case, candidate_probes)
    reference = baseline["stations"]
    other = candidate["stations"]
    if len(reference) != len(other):
        raise ValueError("ABL comparison requires matching probe coordinates")
    pairs = []
    for first, second in zip(reference, other, strict=True):
        first_points = [sample["xyz_m"] for sample in first["samples"]]
        second_points = [sample["xyz_m"] for sample in second["samples"]]
        if first["station_fraction"] != second["station_fraction"] or first_points != second_points:
            raise ValueError("ABL comparison requires matching probe coordinates")
        pairs.append({
            "station_fraction": first["station_fraction"],
            "max_velocity_error_percent": difference(
                first["max_velocity_error_percent"], second["max_velocity_error_percent"],
            ),
            "rmse_velocity_error_percent": difference(
                first["rmse_velocity_error_percent"], second["rmse_velocity_error_percent"],
            ),
        })

    return {
        "kind": "empty_abl_comparison",
        "schema_version": 1,
        "baseline": {"probe_sha256": baseline["probes_sha256"], "screening_status": baseline["screening_status"]},
        "candidate": {"probe_sha256": candidate["probes_sha256"], "screening_status": candidate["screening_status"]},
        "max_velocity_error_percent": difference(
            baseline["max_velocity_error_percent"], candidate["max_velocity_error_percent"],
        ),
        "stations": pairs,
    }
