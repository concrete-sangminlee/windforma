"""Convert OpenFOAM force histories and ASCII VTP face pressures to SI reports."""

import csv
from dataclasses import asdict
import json
from math import fsum, hypot, isfinite
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree

from .config import Job
from .domain_diagnostics import domain_diagnostics
from .history import (
    FIELDS, RESIDUAL, continuity_history, iteration_sections, residual_history, write_history,
)
from .mesh import FACADE_NORMALS, FACADES
from .mesh_quality import read_mesh_quality
from .provenance import case_checksums, observe_run
from .wall_resolution import wall_resolution


RESIDUAL_LIMIT = 1e-4
LOAD_WINDOW = 20
LOAD_VARIATION_LIMIT = 0.01
PRESSURE_INTEGRATION_LIMIT = 1e-4


class PressureFace(NamedTuple):
    facade: str
    face_index: int
    x_m: float
    y_m: float
    z_m: float
    area_m2: float
    pressure_pa: float
    cp: float


def read_loads(path: Path, iterations: int) -> list[tuple[float, ...]]:
    rows = []
    for line in path.read_text(encoding="ascii").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            values = tuple(map(float, line.split()))
            if len(values) != 10 or not all(map(isfinite, values)):
                raise ValueError(f"invalid load row in {path}")
            rows.append(values)
    if [row[0] for row in rows] != list(range(1, iterations + 1)):
        raise ValueError(f"incomplete or inconsistent load history in {path}")
    return rows


def ascii_values(parent, path, convert, source):
    item = parent.find(path)
    if item is None or item.get("format") != "ascii" or not item.text:
        raise ValueError(f"missing ASCII array {path} in {source}")
    return [convert(value) for value in item.text.split()]


def rectangular_surface(path: Path, iteration: int):
    """Read a VTK polydata patch with axis-aligned rectangular cells."""
    surface = ElementTree.parse(path)
    time, = ascii_values(surface, "./PolyData/FieldData/DataArray[@Name='TimeValue']", float, path)
    if time != iteration:
        raise ValueError(f"unexpected solver iteration in {path}")

    piece = surface.find("./PolyData/Piece")
    if piece is None:
        raise ValueError(f"missing surface geometry in {path}")
    xyz = ascii_values(piece, "./Points/DataArray", float, path)
    points = list(zip(xyz[0::3], xyz[1::3], xyz[2::3], strict=True))
    indices = ascii_values(piece, "./Polys/DataArray[@Name='connectivity']", int, path)
    offsets = ascii_values(piece, "./Polys/DataArray[@Name='offsets']", int, path)

    if (len(points) != int(piece.get("NumberOfPoints", "-1"))
            or not offsets or len(offsets) != int(piece.get("NumberOfPolys", "-1"))
            or offsets != list(range(4, len(indices) + 1, 4)) or offsets[-1] != len(indices)
            or not all(0 <= index < len(points) for index in indices)
            or not all(map(isfinite, xyz))):
        raise ValueError(f"inconsistent rectangular surface data in {path}")

    geometry = []
    for i in range(len(offsets)):
        corners = [points[index] for index in indices[4 * i:4 * i + 4]]
        coords = list(zip(*corners))
        center = tuple(sum(axis) / 4 for axis in coords)
        bounds = tuple((min(axis), max(axis)) for axis in coords)
        spans = sorted(high - low for low, high in bounds)
        area = spans[1] * spans[2]
        if spans[0] != 0 or not isfinite(area) or area <= 0:
            raise ValueError(f"nonrectangular or degenerate face in {path}")
        geometry.append((center, bounds, area))
    return piece, geometry


def surface_field(piece, name: str, count: int, components: int, path: Path) -> list[float]:
    values = ascii_values(piece, f"./CellData/DataArray[@Name='{name}']", float, path)
    if len(values) != count * components or not all(map(isfinite, values)):
        raise ValueError(f"invalid {name} cell data in {path}")
    return values


def pressure_cells(path: Path, iteration: int, density: float, q_ref: float):
    """Yield each surface sample together with its axis-aligned bounds."""
    piece, geometry = rectangular_surface(path, iteration)
    values = surface_field(piece, "p", len(geometry), 1, path)
    for i, ((center, bounds, area), value) in enumerate(zip(geometry, values, strict=True)):
        pressure_pa = density * value
        face = PressureFace(path.stem, i, *center, area, pressure_pa, pressure_pa / q_ref)
        yield face, bounds


def pressures(path: Path, iteration: int, density: float, q_ref: float):
    for face, _ in pressure_cells(path, iteration, density, q_ref):
        yield face


def screening(log: str, forces, moments, force_scale: float, moment_scale: float):
    last_iteration = log.rsplit("\nTime = ", 1)[-1]
    residuals = {name: float(value) for name, value in RESIDUAL.findall(last_iteration)}
    expected = set(FIELDS)
    if set(residuals) != expected or not all(map(isfinite, residuals.values())):
        raise ValueError("final SIMPLE iteration is missing finite residuals")
    window = min(len(forces), LOAD_WINDOW)

    def normalized_range(history, scale):
        return [
            (max(column) - min(column)) / scale
            for column in zip(*(row[1:4] for row in history[-window:]))
        ]

    force_range = normalized_range(forces, force_scale)
    moment_range = normalized_range(moments, moment_scale)
    residuals_ok = max(residuals.values()) <= RESIDUAL_LIMIT
    loads_ok = (window == LOAD_WINDOW and
                max(*force_range, *moment_range) <= LOAD_VARIATION_LIMIT)
    return {
        "status": "screening_checks_passed" if residuals_ok and loads_ok else "review_required",
        "last_initial_residuals": residuals,
        "residual_limit": RESIDUAL_LIMIT,
        "load_window_samples": window,
        "required_load_window_samples": LOAD_WINDOW,
        "relative_load_variation_limit": LOAD_VARIATION_LIMIT,
        "force_coefficient_ranges_xyz": force_range,
        "moment_coefficient_ranges_xyz": moment_range,
    }


