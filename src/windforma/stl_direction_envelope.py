"""Calculate load and pressure ranges for an imported-building wind study."""

from hashlib import sha256
from pathlib import Path

from .directional_envelope import angular_coverage, load_envelope, load_sample, range_with_angles
from .pressure_taps import parse_taps
from .stl_directional import stl_study_cases
from .stl_solver import summarize_stl
from .stl_summary import read_stl_summary
from .stl_taps import sample_stl_coordinates


def stl_direction_reports(directory: Path, *, saved_only: bool = False) -> tuple[dict, list]:
    cases = [(case, job, read_stl_summary(case, job)[0] if saved_only else summarize_stl(case))
             for case, job in stl_study_cases(directory)]
    builds = {report["run"]["openfoam_build"] for _, _, report in cases}
    surfaces = {report["mesh"]["canonical_sha256"] for _, _, report in cases}
    if len(builds) != 1:
        raise ValueError("the imported directional results have different OpenFOAM builds")
    if len(surfaces) != 1:
        raise ValueError("the imported directional results have different STL fingerprints")
    return {"canonical_sha256": surfaces.pop(), "openfoam_build": builds.pop()}, cases


def stl_direction_envelope(directory: Path, maximum_gap_deg: float | None = None, *, saved_only: bool = False) -> dict:
    identity, cases = stl_direction_reports(directory, saved_only=saved_only)
    samples = []
    for case, job, report in cases:
        sample = load_sample(case, job, report)
        sample["mesh_cells"] = report["mesh"]["mesh_quality"]["cells"]
        sample["execution_input_status"] = report.get("execution_inputs", {}).get("status", "unavailable")
        samples.append(sample)
    return {
        "schema_version": 1, "kind": "stl_direction_envelope",
        **identity, **load_envelope(samples, maximum_gap_deg),
    }


def stl_pressure_envelope(directory: Path, path: Path, max_distance_m: float,
                          maximum_gap_deg: float | None = None) -> dict:
    raw = path.read_bytes()
    taps, _ = parse_taps(raw.decode("utf-8-sig"), facade_required=False)
    identity, cases = stl_direction_reports(directory)
    directions = []
    per_tap: dict[str, list] = {identifier: [] for identifier, _, _ in taps}
    for case, job, report in cases:
        angle = job.wind.from_deg
        directions.append({"case": case.name, "wind_from_deg": angle,
                           "screening_status": report["quality"]["status"],
                           "execution_input_status": report["execution_inputs"]["status"]})
        for tap in sample_stl_coordinates(case, taps, max_distance_m)["samples"]:
            per_tap[tap["id"]].append({
                "wind_from_deg": angle, "cp": tap["cp"], "pressure_pa": tap["pressure_pa"],
                "wall_face_index": tap["wall_face_index"], "wall_distance_m": tap["wall_distance_m"],
                "wall_xyz_m": tap["wall_xyz_m"],
            })
    envelopes = []
    for identifier, _, point in taps:
        samples = per_tap[identifier]
        envelopes.append({
            "id": identifier, "xyz_m": point, "samples": samples,
            "cp": range_with_angles([(sample["wind_from_deg"], sample["cp"]) for sample in samples], "cp"),
        })
    return {
        "schema_version": 1, "kind": "stl_pressure_envelope", **identity,
        "taps_sha256": sha256(raw).hexdigest(), "max_distance_m": max_distance_m,
        "angular_coverage": angular_coverage(directions, maximum_gap_deg),
        "screening_pass_count": sum(item["screening_status"] == "screening_checks_passed" for item in directions),
        "directions": directions, "taps": envelopes,
    }
