"""Compare pressure-tap samples across a matched imported grid study."""

from hashlib import sha256
from pathlib import Path

from .grid_study import estimate_grid_uncertainty
from .pressure_taps import parse_taps
from .stl_grid_study import stl_grid_cases
from .stl_taps import sample_stl_coordinates


def stl_pressure_grid(directories: list[Path], tap_path: Path, max_distance_m: float) -> dict:
    raw = tap_path.read_bytes()
    taps, _ = parse_taps(raw.decode("utf-8-sig"), facade_required=False)
    cases = stl_grid_cases(directories)
    grid_sizes = [report["mesh"]["mesh_quality"]["equivalent_cell_size_m"] for _, _, report in cases]
    mapped = [sample_stl_coordinates(case, taps, max_distance_m)["samples"] for case, _, _ in cases]
    rows = []
    for (identifier, _, point), *samples in zip(taps, *mapped, strict=True):
        details = []
        for (case, job, _), sample in zip(cases, samples, strict=True):
            details.append({
                "case": str(case), "cells_per_height": job.solver.cells_per_height,
                "cp": sample["cp"], "wall_face_index": sample["wall_face_index"],
                "wall_distance_m": sample["wall_distance_m"], "wall_xyz_m": sample["wall_xyz_m"],
            })
        rows.append({
            "id": identifier, "xyz_m": point, "samples_fine_to_coarse": details,
            "cp_sensitivity": estimate_grid_uncertainty(grid_sizes, [row["cp"] for row in details]),
        })
    _, job, first = cases[0]
    return {
        "schema_version": 1, "kind": "stl_pressure_grid_study",
        "canonical_sha256": first["mesh"]["canonical_sha256"], "openfoam_build": first["run"]["openfoam_build"],
        "wind_from_deg": job.wind.from_deg, "taps_sha256": sha256(raw).hexdigest(),
        "max_distance_m": max_distance_m, "cell_sizes_fine_to_coarse_m": grid_sizes, "taps": rows,
    }
