"""Compare exported inlet face fields with the prescribed neutral ABL."""

from math import dist, fsum, sqrt
from pathlib import Path

from .abl_profile import inlet_sample
from .config import Job
from .surface import rectangular_surface, surface_field


def audit_inlet(case: Path, surface: Path, job: Job | None = None) -> dict:
    if job is None:
        job = Job.read_case(case)
    if surface.name != "inlet.vtp":
        raise ValueError("inlet audit requires an exported inlet.vtp patch")
    piece, geometry = rectangular_surface(surface, job.solver.iterations)
    count = len(geometry)
    velocity = surface_field(piece, "U", count, 3, surface)
    k = surface_field(piece, "k", count, 1, surface)
    epsilon = surface_field(piece, "epsilon", count, 1, surface)
    errors = {"velocity_xyz_m_s": [], "k_m2_s2": [], "epsilon_m2_s3": []}
    areas = []
    for i, (center, _, area) in enumerate(geometry):
        predicted = inlet_sample(job.wind, center[2])
        areas.append(area)
        errors["velocity_xyz_m_s"].append(dist(velocity[3 * i:3 * i + 3], predicted["velocity_xyz_m_s"]))
        errors["k_m2_s2"].append(abs(k[i] - predicted["k_m2_s2"]))
        errors["epsilon_m2_s3"].append(abs(epsilon[i] - predicted["epsilon_m2_s3"]))

    total = fsum(areas)
    return {
        "case": str(case), "surface": str(surface), "iteration": job.solver.iterations,
        "face_count": count, "face_area_m2": total,
        "errors": {
            field: {"max_absolute": max(deltas),
                    "area_weighted_rmse": sqrt(fsum(area / total * delta**2
                                               for area, delta in zip(areas, deltas, strict=True)))}
            for field, deltas in errors.items()
        },
    }

def case_inlet_audit(case: Path, job: Job) -> dict | None:
    folder = case / "ABL-VTK"
    if not folder.exists():
        return None
    surfaces = list(folder.rglob("inlet.vtp"))
    if len(surfaces) != 1:
        raise ValueError(f"expected a single inlet VTP under {folder}")
    result = audit_inlet(case, surfaces[0], job)
    result.pop("case")
    result["surface"] = surfaces[0].relative_to(case).as_posix()
    return result
