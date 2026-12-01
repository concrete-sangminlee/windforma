"""Integrate facade pressure over user-defined vertical bands."""

from math import fsum, isfinite
from pathlib import Path

from .config import Job
from .mesh import FACADES
from .results import pressure_cells, pressure_resultant


def clip_face(face, z_bounds, lower, upper):
    low, high = z_bounds
    start, end = max(low, lower), min(high, upper)
    if end <= start:
        return None
    return face._replace(
        z_m=(start + end) / 2,
        area_m2=face.area_m2 * (end - start) / (high - low),
    )


def pressure_bands(directory: Path, edges: list[float]) -> dict:
    job = Job.read_case(directory)
    height = job.building.height_m
    if (len(edges) < 2 or not all(map(isfinite, edges))
            or edges[0] != 0 or edges[-1] != height
            or any(left >= right for left, right in zip(edges, edges[1:]))):
        raise ValueError(f"band boundaries must increase strictly from 0 to {height:g} m")

    bands = [(low, high, []) for low, high in zip(edges, edges[1:])]
    for name in FACADES:
        if name == "roof":
            continue
        (path,) = (directory / "VTK").rglob(f"{name}.vtp")
        for face, bounds in pressure_cells(
            path, job.solver.iterations, job.wind.air_density_kg_m3, job.wind.dynamic_pressure_pa,
        ):
            for low, high, faces in bands:
                clipped = clip_face(face, bounds[2], low, high)
                if clipped is not None:
                    faces.append(clipped)

    report = []
    for low, high, faces in bands:
        if not faces:
            raise ValueError(f"no facade faces in band {low:g}–{high:g} m")
        force, moment = pressure_resultant(faces)
        report.append({
            "z_min_m": low,
            "z_max_m": high,
            "facade_area_m2": fsum(face.area_m2 for face in faces),
            "pressure_force_xyz_n": force,
            "pressure_base_moment_xyz_nm": moment,
        })
    return {"case": str(directory), "iteration": job.solver.iterations, "bands": report}
