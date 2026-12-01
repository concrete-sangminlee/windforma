"""Collect governing wind directions for each reported load quantity."""

from math import isfinite
from pathlib import Path

from .comparison import read_summary
from .directional import study_cases


def range_with_angles(samples: list[dict], key: str) -> dict:
    values = [(sample["wind_from_deg"], sample["loads"][key]) for sample in samples]
    if any(type(value) not in (int, float) or not isfinite(value) for _, value in values):
        raise ValueError(f"non-finite directional quantity: {key}")
    minimum = min(values, key=lambda pair: pair[1])
    maximum = max(values, key=lambda pair: pair[1])
    return {
        "min": {"wind_from_deg": minimum[0], "value": minimum[1]},
        "max": {"wind_from_deg": maximum[0], "value": maximum[1]},
    }


def directional_envelope(directory: Path) -> dict:
    samples = []
    analysis = None
    for case, job, cells in study_cases(directory):
        report = read_summary(case)
        if report.get("wind_from_deg") != job.wind.from_deg or report.get("mesh_cells") != cells:
            raise ValueError(f"directional report does not match the study entry: {case}")
        if not report.get("analysis") or (analysis is not None and report["analysis"] != analysis):
            raise ValueError("directional reports must use the same analysis method")
        analysis = report["analysis"]
        try:
            force = report["force_n"]
            moment = report["base_moment_nm"]
            fx, fy, fz = force["xyz"]
            mx, my, mz = moment["xyz"]
            sample = {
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
        samples.append(sample)
    return {
        "analysis": analysis,
        "samples": samples,
        "screening_pass_count": sum(
            sample["screening_status"] == "screening_checks_passed" for sample in samples
        ),
        "envelope": {key: range_with_angles(samples, key) for key in samples[0]["loads"]},
    }
