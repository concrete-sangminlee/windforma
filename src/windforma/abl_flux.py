"""Integrate exported inlet velocity and the prescribed wind profile."""

from hashlib import sha256
from math import fsum, log1p
from pathlib import Path

from .abl_profile import inlet_sample, inlet_speed
from .config import Job, VON_KARMAN, Wind
from .stl_mesh_report import read_boundary_inventory
from .stl_pressure import polygon_area_center
from .surface import polydata, surface_field


def mean_profile_speed(wind: Wind, bottom: float, top: float, bottom_width: float, top_width: float) -> float:
    if wind.inlet_velocity_profile is not None:
        def width(height):
            return bottom_width + (top_width - bottom_width) * (height - bottom) / (top - bottom)

        def integrand(height):
            return width(height) * inlet_speed(wind, height)

        # The product of the two linear profiles is quadratic between knots.
        knots = [bottom, *(height for height, _ in wind.inlet_velocity_profile if bottom < height < top), top]
        volume_flux = fsum((end - start) / 6 * (integrand(start) + 4 * integrand((start + end) / 2) + integrand(end))
                           for start, end in zip(knots, knots[1:]))
        return volume_flux / ((top - bottom) * (bottom_width + top_width) / 2)
    roughness = wind.roughness_length_m
    relative_height = (top - bottom) / (bottom + roughness)
    if relative_height < 1e-3:
        # The series avoids subtracting nearly equal terms for thin faces.
        r = relative_height
        mean_log = r * (0.5 - r / 6 + r**2 / 12 - r**3 / 20)
        weighted_log = r * (1 / 3 - r / 8 + r**2 / 15 - r**3 / 24)
    else:
        inverse = 1 / relative_height
        term = log1p(relative_height)
        mean_log = (1 + inverse) * term - 1
        weighted_log = 0.5 * ((1 - inverse**2) * term + inverse) - 0.25
    width_change = top_width - bottom_width
    correction = (bottom_width * mean_log + width_change * weighted_log) / ((bottom_width + top_width) / 2)
    return wind.friction_velocity / VON_KARMAN * (log1p(bottom / roughness) + correction)


def inlet_band(face: list) -> tuple[float, float, float, float]:
    if len(face) != 4 or len(set(face)) != 4:
        raise ValueError("continuous inlet flux requires four-vertex vertical faces")
    x, y, _ = zip(*face, strict=True)
    width_x, width_y = max(x) - min(x), max(y) - min(y)
    if min(width_x, width_y) != 0:
        raise ValueError("continuous inlet flux requires axis-aligned vertical faces")
    lower_a, lower_b, upper_a, upper_b = sorted(face, key=lambda point: point[2])
    bottom = (lower_a[2] + lower_b[2]) / 2
    top = (upper_a[2] + upper_b[2]) / 2
    axis = 0 if width_x else 1
    bottom_width = abs(lower_a[axis] - lower_b[axis])
    top_width = abs(upper_a[axis] - upper_b[axis])
    # Snapping and ASCII export can introduce slight edge height differences.
    tolerance = (top - bottom) * 0.001
    if (min(bottom_width, top_width) <= 0 or top <= bottom or bottom < -1e-10
            or max(lower_b[2] - lower_a[2], upper_b[2] - upper_a[2]) > tolerance):
        raise ValueError("continuous inlet flux requires near-horizontal inlet face edges")
    return max(0, bottom), top, bottom_width, top_width


def outward_face_flux(area_vector, velocity) -> float:
    return fsum(area * component for area, component in zip(area_vector, velocity, strict=True))


def audit_inlet_flux(case: Path, surface: Path | None = None) -> dict:
    job = Job.read_case(case)
    if surface is None:
        paths = list((case / "ABL-VTK").rglob("inlet.vtp"))
        if len(paths) != 1:
            raise ValueError("inlet flux audit requires exactly one final inlet.vtp export")
        surface = paths[0]
    if surface.name != "inlet.vtp":
        raise ValueError("inlet flux audit requires an inlet.vtp patch")
    piece, faces = polydata(surface, job.solver.iterations)
    boundary = read_boundary_inventory(case / "constant/polyMesh/boundary")
    if len(faces) != boundary.get("inlet", {}).get("faces"):
        raise ValueError("inlet export face count differs from the checked mesh")
    velocities = surface_field(piece, "U", len(faces), 3, surface)
    dx, dy = job.wind.direction
    measured, prescribed, continuous = [], [], []
    for i, face in enumerate(faces):
        vector, center = polygon_area_center(face)
        band = inlet_band(face)
        ax, ay, _ = vector
        projected_area = -(ax * dx + ay * dy)
        if projected_area <= 0:
            raise ValueError("inlet face orientation is inconsistent with the wind direction")
        measured.append(-outward_face_flux(vector, velocities[3 * i:3 * i + 3]))
        prescribed.append(projected_area * inlet_sample(job.wind, center[2])["mean_speed_m_s"])
        continuous.append(projected_area * mean_profile_speed(job.wind, *band))

    actual, discrete, exact = map(fsum, (measured, prescribed, continuous))
    if min(discrete, exact) <= 0:
        raise ValueError("the prescribed velocity profile gives no positive inlet flux")
    return {
        "schema_version": 1, "kind": "inlet_volume_flux", "wind_from_deg": job.wind.from_deg,
        "iteration": job.solver.iterations, "inlet_face_count": len(faces),
        "surface_sha256": sha256(surface.read_bytes()).hexdigest(),
        "measured_inflow_m3_s": actual, "face_centre_prescribed_inflow_m3_s": discrete,
        "continuous_profile_inflow_m3_s": exact,
        "continuous_integration_geometry": "vertical_trapezoids_with_averaged_edge_heights",
        "boundary_sampling_error_percent": 100 * (actual / discrete - 1),
        "face_centre_quadrature_error_percent": 100 * (discrete / exact - 1),
        "reverse_flow_faces": sum(value < 0 for value in measured),
    }
