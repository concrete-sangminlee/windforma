"""Collect governing wind directions for each reported load quantity."""

from math import isfinite
from pathlib import Path

from .comparison import read_summary
from .config import Job
from .directional import study_cases, validate_study_angles
from .pressure_taps import read_taps, sample_coordinates


def range_with_angles(values: list[tuple], key: str) -> dict:
    if any(type(value) not in (int, float) or not isfinite(value) for _, value in values):
        raise ValueError(f"non-finite directional quantity: {key}")
    minimum = min(values, key=lambda pair: pair[1])
    maximum = max(values, key=lambda pair: pair[1])
    return {
        "min": {"wind_from_deg": minimum[0], "value": minimum[1]},
        "max": {"wind_from_deg": maximum[0], "value": maximum[1]},
    }


def angular_coverage(samples: list[dict], maximum_gap_deg: float | None = None) -> dict:
    angles = sorted(sample["wind_from_deg"] for sample in samples)
    validate_study_angles(angles)
    if maximum_gap_deg is not None and (not isfinite(maximum_gap_deg) or not 0 < maximum_gap_deg <= 360):
        raise ValueError("maximum angular gap must be in (0, 360] degrees")
    next_angles = angles[1:] + angles[:1]
    gaps = [
        {"start_wind_from_deg": start, "end_wind_from_deg": end,
         "gap_deg": end - start if end > start else (360 - start) + end}
        for start, end in zip(angles, next_angles, strict=True)
    ]
    widest = max(gaps, key=lambda gap: gap["gap_deg"])
    return {
        "sampled_angles_deg": angles, "gaps": gaps, "widest_gap": widest,
        "maximum_gap_deg": maximum_gap_deg,
        "gap_limit_met": None if maximum_gap_deg is None else widest["gap_deg"] <= maximum_gap_deg,
    }


def validated_directional_reports(directory: Path) -> list[tuple]:
    reports = []
    analysis = None
    for case, job, cells in study_cases(directory):
        report = read_summary(case)
        if report.get("wind_from_deg") != job.wind.from_deg or report.get("mesh_cells") != cells:
            raise ValueError(f"directional report does not match the study entry: {case}")
        if not report.get("analysis") or (analysis is not None and report["analysis"] != analysis):
            raise ValueError("directional reports must use the same analysis method")
        analysis = report["analysis"]
        reports.append((case, job, report))
    return reports


def load_sample(case: Path, job: Job, report: dict) -> dict:
    try:
        force = report["force_n"]
        moment = report["base_moment_nm"]
        fx, fy, fz = force["xyz"]
        mx, my, mz = moment["xyz"]
        return {
            "case": case.name,
            "wind_from_deg": job.wind.from_deg,
            "screening_status": report["quality"]["status"],
            "loads": {
                "force_x_n": fx, "force_y_n": fy, "force_z_n": fz,
                "along_wind_force_n": force["along_wind"],
                "cross_wind_force_n": force["cross_wind_left"],
                "base_moment_x_nm": mx, "base_moment_y_nm": my, "base_torsion_nm": mz,
                "overturning_moment_nm": moment["overturning_resultant"],
            },
        }
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"incomplete directional loads in {case}") from error


def load_envelope(samples: list[dict], maximum_gap_deg: float | None = None) -> dict:
    return {
        "samples": samples,
        "angular_coverage": angular_coverage(samples, maximum_gap_deg),
        "screening_pass_count": sum(
            sample["screening_status"] == "screening_checks_passed" for sample in samples
        ),
        "envelope": {
            key: range_with_angles([(sample["wind_from_deg"], sample["loads"][key])
                                    for sample in samples], key)
            for key in samples[0]["loads"]
        },
    }


def directional_envelope(directory: Path, maximum_gap_deg: float | None = None) -> dict:
    reports = validated_directional_reports(directory)
    samples = [load_sample(case, job, report) for case, job, report in reports]
    return {"analysis": reports[0][2]["analysis"], **load_envelope(samples, maximum_gap_deg)}


def pressure_envelope(directory: Path, taps_path: Path, maximum_gap_deg: float | None = None) -> dict:
    taps = read_taps(taps_path)
    reports = validated_directional_reports(directory)
    directions = []
    per_tap = {identifier: [] for identifier, _, _ in taps}
    for case, job, report in reports:
        angle = job.wind.from_deg
        try:
            status = report["quality"]["status"]
        except (TypeError, KeyError) as error:
            raise ValueError(f"missing directional screening status in {case}") from error
        directions.append({"wind_from_deg": angle, "screening_status": status})
        for tap in sample_coordinates(case, taps)["samples"]:
            per_tap[tap["id"]].append({
                "wind_from_deg": angle, "cp": tap["cp"], "cells_used": tap["cells_used"],
            })

    envelopes = []
    for identifier, facade, coords in taps:
        samples = per_tap[identifier]
        envelopes.append({
            "id": identifier, "facade": facade, "xyz_m": coords,
            "cp": range_with_angles([(sample["wind_from_deg"], sample["cp"]) for sample in samples], "cp"),
            "samples": samples,
        })
    return {
        "analysis": reports[0][2]["analysis"], "directions": directions, "taps": envelopes,
        "angular_coverage": angular_coverage(directions, maximum_gap_deg),
        "screening_pass_count": sum(
            direction["screening_status"] == "screening_checks_passed" for direction in directions
        ),
    }
