"""Report directional variation of mean flow at fixed building-site points."""

from hashlib import sha256
from pathlib import Path

from .directional_envelope import angular_coverage, range_with_angles
from .pressure_taps import parse_taps
from .stl_directional import stl_study_cases
from .stl_flow_probes import sample_stl_flow_points


def stl_flow_envelope(directory: Path, path: Path, launcher: str | None,
                      maximum_gap_deg: float | None = None) -> dict:
    raw = path.read_bytes()
    points, _ = parse_taps(raw.decode("utf-8-sig"), facade_required=False)
    cases = stl_study_cases(directory)
    coverage = angular_coverage([{"wind_from_deg": job.wind.from_deg} for _, job in cases], maximum_gap_deg)
    reports = [(case.name, sample_stl_flow_points(case, points, launcher)) for case, _ in cases]
    builds = {report["openfoam_build"] for _, report in reports}
    surfaces = {report["canonical_sha256"] for _, report in reports}
    if len(builds) != 1 or len(surfaces) != 1:
        raise ValueError("directional flow probes require matching OpenFOAM builds and normalized surfaces")

    directions = []
    by_point: dict[str, list] = {identifier: [] for identifier, _, _ in points}
    for name, report in reports:
        angle = report["wind_from_deg"]
        directions.append({"case": name, "wind_from_deg": angle, "screening_status": report["screening_status"],
                           "source_summary_sha256": report["source_summary_sha256"], "raw_output": report["raw_output"]})
        for sample in report["samples"]:
            by_point[sample["id"]].append({"wind_from_deg": angle, **sample})

    envelopes = []
    for identifier, _, coords in points:
        samples = by_point[identifier]
        envelopes.append({
            "id": identifier, "xyz_m": coords, "samples": samples,
            **{field: range_with_angles([(sample["wind_from_deg"], sample[field]) for sample in samples], field)
               for field in ("mean_speed_m_s", "speed_ratio", "along_wind_velocity_m_s")},
        })

    wind = cases[0][1].wind
    return {
        "schema_version": 1, "kind": "stl_flow_envelope", "points_sha256": sha256(raw).hexdigest(),
        "openfoam_build": builds.pop(), "canonical_sha256": surfaces.pop(),
        "reference_speed_m_s": wind.reference_speed_m_s, "reference_height_m": wind.reference_height_m,
        "angular_coverage": coverage, "directions": directions, "points": envelopes,
        "screening_pass_count": sum(row["screening_status"] == "screening_checks_passed" for row in directions),
    }
