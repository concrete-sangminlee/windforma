"""Form pressure resultants about structural sections of an imported building."""

from math import fsum, hypot, inf, isfinite, nextafter
from pathlib import Path

from .config import Job
from .directional_envelope import angular_coverage, range_with_angles
from .stl_bands import pressure_bands_for_faces, wall_elevations
from .stl_directional import stl_study_cases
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
        "canonical_sha256": report["mesh"]["canonical_sha256"], "openfoam_build": report["run"]["openfoam_build"],
        "screening_status": report["quality"]["status"], "sections": sections,
    }


def section_components(section: dict) -> dict:
    fx, fy, fz = section["pressure_force_xyz_n"]
    mx, my, mz = section["pressure_moment_xyz_nm"]
    return {"force_x_n": fx, "force_y_n": fy, "force_z_n": fz, "horizontal_force_n": hypot(fx, fy),
            "moment_x_nm": mx, "moment_y_nm": my, "torsion_nm": mz, "overturning_moment_nm": hypot(mx, my)}


def stl_section_envelope(directory: Path, elevations: list[float], reference_xy: tuple[float, float] = (0, 0),
                         maximum_gap_deg: float | None = None) -> dict:
    studies = stl_study_cases(directory)
    coverage = angular_coverage([{"wind_from_deg": job.wind.from_deg} for _, job in studies], maximum_gap_deg)
    results = [stl_section_loads(case, elevations, reference_xy) for case, _ in studies]
    if len({(data["canonical_sha256"], data["openfoam_build"]) for data in results}) != 1:
        raise ValueError("section envelopes require matching normalized surfaces and OpenFOAM builds")
    directions = [{"case": case.name, "wind_from_deg": report["wind_from_deg"],
                   "screening_status": report["screening_status"], "source_summary_sha256": report["source_summary_sha256"]}
                  for (case, _), report in zip(studies, results, strict=True)]
    sections = []
    for row in zip(*(result["sections"] for result in results), strict=True):
        samples = [{"wind_from_deg": source["wind_from_deg"], **section_components(section)}
                   for source, section in zip(directions, row, strict=True)]
        fields = section_components(row[0])
        sections.append({
            "elevation_m": row[0]["elevation_m"], "moment_reference_xyz_m": row[0]["moment_reference_xyz_m"],
            "samples": samples, "envelope": {
                field: range_with_angles([(sample["wind_from_deg"], sample[field]) for sample in samples], field)
                for field in fields
            },
        })
    return {
        "schema_version": 1, "kind": "stl_section_pressure_envelope",
        "canonical_sha256": results[0]["canonical_sha256"], "openfoam_build": results[0]["openfoam_build"],
        "directions": directions, "sections": sections, "angular_coverage": coverage,
        "screening_pass_count": sum(row["screening_status"] == "screening_checks_passed" for row in directions),
    }
