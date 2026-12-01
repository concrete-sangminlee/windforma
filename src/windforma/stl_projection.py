"""Measure the union of STL triangles projected normal to the incoming wind."""

from hashlib import sha256
from math import isfinite
from pathlib import Path

from .config import wind_direction
from .directional import validate_study_angles
from .stl import decode_stl
from .stl_topology import shell_topology
from .stl_transform import normalized_coordinates


def project_stl(path: Path, scale: float, angles: list[float]) -> dict:
    try:
        import shapely
        from shapely.errors import GEOSException
    except ImportError as error:
        raise ValueError("project-stl requires the geometry extra; install Windforma with pip install '.[geometry]'") from error

    validate_study_angles(angles)
    if not isfinite(scale) or scale <= 0:
        raise ValueError("STL unit scale must be finite and positive")
    raw = path.read_bytes()
    _, triangles = decode_stl(raw)
    if not shell_topology(triangles, scale)["outward_nonzero_shells"]:
        raise ValueError("project-stl requires closed, outward STL shells")
    origin = triangles[0][0]
    scaled = [tuple(normalized_coordinates(point, origin, scale) for point in triangle) for triangle in triangles]
    if not all(isfinite(value) for triangle in scaled for point in triangle for value in point):
        raise ValueError("scaled STL geometry is outside the numeric range")

    projections = []
    for angle in angles:
        dx, dy = wind_direction(angle)
        coordinates = [tuple((-dy * x + dx * y, z) for x, y, z in triangle) for triangle in scaled]
        try:
            polygons = shapely.polygons(coordinates)
            silhouette = shapely.union_all(polygons[shapely.area(polygons) > 0])
        except GEOSException as error:
            raise ValueError(f"could not form the STL silhouette at {angle:g} degrees") from error
        area = float(silhouette.area)
        if not isfinite(area) or area <= 0:
            raise ValueError(f"STL silhouette at {angle:g} degrees has no finite positive area")
        left, bottom, right, top = silhouette.bounds
        projections.append({
            "wind_from_deg": angle, "projected_area_m2": area,
            "crosswind_span_m": right - left, "vertical_span_m": top - bottom,
            "projected_bounds_area_m2": (right - left) * (top - bottom),
            "silhouette_components": int(shapely.get_num_geometries(silhouette)),
        })

    return {
        "schema_version": 1, "kind": "stl_wind_projection", "source_sha256": sha256(raw).hexdigest(),
        "scale_to_metres": scale, "geos_version": shapely.geos_version_string, "directions": projections,
    }
