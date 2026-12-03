"""Compare observed pressure taps and localize mean Cp errors by facade and height."""

from bisect import bisect_right
from collections import defaultdict
from hashlib import sha256
from math import cos, fsum, isfinite, radians, sin
from pathlib import Path

from .config import Job
from .facade_stl_benchmark import INLET_CP_DEFINITION, rotated_facade_summary
from .inlet_table import interpolate
from .observation_stats import error_statistics
from .pressure_taps import parse_taps
from .stl_observations import CP_DEFINITION
from .stl_taps import sample_stl_coordinates


WALL_AXES = {"east": (0, 1), "west": (0, -1), "north": (1, 1), "south": (1, -1)}


def summarize_taps(rows):
    errors = [row["error_cp"] for row in rows]
    bias, mae, rmse = error_statistics(errors)
    count = len(rows)
    return {
        "count": count, "mean_observed_cp": fsum(row["observed_cp"] for row in rows) / count,
        "mean_modeled_cp": fsum(row["modeled_cp"] for row in rows) / count,
        "bias_cp": bias, "mae_cp": mae, "rmse_cp": rmse,
    }


def benchmark_tap_bands(case: Path, observations: Path, *, rotation: float, max_distance_m: float,
                        source: str, inlet_reference: bool, launcher: str | None = None) -> dict:
    if not source.strip():
        raise ValueError("provide a pressure-tap source citation")
    if not isfinite(max_distance_m) or max_distance_m <= 0:
        raise ValueError("maximum tap distance must be positive and finite")
    raw = observations.read_bytes()
    taps, observed = parse_taps(raw.decode("utf-8-sig"), observed=True)
    job = Job.read_case(case)
    inputs = sha256((case / "inputs.json").read_bytes()).hexdigest()
    report, summary, building, area_means, model = rotated_facade_summary(
        case, job, rotation, inputs, inlet_reference=inlet_reference, launcher=launcher,
    )
    angle = radians(rotation)
    cosine, sine = cos(angle), sin(angle)

    def local(point):
        x, y, z = point
        return cosine * x + sine * y, -sine * x + cosine * y, z

    bounds = (building.width_m / 2, building.depth_m / 2)
    if max_distance_m >= min(bounds):
        raise ValueError("maximum tap distance must be less than half the smaller building plan dimension")

    # Any nearby declared wall can be valid for the ideal tap. The projected
    # CFD tap must be closer to that plane than to another building face.
    for identifier, wall, point in taps:
        if wall not in WALL_AXES:
            raise ValueError("tap-band benchmarking uses the four vertical rectangular facades")
        axis, sign = WALL_AXES[wall]
        coords = local(point)
        if not 0 <= coords[2] <= building.height_m or abs(coords[axis] - sign * bounds[axis]) > max_distance_m:
            raise ValueError(f"tap {identifier!r} does not match its declared facade in the building frame")

    native = sample_stl_coordinates(case, taps, max_distance_m)
    table = model.get("inlet_reference_pressure", {}).get("height_cp")
    edges = [building.height_m * index / 4 for index in range(5)]
    per_wall = defaultdict(list)
    per_band = defaultdict(list)
    per_span = defaultdict(list)
    rows = []
    for (identifier, wall, point), native_row in zip(taps, native["samples"], strict=True):
        axis, sign = WALL_AXES[wall]
        local_wall = local(native_row["wall_xyz_m"])
        distance = abs(local_wall[axis] - sign * bounds[axis])
        other = 1 - axis
        if distance > min(abs(abs(local_wall[other]) - bounds[other]),
                          abs(local_wall[2] - building.height_m)) + 1e-9:
            raise ValueError(f"tap {identifier!r} projects closer to a different CFD facade")
        height = point[2]
        fraction = (local(point)[other] / bounds[other] + 1) / 2
        span = min(4, max(0, int(5 * fraction)))
        mode_cp = native_row["cp"] - (interpolate(table, height) if table else 0)
        row = {
            **native_row, "facade": wall,
            "modeled_cp": mode_cp, "observed_cp": observed[identifier], "error_cp": mode_cp - observed[identifier],
        }
        rows.append(row)
        per_wall[wall].append(row)
        per_band[wall, min(bisect_right(edges, height) - 1, 3)].append(row)
        per_span[wall, span].append(row)

    facades = {}
    for wall, items in per_wall.items():
        bands = [
            {"z_min_m": edges[index], "z_max_m": edges[index + 1], **summarize_taps(per_band[wall, index])}
            for index in range(4) if per_band[wall, index]
        ]
        span_strips = [
            {"start_percent": index * 20, "end_percent": (index + 1) * 20, **summarize_taps(per_span[wall, index])}
            for index in range(5) if per_span[wall, index]
        ]
        area_mean = area_means[wall]["cp_area_weighted"]
        calculated = summarize_taps(items)
        facades[wall] = {**calculated, "modeled_area_mean_cp": area_mean,
                         "tap_minus_area_mean_cp": calculated["mean_modeled_cp"] - area_mean, "bands": bands,
                         "span_strips": span_strips}
    return {
        "schema_version": 1, "kind": "rotated_stl_tap_band_benchmark",
        "observation_source": source, "observations_sha256": sha256(raw).hexdigest(),
        "solver_summary_sha256": sha256(summary).hexdigest(), "inputs_sha256": inputs,
        "wind_from_building_frame_deg": (job.wind.from_deg + rotation) % 360,
        "pressure_reference": INLET_CP_DEFINITION if inlet_reference else CP_DEFINITION,
        "screening_status": report.get("quality", {}).get("status"),
        "sampling_method": native["sampling_method"], "metrics_equal_tap_weight": summarize_taps(rows),
        "max_wall_distance_m": max(row["wall_distance_m"] for row in rows),
        "model": model, "building_height_m": building.height_m, "facades": facades, "samples": rows,
    }
