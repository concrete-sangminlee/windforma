"""Integrate pressure on the exported polygons of an imported building wall."""

import csv
from hashlib import file_digest
from math import fsum, hypot, isfinite
from pathlib import Path

from .config import Job
from .results import PRESSURE_INTEGRATION_LIMIT, read_loads
from .surface import polydata, surface_field
from .stl_mesh_report import read_boundary_inventory


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def polygon_triangles(points):
    reference = tuple(fsum(axis) / len(points) for axis in zip(*points, strict=True))
    for a, b in zip(points, points[1:] + points[:1], strict=True):
        yield reference, a, b


def triangle_area_center(points) -> tuple:
    a, b, c = points
    u = tuple(end - start for start, end in zip(a, b, strict=True))
    v = tuple(end - start for start, end in zip(a, c, strict=True))
    normal = tuple(value / 2 for value in cross(u, v))
    center = tuple(fsum(axis) / 3 for axis in zip(a, b, c, strict=True))
    return normal, center


def polygon_area_center(points) -> tuple:
    triangles = [triangle_area_center(triangle) for triangle in polygon_triangles(points)]
    vector = tuple(fsum(normal[axis] for normal, _ in triangles) for axis in range(3))
    area = hypot(*vector)
    if area <= 0 or not isfinite(area):
        raise ValueError("invalid area for imported STL fluid face")
    direction = tuple(value / area for value in vector)
    weights = [fsum(a * b for a, b in zip(normal, direction, strict=True)) for normal, _ in triangles]
    center = tuple(fsum(weight / area * midpoint[axis]
                        for weight, (_, midpoint) in zip(weights, triangles, strict=True)) for axis in range(3))
    return vector, center


def building_pressure_geometry(case: Path, job: Job) -> tuple:
    return pressure_geometry(case, job, "building")


def pressure_geometry(case: Path, job: Job, patch: str) -> tuple:
    paths = list((case / "VTK").rglob(f"{patch}.vtp"))
    if not (case / "stl-mesh.json").is_file() or len(paths) != 1:
        raise ValueError(f"pressure integration requires the final {patch} VTP from an imported STL solve")
    path = paths[0]
    piece, faces = polydata(path, job.solver.iterations)
    patches = read_boundary_inventory(case / "constant/polyMesh/boundary")
    if len(faces) != patches.get(patch, {}).get("faces"):
        raise ValueError(f"VTK {patch} face count differs from the OpenFOAM patch")
    return faces, surface_field(piece, "p", len(faces), 1, path)


def audit_stl_pressure(case: Path, patch: str = "building") -> dict:
    if patch not in ("building", "context"):
        raise ValueError("pressure audit patch must be building or context")
    job = Job.read_case(case)
    faces, values = pressure_geometry(case, job, patch)
    reference_pressure = job.wind.dynamic_pressure_pa
    loads = case / "postProcessing" / f"{patch}Loads" / "0"
    reference_f = read_loads(loads / "force.dat", job.solver.iterations)[-1][4:7]
    reference_m = read_loads(loads / "moment.dat", job.solver.iterations)[-1][4:7]
    records, forces, moments = [], [], []
    for i, (face, value) in enumerate(zip(faces, values, strict=True)):
        vector, center = polygon_area_center(face)
        p_pa = job.wind.air_density_kg_m3 * value
        force = tuple(p_pa * component for component in vector)
        moment = cross(center, force)
        records.append((i, *center, *vector, p_pa, p_pa / reference_pressure, *force, *moment))
        forces.append(force)
        moments.append(moment)
    force = tuple(map(fsum, zip(*forces, strict=True)))
    moment = tuple(map(fsum, zip(*moments, strict=True)))
    dx, dy = job.wind.direction
    building = job.building
    projected_area = building.height_m * (abs(dx) * building.depth_m + abs(dy) * building.width_m)
    scale = projected_area * reference_pressure
    force_error = max(abs(a - b) for a, b in zip(force, reference_f, strict=True)) / scale
    moment_error = max(abs(a - b) for a, b in zip(moment, reference_m, strict=True)) / (scale * building.height_m)
    table = case / f"{patch}_pressure.csv"
    with table.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "face_index", "x_m", "y_m", "z_m", "area_x_m2", "area_y_m2", "area_z_m2",
            "pressure_pa", "cp", "force_x_n", "force_y_n", "force_z_n",
            "moment_x_nm", "moment_y_nm", "moment_z_nm",
        ])
        writer.writerows(records)
    with table.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    return {
        "schema_version": 1, "patch": patch, "face_count": len(faces), "table": table.name, "table_sha256": digest,
        "integrated_pressure_force_xyz_n": force, "integrated_pressure_moment_xyz_nm": moment,
        "openfoam_pressure_force_xyz_n": reference_f, "openfoam_pressure_moment_xyz_nm": reference_m,
        "force_coefficient_error": force_error, "moment_coefficient_error": moment_error,
        "matches_openfoam_loads": max(force_error, moment_error) <= PRESSURE_INTEGRATION_LIMIT,
    }