def pressure_resultant(rows) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Integrate traction over faces and take moments about the building base."""
    contributions = []
    for facade, _, x, y, z, area, pressure_pa, _ in rows:
        fx, fy, fz = (-pressure_pa * area * normal for normal in FACADE_NORMALS[facade])
        contributions.append((fx, fy, fz, y * fz - z * fy, z * fx - x * fz, x * fy - y * fx))
    totals = tuple(map(fsum, zip(*contributions, strict=True)))
    return totals[:3], totals[3:]


def reconcile_pressures(rows, force, moment, force_scale, moment_scale):
    pressure_force, pressure_moment = pressure_resultant(rows)
    export_force_error = max(abs(a - b) for a, b in zip(pressure_force, force, strict=True)) / force_scale
    export_moment_error = max(abs(a - b) for a, b in zip(pressure_moment, moment, strict=True)) / moment_scale
    if max(export_force_error, export_moment_error) > PRESSURE_INTEGRATION_LIMIT:
        raise ValueError("surface pressure integral does not match the OpenFOAM pressure loads")
    return {
        "force_coefficient_error": export_force_error,
        "moment_coefficient_error": export_moment_error,
        "coefficient_error_limit": PRESSURE_INTEGRATION_LIMIT,
    }


def summarize(job: Job, directory: Path, expected_cells: int | None = None) -> dict:
    w, b, s = job.wind, job.building, job.solver
    check_mesh = (directory / "log.checkMesh").read_text(encoding="utf-8")
    mesh = read_mesh_quality(check_mesh, expected_cells)
    loads = directory / "postProcessing/buildingLoads/0"
    forces = read_loads(loads / "force.dat", s.iterations)
    moments = read_loads(loads / "moment.dat", s.iterations)

    q_ref = w.dynamic_pressure_pa
    dx, dy = w.direction
    projected_area = b.height_m * (abs(dx) * b.depth_m + abs(dy) * b.width_m)
    force_scale = q_ref * projected_area
    moment_scale = force_scale * b.height_m
    fx, fy, fz = forces[-1][1:4]
    along, cross = fx * dx + fy * dy, -fx * dy + fy * dx
    mx, my, mz = moments[-1][1:4]
    log = (directory / "log.simpleFoam").read_text(encoding="utf-8")
    export_log = (directory / "log.foamToVTK").read_text(encoding="utf-8")
    observed = observe_run(log, (check_mesh, export_log), s.ranks)
    sections = iteration_sections(log, s.iterations)
    residuals = residual_history(sections)
    continuity = continuity_history(sections)
    quality = screening(log, forces, moments, force_scale, moment_scale)
    quality["last_continuity_errors"] = continuity[-1]._asdict()

    face_rows = []
    facade_stats = {}
    for name in FACADES:
        (path,) = (directory / "VTK").rglob(f"{name}.vtp")
        rows = list(pressures(path, s.iterations, w.air_density_kg_m3, q_ref))
        area = fsum(row.area_m2 for row in rows)
        patch_force, patch_moment = pressure_resultant(rows)
        facade_stats[name] = {
            "face_count": len(rows),
            "area_m2": area,
            "cp_min": min(row.cp for row in rows),
            "cp_max": max(row.cp for row in rows),
            "cp_area_weighted": fsum(row.area_m2 * row.cp for row in rows) / area,
            "pressure_force_xyz_n": patch_force,
            "pressure_base_moment_xyz_nm": patch_moment,
        }
        face_rows.extend(rows)

    pressure_check = reconcile_pressures(
        face_rows, forces[-1][4:7], moments[-1][4:7], force_scale, moment_scale
    )
    y_plus = wall_resolution(directory, s.iterations)
    report = {
        "schema_version": 1,
        "analysis": "steady_incompressible_rans_k_epsilon",
        "solver_iteration": s.iterations,
        "mpi_ranks": s.ranks,
        "mesh_cells": mesh.cells,
        "mesh_quality": asdict(mesh),
        "domain": domain_diagnostics(check_mesh, job, projected_area),
        "provenance": {
            **observed,
            "case_file_sha256_at_report_time": case_checksums(directory),
        },
        "wind_from_deg": w.from_deg,
        "wind_towards_xy": w.direction,
        "reference_dynamic_pressure_pa": q_ref,
        "projected_frontal_area_m2": projected_area,
        "force_n": {
            "xyz": (fx, fy, fz), "along_wind": along, "cross_wind_left": cross,
            "pressure_xyz": forces[-1][4:7], "viscous_xyz": forces[-1][7:10],
            "horizontal_resultant": hypot(fx, fy),
        },
        "base_moment_nm": {
            "xyz": (mx, my, mz), "overturning_resultant": hypot(mx, my), "torsion_z": mz,
            "pressure_xyz": moments[-1][4:7], "viscous_xyz": moments[-1][7:10],
        },
        "force_coefficients": {
            "along_wind": along / force_scale, "cross_wind_left": cross / force_scale,
            "vertical": fz / force_scale,
        },
        "facade_pressure": facade_stats,
        "wall_y_plus": y_plus,
        "surface_pressure_reconciliation": pressure_check,
        "quality": quality,
    }
    with (directory / "facade_pressure.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(PressureFace._fields)
        writer.writerows(face_rows)
    write_history(directory / "convergence.csv", residuals, forces, moments, continuity)
    (directory / "summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return report
