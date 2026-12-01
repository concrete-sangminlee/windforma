"""Measure wall-area coverage for user-specified y+ ranges."""

from hashlib import sha256
from math import fsum, hypot, isfinite
from pathlib import Path

from .config import Job
from .stl_mesh_report import read_boundary_inventory
from .stl_pressure import polygon_area_center
from .stl_provenance import verify_stl_inputs
from .surface import polydata, surface_field


def yplus_coverage(values: list[float], areas: list[float], low: float, high: float) -> dict:
    if not all(map(isfinite, (low, high))) or not 0 <= low < high:
        raise ValueError("y+ bounds must be finite, nonnegative, and increasing")
    if (not values or any(not isfinite(v) or v < 0 for v in values)
            or any(not isfinite(area) or area <= 0 for area in areas)):
        raise ValueError("wall y+ audit requires finite nonnegative values and positive areas")
    paired = list(zip(values, areas, strict=True))
    total = fsum(areas)
    below = fsum(area for value, area in paired if value < low)
    above = fsum(area for value, area in paired if value > high)
    within = fsum(area for value, area in paired if low <= value <= high)
    return {
        "wall_area_m2": total,
        "area_weighted_y_plus": fsum(value * (area / total) for value, area in paired),
        "wall_area_percent": {"below": 100 * below / total, "within": 100 * within / total,
                              "above": 100 * above / total},
    }


def audit_stl_yplus(case: Path, low: float, high: float, surface: Path | None = None) -> dict:
    job = Job.read_case(case)
    verify_stl_inputs(case)
    if not (case / "stl-mesh.json").is_file():
        raise ValueError("y+ audit requires an imported-building case")
    if surface is None:
        paths = list((case / "VTK").rglob("building.vtp"))
        if len(paths) != 1:
            raise ValueError("expected one building pressure/yPlus VTP")
        surface = paths[0]
    if surface.name != "building.vtp":
        raise ValueError("y+ audit requires a building.vtp patch")
    piece, faces = polydata(surface, job.solver.iterations)
    expected = read_boundary_inventory(case / "constant/polyMesh/boundary").get("building", {}).get("faces")
    if len(faces) != expected:
        raise ValueError("VTK building face count differs from the audited wall")
    values = surface_field(piece, "yPlus", len(faces), 1, surface)
    coverage = yplus_coverage(values, [hypot(*polygon_area_center(face)[0]) for face in faces], low, high)
    return {
        "schema_version": 1, "kind": "stl_wall_y_plus", "face_count": len(faces),
        "minimum_y_plus": low, "maximum_y_plus": high, "surface_sha256": sha256(surface.read_bytes()).hexdigest(),
        **coverage,
    }
