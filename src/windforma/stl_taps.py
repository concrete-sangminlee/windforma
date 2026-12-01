"""Sample pressure at points on the exported wall of an imported building."""

from dataclasses import dataclass
from hashlib import sha256
from math import dist, fsum, hypot, inf, isfinite
from pathlib import Path

from .config import Job
from .pressure_taps import add_pressure_errors, parse_taps
from .stl_observations import check_observation_metadata
from .stl_pressure import building_pressure_geometry, polygon_area_center
from .stl_provenance import verify_stl_inputs


def dot(a, b):
    return fsum(left * right for left, right in zip(a, b, strict=True))


def nearest_on_segment(point, start, end):
    edge = tuple(b - a for a, b in zip(start, end, strict=True))
    length_squared = dot(edge, edge)
    if not length_squared:
        return start
    offset = tuple(p - a for p, a in zip(point, start, strict=True))
    fraction = min(1.0, max(0.0, dot(edge, offset) / length_squared))
    return tuple(a + fraction * difference for a, difference in zip(start, edge, strict=True))


@dataclass(frozen=True)
class WallPolygon:
    center: tuple
    normal: tuple
    edges: tuple
    plane_axes: tuple
    bounds: tuple

    @classmethod
    def from_vertices(cls, vertices):
        area_vector, center = polygon_area_center(vertices)
        area = hypot(*area_vector)
        normal = tuple(value / area for value in area_vector)
        dominant_axis = max(range(3), key=lambda axis: abs(normal[axis]))
        bounds = [list(axis) for axis in zip(*vertices, strict=True)]
        # Include the in-plane interior and the original edges of warped faces.
        for vertex in vertices:
            offset = tuple(p - c for p, c in zip(vertex, center, strict=True))
            lifted = vertex[dominant_axis] - dot(offset, normal) / normal[dominant_axis]
            bounds[dominant_axis].append(lifted)
        return cls(center, normal, tuple(zip(vertices, vertices[1:] + vertices[:1], strict=True)),
                   tuple(axis for axis in range(3) if axis != dominant_axis),
                   tuple((min(values), max(values)) for values in bounds))

    def nearest(self, point):
        offset = tuple(p - c for p, c in zip(point, self.center, strict=True))
        distance_to_plane = dot(offset, self.normal)
        projected = tuple(p - distance_to_plane * n for p, n in zip(point, self.normal, strict=True))
        horizontal, vertical = self.plane_axes
        x, y = projected[horizontal], projected[vertical]
        inside = False
        for start, end in self.edges:
            ax, ay, bx, by = start[horizontal], start[vertical], end[horizontal], end[vertical]
            if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
                inside = not inside
        if inside:
            return projected
        return min((nearest_on_segment(point, start, end) for start, end in self.edges),
                   key=lambda candidate: dist(point, candidate))


@dataclass(frozen=True)
class WallTree:
    bounds: tuple
    indices: tuple = ()
    children: tuple = ()

    @classmethod
    def build(cls, polygons: list[WallPolygon], indices: tuple[int, ...] | None = None):
        if indices is None:
            indices = tuple(range(len(polygons)))
        bounds = tuple(
            (min(polygons[index].bounds[axis][0] for index in indices),
             max(polygons[index].bounds[axis][1] for index in indices))
            for axis in range(3)
        )
        if len(indices) <= 8:
            return cls(bounds, indices)
        axis = max(range(3), key=lambda axis: bounds[axis][1] - bounds[axis][0])
        ordered = tuple(sorted(indices, key=lambda index: polygons[index].center[axis]))
        middle = len(ordered) // 2
        return cls(bounds, children=(cls.build(polygons, ordered[:middle]), cls.build(polygons, ordered[middle:])))

    def lower_distance(self, point) -> float:
        return hypot(*(max(low - value, value - high, 0.0)
                       for value, (low, high) in zip(point, self.bounds, strict=True)))

    def nearest(self, point, polygons: list[WallPolygon]) -> tuple:
        best = (inf, -1, point)
        # Leave room for rounding when a tap is equidistant from two faces.
        tolerance = 1e-12 * max(1.0, *(abs(value) for value in point))
        queue = [(0.0, self)]
        while queue:
            bound, node = queue.pop()
            if bound > best[0] + tolerance:
                continue
            for index in node.indices:
                projected = polygons[index].nearest(point)
                best = min(best, (dist(point, projected), index, projected))
            parts = [(child.lower_distance(point), child) for child in node.children]
            queue.extend(sorted(parts, key=lambda part: part[0], reverse=True))
        return best


def sample_stl_coordinates(case: Path, taps: list, max_distance_m: float) -> dict:
    if not isfinite(max_distance_m) or max_distance_m <= 0:
        raise ValueError("maximum tap distance must be positive and finite")
    job = Job.read_case(case)
    execution = verify_stl_inputs(case)
    faces, pressures = building_pressure_geometry(case, job)
    polygons = [WallPolygon.from_vertices(face) for face in faces]
    tree = WallTree.build(polygons)
    samples = []
    for identifier, _, point in taps:
        distance_m, face_index, projected = tree.nearest(point, polygons)
        if distance_m > max_distance_m:
            raise ValueError(f"tap {identifier!r} is {distance_m:.6g} m from the building wall, "
                             f"exceeding the {max_distance_m:.6g} m limit")
        pressure_pa = pressures[face_index] * job.wind.air_density_kg_m3
        samples.append({
            "id": identifier, "xyz_m": point, "wall_xyz_m": projected, "wall_distance_m": distance_m,
            "wall_face_index": face_index, "pressure_pa": pressure_pa,
            "cp": pressure_pa / job.wind.dynamic_pressure_pa,
        })
    return {
        "schema_version": 1, "kind": "stl_pressure_taps", "wind_from_deg": job.wind.from_deg,
        "iteration": job.solver.iterations, "execution_input_status": execution["status"],
        "sampling_method": "nearest_wall_polygon_plane_or_edge", "max_distance_m": max_distance_m,
        "reference_dynamic_pressure_pa": job.wind.dynamic_pressure_pa, "samples": samples,
    }


def sample_stl_taps(case: Path, path: Path, max_distance_m: float) -> dict:
    data = path.read_bytes()
    taps, _ = parse_taps(data.decode("utf-8-sig"), facade_required=False)
    return {**sample_stl_coordinates(case, taps, max_distance_m), "taps_sha256": sha256(data).hexdigest()}


def benchmark_stl_taps(case: Path, path: Path, max_distance_m: float,
                       maximum_rmse_cp: float | None = None, *, metadata: Path | None = None) -> dict:
    if maximum_rmse_cp is not None and (not isfinite(maximum_rmse_cp) or maximum_rmse_cp < 0):
        raise ValueError("maximum RMSE Cp must be nonnegative and finite")
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    declared = {"status": "no_observation_metadata"} if metadata is None else check_observation_metadata(
        case, metadata, digest,
    )
    taps, observations = parse_taps(data.decode("utf-8-sig"), observed=True, facade_required=False)
    report = sample_stl_coordinates(case, taps, max_distance_m)
    metrics = add_pressure_errors(report["samples"], observations)
    met = None if maximum_rmse_cp is None else metrics["rmse_cp"] <= maximum_rmse_cp
    return {
        **report, "kind": "stl_pressure_benchmark", "observations_sha256": digest, "observation_metadata": declared,
        "metrics": metrics, "maximum_rmse_cp": maximum_rmse_cp, "rmse_limit_met": met,
    }
