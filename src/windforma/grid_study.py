"""Estimate discretization sensitivity for three systematically refined meshes."""

from math import exp, expm1, isclose, isfinite, log
from pathlib import Path

from .comparison import read_summary
from .config import Job


def estimate_grid_uncertainty(sizes, values) -> dict:
    fine, medium, coarse = values
    baseline = dict(zip(("fine", "medium", "coarse"), values, strict=True))
    if not all(isfinite(value) for value in values):
        raise ValueError("grid study quantities must be finite")
    d21, d32 = medium - fine, coarse - medium
    if not all(map(isfinite, (d21, d32))):
        raise ValueError("grid study changes must be finite")
    tolerance = max(abs(value) for value in values) * 1e-12
    if min(abs(d21), abs(d32)) <= tolerance:
        return {"status": "changes_too_small_to_fit_order", **baseline}
    if (d21 > 0) != (d32 > 0):
        return {"status": "non_monotonic", **baseline}

    finer_ratio = log(sizes[1] / sizes[0])
    coarser_ratio = log(sizes[2] / sizes[1])
    observed = log(abs(d32)) - log(abs(d21))
    if observed <= log(coarser_ratio / finer_ratio):
        return {"status": "no_positive_order_fit", **baseline}

    # The power-law error model phi(h) = phi(0) + C*h^p supports unequal ratios.
    def log_expm1(value):
        return value if value > 50 else log(expm1(value))

    def predicted(order):
        return (order * finer_ratio + log_expm1(order * coarser_ratio)
                - log_expm1(order * finer_ratio))

    lower, upper = 0.0, 1.0
    while predicted(upper) < observed:
        upper *= 2
    for _ in range(64):
        midpoint = (lower + upper) / 2
        if predicted(midpoint) < observed:
            lower = midpoint
        else:
            upper = midpoint

    order = (lower + upper) / 2
    exponent = order * finer_ratio
    correction = -d21 * exp(-exponent) if exponent > 50 else -d21 / expm1(exponent)
    return {
        "status": "estimated",
        **baseline,
        "observed_order": order,
        "richardson_extrapolated": fine + correction,
        "fine_grid_gci_percent": 125 * abs(correction / fine) if fine else None,
    }


def analyze_grid_study(directories: list[Path]) -> dict:
    if len(directories) != 3:
        raise ValueError("grid study requires three cases")
    jobs = [Job.read_case(directory) for directory in directories]
    if any((job.building, job.wind) != (jobs[0].building, jobs[0].wind) for job in jobs[1:]):
        raise ValueError("grid study requires identical building and wind inputs")
    if any(job.domain != jobs[0].domain for job in jobs[1:]):
        raise ValueError("grid study requires identical domain settings")
    if any(job.solver.equilibrium_abl_diffusion != jobs[0].solver.equilibrium_abl_diffusion
           for job in jobs[1:]):
        raise ValueError("grid study requires identical ABL diffusion settings")
    if any(job.solver.kinematic_viscosity_m2_s != jobs[0].solver.kinematic_viscosity_m2_s for job in jobs[1:]):
        raise ValueError("grid study requires identical fluid viscosity")
    if any(job.solver.simple_controls() != jobs[0].solver.simple_controls() for job in jobs[1:]):
        raise ValueError("grid study requires identical SIMPLE controls")
    wall_spacings = {
        (job.solver.ground_first_cell_m, job.solver.roof_first_cell_m, job.solver.facade_first_cell_m)
        for job in jobs
    }
    if len(wall_spacings) != 1:
        raise ValueError("grid study requires identical wall spacing settings")
    cases = [(directory, read_summary(directory)) for directory in directories]
    try:
        if len({summary["analysis"] for _, summary in cases}) != 1:
            raise ValueError("grid study requires the same analysis method")
        if any(summary["quality"]["status"] != "screening_checks_passed" for _, summary in cases):
            raise ValueError("all three cases must pass the numerical screening checks")
        cases.sort(key=lambda case: case[1]["mesh_quality"]["equivalent_cell_size_m"])
        meshes = [summary["mesh_quality"] for _, summary in cases]
        sizes = [mesh["equivalent_cell_size_m"] for mesh in meshes]
        if not all(map(isfinite, sizes)) or not 0 < sizes[0] < sizes[1] < sizes[2]:
            raise ValueError("grid study requires three distinct positive cell sizes")
        volume = meshes[0]["total_volume_m3"]
        if volume <= 0 or any(
            not isclose(mesh["total_volume_m3"], volume, rel_tol=1e-6) for mesh in meshes
        ):
            raise ValueError("grid study requires the same computational domain volume")

        forces = [summary["force_n"]["along_wind"] for _, summary in cases]
        moments = [summary["base_moment_nm"]["overturning_resultant"] for _, summary in cases]
        return {
            "cases_fine_to_coarse": [
                {"case": str(directory), "cells": summary["mesh_cells"], "cell_size_m": size}
                for (directory, summary), size in zip(cases, sizes, strict=True)
            ],
            "refinement_ratios": {
                "medium_over_fine": sizes[1] / sizes[0],
                "coarse_over_medium": sizes[2] / sizes[1],
            },
            "along_wind_force_n": estimate_grid_uncertainty(sizes, forces),
            "overturning_moment_nm": estimate_grid_uncertainty(sizes, moments),
        }
    except (KeyError, TypeError) as error:
        raise ValueError(
            "grid study needs complete mesh-quality reports; regenerate them with windforma report"
        ) from error
