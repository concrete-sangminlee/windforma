"""Report outer mesh bounds and projected inlet blockage for a box case."""

from math import isfinite
import re

from .config import Job


BOUNDING_BOX = re.compile(r"Overall domain bounding box[ \t]+\(([^)]+)\)[ \t]+\(([^)]+)\)")


def domain_bounds(log: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
    match = BOUNDING_BOX.search(log)
    if match is None:
        raise ValueError("checkMesh output is missing the domain bounding box")
    lower, upper = (tuple(map(float, coords.split())) for coords in match.groups())
    if (len(lower) != 3 or len(upper) != 3 or not all(map(isfinite, (*lower, *upper)))
            or any(end <= start for start, end in zip(lower, upper, strict=True))):
        raise ValueError("checkMesh contains invalid domain bounds")

    return lower, upper


def domain_diagnostics(log: str, job: Job, frontal_area: float) -> dict:
    lower, upper = domain_bounds(log)
    width, depth, height = (end - start for start, end in zip(lower, upper, strict=True))
    dx, dy = job.wind.direction
    inlet_area = height * (abs(dx) * depth + abs(dy) * width)
    half_x, half_y = job.building.width_m / 2, job.building.depth_m / 2
    clearance = {
        "west": -half_x - lower[0], "east": upper[0] - half_x,
        "south": -half_y - lower[1], "north": upper[1] - half_y,
        "above_roof": upper[2] - job.building.height_m,
    }
    if min(clearance.values()) <= 0 or not 0 < frontal_area < inlet_area:
        raise ValueError("building dimensions are inconsistent with the mesh bounding box")
    return {
        "bounds_min_xyz_m": lower,
        "bounds_max_xyz_m": upper,
        "clearance_m": clearance,
        "projected_inlet_area_m2": inlet_area,
        "projected_inlet_blockage_percent": 100 * frontal_area / inlet_area,
    }
