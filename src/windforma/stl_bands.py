"""Allocate the imported building's pressure loads to vertical bands."""

from math import fsum, hypot, isfinite
from pathlib import Path

from .config import Job
from .stl_pressure import (
    building_pressure_geometry, cross, polygon_area_center, polygon_triangles, triangle_area_center,
)


def clip_z(points, plane: float, keep_above: bool) -> list:
    if not points:
        return []
    result = []
    for first, second in zip(points[-1:] + points[:-1], points, strict=True):
        a = first[2] >= plane if keep_above else first[2] <= plane
        b = second[2] >= plane if keep_above else second[2] <= plane
        if a != b:
            t = (plane - first[2]) / (second[2] - first[2])
            result.append((
                first[0] + t * (second[0] - first[0]),
                first[1] + t * (second[1] - first[1]),
                plane,
            ))
        if b:
            result.append(second)
    return result


def band_contributions(points, pressure: float, edges: list[float]) -> list[list]:
    normal, _ = polygon_area_center(points)
    magnitude = hypot(*normal)
    direction = tuple(value / magnitude for value in normal)
    bands = [[] for _ in edges[1:]]
    for triangle in polygon_triangles(points):
        lo = min(vertex[2] for vertex in triangle)
        hi = max(vertex[2] for vertex in triangle)
        for i, (lower, upper) in enumerate(zip(edges, edges[1:])):
            if hi < lower or lo > upper:
                continue
            if lo == hi == upper and i < len(bands) - 1:
                continue
            clipped = clip_z(clip_z(list(triangle), lower, True), upper, False)
            if len(clipped) < 3:
                continue
            for piece in polygon_triangles(clipped):
                vector, center = triangle_area_center(piece)
                weight = fsum(a * b for a, b in zip(vector, direction, strict=True))
                force = tuple(pressure * weight * value for value in direction)
                bands[i].append((*force, *cross(center, force)))
    return bands


def stl_bands(case: Path, edges: list[float]) -> dict:
    job = Job.read_case(case)
    if (len(edges) < 2 or not all(map(isfinite, edges))
            or any(a >= b for a, b in zip(edges, edges[1:]))):
        raise ValueError("band boundaries must be finite and strictly increasing")
    faces, values = building_pressure_geometry(case, job)
    low, high = wall_elevations(faces)
    if edges[0] > low or edges[-1] < high:
        raise ValueError(f"band boundaries must cover the mesh wall elevations [{low:g}, {high:g}] m")
    return {"schema_version": 1, "wall_elevation_range_m": (low, high),
            "bands": pressure_bands_for_faces(faces, values, job.wind.air_density_kg_m3, edges)}


def wall_elevations(faces: list) -> tuple[float, float]:
    elevations = [point[2] for face in faces for point in face]
    return min(elevations), max(elevations)


def pressure_bands_for_faces(faces: list, values: list[float], density: float, edges: list[float]) -> list[dict]:
    totals = [[[] for _ in range(6)] for _ in edges[1:]]
    for face, pressure in zip(faces, values, strict=True):
        loads = band_contributions(face, pressure * density, edges)
        for band, contributions in zip(totals, loads, strict=True):
            for row in contributions:
                for axis, value in zip(band, row, strict=True):
                    axis.append(value)
    records = []
    for start, end, loads in zip(edges[:-1], edges[1:], totals, strict=True):
        result = tuple(map(fsum, loads))
        records.append({"z_min_m": start, "z_max_m": end, "pressure_force_xyz_n": result[:3],
                        "pressure_base_moment_xyz_nm": result[3:]})
    return records
