"""Compare a prescribed inlet with observed mean flow over height."""

import csv
from dataclasses import replace
from hashlib import sha256
from io import StringIO
from math import exp, fsum, isfinite, log, sqrt
from pathlib import Path

from .abl_profile import inlet_profile, inlet_sample
from .config import Wind
from .observation_stats import DATASET_KINDS, error_statistics


def read_inlet_observations(raw: bytes) -> list[tuple[float, float, float | None]]:
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = table.fieldnames or []
    if len(columns) != len(set(columns)) or not {"height_m", "mean_speed_m_s"}.issubset(columns):
        raise ValueError("inlet observations need unique height_m and mean_speed_m_s columns")
    kinetic = "k_m2_s2" in columns
    samples = []
    heights = set()
    for row in table:
        try:
            height, speed = (float(row[key]) for key in ("height_m", "mean_speed_m_s"))
            k = float(row["k_m2_s2"]) if kinetic else None
        except (TypeError, ValueError) as error:
            raise ValueError(f"invalid inlet observation on line {table.line_num}") from error
        values = (height, speed, k) if kinetic else (height, speed)
        if height in heights or not all(isfinite(value) and value >= 0 for value in values):
            raise ValueError(f"invalid or repeated inlet height or observation on line {table.line_num}")
        heights.add(height)
        samples.append((height, speed, k))
    if not samples:
        raise ValueError("inlet observations contain no heights")
    return sorted(samples)


def benchmark_inlet(wind: Wind, observations: Path, source: str, kind: str) -> dict:
    if not source.strip() or kind not in DATASET_KINDS:
        raise ValueError("provide an observation source and a wind_tunnel, field, or synthetic kind")
    raw = observations.read_bytes()
    measured = read_inlet_observations(raw)
    designed = inlet_profile(wind, [height for height, _, _ in measured])
    rows = []
    for calculated, (_, speed, k) in zip(designed.pop("samples"), measured, strict=True):
        mean_speed = calculated["mean_speed_m_s"]
        row = {"height_m": calculated["height_m"], "prescribed_mean_speed_m_s": mean_speed,
               "observed_mean_speed_m_s": speed, "mean_speed_error_m_s": mean_speed - speed}
        if k is not None:
            row.update(prescribed_k_m2_s2=calculated["k_m2_s2"], observed_k_m2_s2=k,
                       k_error_m2_s2=calculated["k_m2_s2"] - k)
        rows.append(row)
    bias, mae, rmse = error_statistics([row["mean_speed_error_m_s"] for row in rows])
    report = {
        "schema_version": 1, "kind": "abl_prescribed_inlet_vs_observations",
        "observation_source": source, "observation_dataset_kind": kind,
        "observations_sha256": sha256(raw).hexdigest(), "sample_count": len(rows),
        "profile": designed, "samples": rows,
        "mean_speed": {"bias_m_s": bias, "mae_m_s": mae, "rmse_m_s": rmse,
                       "rmse_fraction_of_reference_speed": rmse / wind.reference_speed_m_s},
    }
    if "k_error_m2_s2" in rows[0]:
        bias, mae, rmse = error_statistics([row["k_error_m2_s2"] for row in rows])
        report["turbulent_kinetic_energy"] = {"bias_m2_s2": bias, "mae_m2_s2": mae, "rmse_m2_s2": rmse,
                                              "rmse_fraction_of_reference_speed_squared": rmse / wind.reference_speed_m_s**2}
    return report


def fit_inlet_roughness(wind: Wind, observations: Path, bounds: tuple[float, float],
                        heights: tuple[float, float] | None) -> dict:
    if wind.inlet_velocity_profile is not None:
        raise ValueError("roughness fitting requires a neutral log-law inlet velocity profile")
    lower, upper = bounds
    if not all(map(isfinite, bounds)) or not 0 < lower < upper:
        raise ValueError("roughness bounds must be finite, positive, and increasing")
    if heights is not None and (not all(map(isfinite, heights)) or not 0 <= heights[0] < heights[1]):
        raise ValueError("height bounds must be finite, nonnegative, and increasing")
    raw = observations.read_bytes()
    observed = read_inlet_observations(raw)
    calibration = [sample for sample in observed if heights is None or heights[0] <= sample[0] <= heights[1]]
    if not any(height > 0 and height != wind.reference_height_m for height, _, _ in calibration):
        raise ValueError("fit needs an observed height other than the ground and reference height")

    def squared_error(z0: float, samples: list) -> float:
        profile = replace(wind, roughness_length_m=z0)
        return fsum((inlet_sample(profile, height)["mean_speed_m_s"] - speed) ** 2 for height, speed, _ in samples)

    left, right = log(lower), log(upper)
    candidates = [left + (right - left) * index / 256 for index in range(257)]
    costs = [squared_error(exp(candidate), calibration) for candidate in candidates]
    best = min(range(len(costs)), key=costs.__getitem__)
    a, b = candidates[max(0, best - 1)], candidates[min(256, best + 1)]
    for _ in range(48):
        c, d = a + (b - a) / 3, b - (b - a) / 3
        if squared_error(exp(c), calibration) < squared_error(exp(d), calibration):
            b = d
        else:
            a = c
    candidate = min((lower, exp((a + b) / 2), upper), key=lambda value: squared_error(value, calibration))

    def errors(samples: list) -> dict:
        return {"sample_count": len(samples),
                "before_rmse_m_s": sqrt(squared_error(wind.roughness_length_m, samples) / len(samples)),
                "after_rmse_m_s": sqrt(squared_error(candidate, samples) / len(samples))}

    holdout = [sample for sample in observed if heights is not None and not heights[0] <= sample[0] <= heights[1]]
    return {
        "schema_version": 1, "kind": "neutral_log_inlet_roughness_fit",
        "observations_sha256": sha256(raw).hexdigest(), "roughness_search_bounds_m": bounds,
        "reference_speed_m_s": wind.reference_speed_m_s, "reference_height_m": wind.reference_height_m,
        "input_roughness_length_m": wind.roughness_length_m, "fitted_roughness_length_m": candidate,
        "solution_on_search_boundary": candidate in bounds,
        "fit_height_window_m": (calibration[0][0], calibration[-1][0]),
        "fitted_points": errors(calibration), "all_observations": errors(observed),
        "outside_fit_window": errors(holdout) if holdout else None,
    }
