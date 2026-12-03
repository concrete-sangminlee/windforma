"""Recover area-weighted facade pressures in a rotated rectangular building frame."""

import csv
from collections import defaultdict
from hashlib import sha256
from io import StringIO
from itertools import product
import json
from math import cos, fsum, hypot, isfinite, radians, sin

from .abl_probes import sample_volume_fields
from .config import Building
from .domain_diagnostics import domain_bounds
from .inlet_table import interpolate
from .mesh import FACADE_NORMALS
from .provenance import MESH_FILES
from .stl import decode_stl
from .stl_provenance import verify_stl_inputs


INLET_CP_DEFINITION = "mean_pressure_minus_inlet_centerline_pressure_at_same_height_over_reference_dynamic_pressure"
REFERENCE_HEIGHT_FRACTIONS = (0.005, 0.0375, 0.075, 0.125, 0.1875, 0.25, 0.375,
                              0.5, 0.625, 0.75, 0.875, 0.95, 1.0)


def inlet_centerline_pressure(case, job, launcher):
    wind = job.wind
    dx, dy = wind.direction
    if dx and dy:
        raise ValueError("inlet reference pressure requires a single wind-aligned inlet")
    lo, hi = domain_bounds((case / "log.checkMesh").read_text(encoding="utf-8"))
    axis = 0 if dx else 1
    component = (dx, dy)[axis]
    inset = min(0.00125 * job.building.height_m, 0.01 * (hi[axis] - lo[axis]))
    location = [0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])]
    location[axis] = lo[axis] + inset if component > 0 else hi[axis] - inset
    heights = [job.building.height_m * fraction for fraction in REFERENCE_HEIGHT_FRACTIONS]
    points = [(*location, height) for height in heights]
    result, directory = sample_volume_fields(case, job.solver.iterations, points, {"p": 1}, launcher)
    kinetic_scale = wind.dynamic_pressure_pa / wind.air_density_kg_m3
    table = tuple((height, value / kinetic_scale) for height, value in zip(heights, result["p"], strict=True))
    return table, {"line_xy_m": location, "inlet_inset_m": inset, "height_cp": table, "openfoam_probes": directory}


def rotated_facade_summary(case, job, degrees, inputs_digest, *, inlet_reference=False, launcher=None):
    if not isfinite(degrees) or not -360 < degrees < 360:
        raise ValueError("building frame rotation must be between -360 and 360 degrees")
    axes = radians(degrees)
    c, s = cos(axes), sin(axes)

    def local(x, y, z):
        return c * x + s * y, -s * x + c * y, z

    snapshot = verify_stl_inputs(case)
    summary = (case / "stl-summary.json").read_bytes()
    report = json.loads(summary)
    if (report.get("kind") != "stl_steady_rans" or snapshot["status"] != "verified"
            or report.get("execution_inputs") != snapshot
            or snapshot["sha256"].get("inputs.json") != inputs_digest):
        raise ValueError("rotated facade benchmarking requires a solved STL case with matching inputs")
    audit = report["pressure_integration"]
    if audit.get("matches_openfoam_loads") is not True:
        raise ValueError("the STL pressure integration must agree with OpenFOAM loads")
    geometry = (case / "constant/triSurface/building.stl").read_bytes()
    _, triangles = decode_stl(geometry)
    corners = {local(*point) for triangle in triangles for point in triangle}
    if len(corners) != 8:
        raise ValueError("rotated facade benchmarking requires an eight-corner rectangular prism")
    bounds = [(min(side), max(side)) for side in zip(*corners, strict=True)]
    spans = [high - low for low, high in bounds]
    tolerance = min(spans) * 1e-5
    if tolerance <= 0 or any(
        sum(all(abs(a - b) <= tolerance for a, b in zip(point, corner, strict=True))
            for point in corners) != 1 for corner in product(*bounds)
    ):
        raise ValueError("the specified rotation does not match the rectangular STL faces")

    raw = (case / "building_pressure.csv").read_bytes()
    table = csv.DictReader(StringIO(raw.decode("utf-8"), newline=""))
    raw_digest = sha256(raw).hexdigest()
    if audit.get("table_sha256", raw_digest) != raw_digest:
        raise ValueError("building pressure export differs from the native pressure audit")
    planes = [(face, axis, sign) for face, normal in FACADE_NORMALS.items()
              for axis, sign in enumerate(normal) if sign]
    reference, reference_report = inlet_centerline_pressure(case, job, launcher) if inlet_reference else ((), None)
    patches = defaultdict(list)
    rejected_area = []
    for index, row in enumerate(table):
        try:
            x, y, z, ax, ay, az, cp = (float(row[key]) for key in (
                "x_m", "y_m", "z_m", "area_x_m2", "area_y_m2", "area_z_m2", "cp",
            ))
            area = hypot(ax, ay, az)
            valid = int(row["face_index"]) == index and all(map(isfinite, (x, y, z, area, cp))) and area > 0
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("invalid native building pressure export") from error
        if not valid:
            raise ValueError("invalid or out-of-order native building pressure face")
        vector = local(ax, ay, az)
        # VTK face normals point out of the fluid and into the building.
        face, axis, sign = max(planes, key=lambda candidate: -candidate[2] * vector[candidate[1]])
        plane = bounds[axis][sign > 0]
        if -sign * vector[axis] < 0.75 * area or abs(local(x, y, z)[axis] - plane) > 0.1 * spans[axis]:
            rejected_area.append(area)
        else:
            patches[face].append((area, cp - interpolate(reference, z) if reference else cp))
    if sum(map(len, patches.values())) + len(rejected_area) != audit.get("face_count"):
        raise ValueError("building pressure face count differs from the native pressure audit")
    width, depth, height = spans
    ideal = {"east": depth * height, "west": depth * height,
             "north": width * height, "south": width * height, "roof": width * depth}
    pressures = {}
    for name, rows in patches.items():
        area = fsum(weight for weight, _ in rows)
        coverage = area / ideal[name]
        if not 0.9 <= coverage <= 1.1:
            raise ValueError(f"mapped area for {name} differs from the rectangular surface by more than 10%")
        pressures[name] = {"area_m2": area, "cp_area_weighted": fsum(weight / area * cp for weight, cp in rows),
                           "area_fraction_of_ideal": coverage}
    if fsum(rejected_area) > 0.01 * fsum(ideal.values()):
        raise ValueError("more than 1% of the nominal rectangular area could not be assigned")
    mesh_hashes = [snapshot["sha256"][f"constant/polyMesh/{name}"] for name in MESH_FILES]
    model = {
        "poly_mesh_sha256": sha256("".join(mesh_hashes).encode("ascii")).hexdigest(),
        "geometry": "rotated_rectangular_stl", "building_frame_rotation_deg": degrees,
        "mesh_cells": report["mesh"]["mesh_quality"]["cells"], "iterations": report["solver_iteration"],
        "unassigned_patch_area_m2": fsum(rejected_area), "pressure_export_sha256": raw_digest,
    }
    if reference_report is not None:
        model["inlet_reference_pressure"] = reference_report
    return report, summary, Building(*spans), pressures, model
