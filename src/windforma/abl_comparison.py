"""Compare downstream ABL errors for matched probe locations."""

from dataclasses import replace
from pathlib import Path

from .abl_drift import audit_profile_drift
from .comparison import difference
from .config import Job


def compare_profiles(
    baseline_case: Path, baseline_probes: Path,
    candidate_case: Path, candidate_probes: Path,
    *, vary_ground_roughness: bool = False,
) -> dict:
    before = Job.read_case(baseline_case)
    after = Job.read_case(candidate_case)
    baseline = audit_profile_drift(baseline_case, baseline_probes)
    candidate = audit_profile_drift(candidate_case, candidate_probes)
    before_map, after_map = (report.get("ground_roughness", {}) for report in (baseline, candidate))
    before_z0 = None if before_map else before.wind.effective_ground_roughness_length_m
    after_z0 = None if after_map else after.wind.effective_ground_roughness_length_m
    map_changed = before_map.get("map_sha256") != after_map.get("map_sha256")
    terrain = None
    if vary_ground_roughness:
        adjusted = replace(before, wind=replace(before.wind, ground_roughness_length_m=after.wind.ground_roughness_length_m))
        if adjusted != after or (not map_changed and before_z0 == after_z0):
            raise ValueError("terrain comparison requires the ground roughness to be the only changed case setting")
        terrain = {"inlet_roughness_length_m": before.wind.roughness_length_m,
                   "baseline_ground_roughness_length_m": before_z0, "candidate_ground_roughness_length_m": after_z0}
        if before_map:
            terrain["baseline_map"] = before_map
        if after_map:
            terrain["candidate_map"] = after_map
    elif map_changed or (before.wind, before.building, before.domain) != (after.wind, after.building, after.domain):
        raise ValueError("ABL comparison requires identical wind, ground map, reference building, and domain")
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
        station = {
            "station_fraction": first["station_fraction"],
            "max_velocity_error_percent": difference(
                first["max_velocity_error_percent"], second["max_velocity_error_percent"],
            ),
            "rmse_velocity_error_percent": difference(
                first["rmse_velocity_error_percent"], second["rmse_velocity_error_percent"],
            ),
        }
        if vary_ground_roughness:
            station["sample_changes"] = [
                {"xyz_m": first_sample["xyz_m"],
                 **{field: difference(first_sample[field], second_sample[field])
                    for field in ("along_wind_velocity_m_s", "k_m2_s2", "epsilon_m2_s3")}}
                for first_sample, second_sample in zip(first["samples"], second["samples"], strict=True)
            ]
        pairs.append(station)

    result = {
        "kind": "empty_abl_comparison",
        "schema_version": 1,
        "baseline": {"probe_sha256": baseline["probes_sha256"], "screening_status": baseline["screening_status"]},
        "candidate": {"probe_sha256": candidate["probes_sha256"], "screening_status": candidate["screening_status"]},
        "max_velocity_error_percent": difference(
            baseline["max_velocity_error_percent"], candidate["max_velocity_error_percent"],
        ),
        "stations": pairs,
    }
    if terrain is not None:
        result.update(kind="empty_abl_ground_roughness_comparison", ground_roughness=terrain)
    return result
