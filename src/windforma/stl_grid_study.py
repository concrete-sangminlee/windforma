"""Check a matched imported-building grid family and estimate load sensitivity."""

from dataclasses import replace
import json
from math import isclose, isfinite
from pathlib import Path

from .config import Job
from .stl_context import context_refinement_level
from .grid_study import estimate_grid_uncertainty
from .stl_solver import summarize_stl


MESH_CONTROLS = ("refinement_level", "wake_refinement", "wall_layers", "near_wall_refinement", "context")


def stl_grid_cases(directories: list[Path]) -> list[tuple[Path, Job, dict]]:
    if len(directories) != 3 or len(set(directories)) != 3:
        raise ValueError("imported grid study needs three distinct cases")
    jobs = [Job.read_case(directory) for directory in directories]
    base = jobs[0]
    if any(replace(job, solver=replace(job.solver, cells_per_height=base.solver.cells_per_height)) != base
           for job in jobs[1:]):
        raise ValueError("imported grid cases must share every case setting except cells_per_height")
    levels = [job.solver.cells_per_height for job in jobs]
    if len(set(levels)) != 3:
        raise ValueError("imported grid study needs three distinct background resolutions")

    meshes = [json.loads((case / "stl-mesh.json").read_bytes()) for case in directories]
    if any(not isinstance(mesh, dict) for mesh in meshes):
        raise ValueError("grid study requires an imported mesh manifest for each case")
    if any(any(mesh.get(key) != meshes[0].get(key) for key in MESH_CONTROLS) for mesh in meshes[1:]):
        raise ValueError("imported grid cases must share all surface, wake and wall refinement settings")
    if len({context_refinement_level(mesh) for mesh in meshes}) != 1:
        raise ValueError("imported grid cases must share the surroundings refinement level")

    cases = [(case, job, summarize_stl(case)) for case, job in zip(directories, jobs, strict=True)]
    if any(report["quality"]["status"] != "screening_checks_passed" for _, _, report in cases):
        raise ValueError("all three imported grid cases must pass numerical screening")
    if len({report["mesh"]["canonical_sha256"] for _, _, report in cases}) != 1:
        raise ValueError("imported grid cases must use the same normalized STL")
    if len({report["run"]["openfoam_build"] for _, _, report in cases}) != 1:
        raise ValueError("imported grid cases must use the same OpenFOAM build")
    domain = cases[0][2]["mesh"]["domain_volume_m3"]
    if any(not isclose(report["mesh"]["domain_volume_m3"], domain, rel_tol=1e-6) for _, _, report in cases[1:]):
        raise ValueError("imported grid cases must have the same checked domain volume")

    cases.sort(key=lambda item: item[1].solver.cells_per_height, reverse=True)
    sizes = [report["mesh"]["mesh_quality"]["equivalent_cell_size_m"] for _, _, report in cases]
    if not all(map(isfinite, sizes)) or not 0 < sizes[0] < sizes[1] < sizes[2]:
        raise ValueError("measured cell sizes must decrease as background resolution increases")
    return cases


def stl_grid_study(directories: list[Path]) -> dict:
    cases = stl_grid_cases(directories)
    details = []
    for case, job, report in cases:
        mesh = report["mesh"]
        details.append({
            "case": str(case), "cells_per_height": job.solver.cells_per_height,
            "cells": mesh["mesh_quality"]["cells"], "cell_size_m": mesh["mesh_quality"]["equivalent_cell_size_m"],
            "building_wall_faces": mesh["patches"]["building"]["faces"],
            "removed_volume_error_percent": mesh["removed_volume_error_percent"],
            "execution_input_status": report["execution_inputs"]["status"],
        })
    sizes = [row["cell_size_m"] for row in details]
    quantities = {
        "along_wind_force_n": [report["force_n"]["along_wind"] for _, _, report in cases],
        "cross_wind_force_n": [report["force_n"]["cross_wind_left"] for _, _, report in cases],
        "overturning_moment_nm": [report["base_moment_nm"]["overturning_resultant"] for _, _, report in cases],
        "base_torsion_nm": [report["base_moment_nm"]["torsion_z"] for _, _, report in cases],
    }
    first = cases[0][2]
    return {
        "schema_version": 1, "kind": "stl_grid_study",
        "canonical_sha256": first["mesh"]["canonical_sha256"], "openfoam_build": first["run"]["openfoam_build"],
        "cases_fine_to_coarse": details,
        "refinement_ratios": {"medium_over_fine": sizes[1] / sizes[0], "coarse_over_medium": sizes[2] / sizes[1]},
        "quantities": {key: estimate_grid_uncertainty(sizes, values) for key, values in quantities.items()},
    }
