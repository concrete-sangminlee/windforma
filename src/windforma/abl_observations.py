"""Compare a prescribed neutral inlet with observed mean flow over height."""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite
from pathlib import Path

from .abl_profile import inlet_profile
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
