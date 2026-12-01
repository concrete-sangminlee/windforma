"""Form pressure resultants about structural sections of an imported building."""

from math import fsum, inf, isfinite, nextafter
from pathlib import Path

from .config import Job
from .stl_bands import pressure_bands_for_faces, wall_elevations
from .stl_pressure import building_pressure_geometry, cross
from .stl_summary import read_stl_summary


def stl_section_loads(case: Path, elevations: list[float], reference_xy: tuple[float, float] = (0, 0)) -> dict:
    if not elevations or not all(map(isfinite, elevations)) or len(elevations) != len(set(elevations)):
        raise ValueError("section elevations must be distinct and finite")
    if len(reference_xy) != 2 or not all(map(isfinite, reference_xy)):
        raise ValueError("section moment reference requires finite x and y coordinates")
    job = Job.read_case(case)
    report, digest = read_stl_summary(case, job)
    faces, pressures = building_pressure_geometry(case, job)
    bottom, top = wall_elevations(faces)
    edges = sorted({bottom, top, *elevations})
    # Give a horizontal face at the topmost cut a band on the upper side.
    if edges[-1] == top and top in elevations:
        edges.append(nextafter(top, inf))
    bands = pressure_bands_for_faces(faces, pressures, job.wind.air_density_kg_m3, edges)

    sections = []
    for elevation in sorted(elevations):
        above = [row for row in bands if row["z_min_m"] >= elevation]
        force = tuple(fsum(row["pressure_force_xyz_n"][axis] for row in above) for axis in range(3))
        base_moment = tuple(fsum(row["pressure_base_moment_xyz_nm"][axis] for row in above) for axis in range(3))
        reference = (*reference_xy, elevation)
        translated = tuple(value - offset for value, offset in zip(base_moment, cross(reference, force), strict=True))
        sections.append({"elevation_m": elevation, "moment_reference_xyz_m": reference,
                         "pressure_force_xyz_n": force, "pressure_moment_xyz_nm": translated})
    return {
        "schema_version": 1, "kind": "stl_section_pressure_loads", "wall_elevation_range_m": (bottom, top),
        "source_summary_sha256": digest, "wind_from_deg": job.wind.from_deg,
        "screening_status": report["quality"]["status"], "sections": sections,
    }
