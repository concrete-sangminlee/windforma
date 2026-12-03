"""Characterize uniformly sampled along-wind velocity at one measurement point."""

import csv
from hashlib import sha256
from io import StringIO
from itertools import accumulate, pairwise
from math import ceil, fsum, hypot, isclose, isfinite, sqrt
from pathlib import Path
from statistics import fmean

from .force_diagnostics import fft
from .observation_stats import DATASET_KINDS


MAX_SAMPLES = 131072
MAX_BYTES = 16 * 1024 * 1024


def integral_time(deviations: list[float], dt: float) -> tuple[float, float] | None:
    n = len(deviations)
    size = 1 << (2 * n - 1).bit_length()
    amplitudes = fft(deviations, size)
    power = [abs(value) ** 2 for value in amplitudes]
    correlation = fft(power, size)
    zero = correlation[0].real
    area = 0.0
    previous = 1.0
    for lag in range(1, n // 4 + 1):
        current = correlation[lag].real / zero
        if current <= 0:
            fraction = previous / (previous - current)
            return area + dt * previous * fraction / 2, (lag - 1 + fraction) * dt
        area += dt * (previous + current) / 2
        previous = current
    return None


def wind_record(path: Path, source: str, kind: str, height: float, window: float | None) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    return analyze_wind_record(raw, source, kind, height, window)


def read_velocity_samples(raw: bytes) -> tuple[list[float], list[float], float]:
    if len(raw) > MAX_BYTES:
        raise ValueError("The wind record exceeds 16 MiB.")
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = table.fieldnames or []
    if len(set(columns)) != len(columns) or not {"time_s", "along_wind_m_s"}.issubset(columns):
        raise ValueError("The wind record needs unique time_s and along_wind_m_s columns.")
    times, speeds = [], []
    for row in table:
        try:
            t, u = float(row["time_s"]), float(row["along_wind_m_s"])
        except (TypeError, ValueError) as error:
            raise ValueError(f"Invalid wind record on line {table.line_num}.") from error
        if not isfinite(t) or not isfinite(u) or (times and t <= times[-1]):
            raise ValueError(f"Invalid velocity or non-increasing time on line {table.line_num}.")
        times.append(t)
        speeds.append(u)
        if len(times) > MAX_SAMPLES:
            raise ValueError(f"The wind record exceeds {MAX_SAMPLES} samples.")
    n = len(times)
    if n < 8:
        raise ValueError("The wind record needs at least eight equally spaced samples.")
    dt = (times[-1] - times[0]) / (n - 1)
    if not isfinite(dt) or any(not isclose(b - a, dt, rel_tol=1e-5) for a, b in pairwise(times)):
        raise ValueError("Wind record times must be uniformly spaced. Check for missing observations.")
    return times, speeds, dt


def analyze_wind_record(raw: bytes, source: str, kind: str, height: float, window: float | None, *, preview: bool = False) -> dict:
    if not source.strip() or kind not in DATASET_KINDS or not isfinite(height) or height <= 0:
        raise ValueError("Provide the source, dataset kind and positive measurement height in metres.")
    times, speeds, dt = read_velocity_samples(raw)
    n = len(times)
    mean = fmean(speeds)
    if mean <= 0:
        raise ValueError("The along-wind component must have a positive record mean.")
    fluctuations = [value - mean for value in speeds]
    sigma = hypot(*fluctuations) / sqrt(n)
    estimate = integral_time([v / sigma for v in fluctuations], dt) if sigma > 0 else None
    status = "resolved" if estimate else ("constant_record" if sigma == 0 else "no_zero_crossing_by_quarter_record")
    report = {
        "schema_version": 1, "kind": "along_wind_record", "source": source.strip(), "dataset_kind": kind,
        "source_sha256": sha256(raw).hexdigest(), "measurement_height_m": height, "sample_count": n,
        "time_step_s": dt, "first_time_s": times[0], "last_time_s": times[-1], "mean_speed_m_s": mean,
        "standard_deviation_m_s": sigma, "turbulence_intensity": sigma / mean, "integral_scale_status": status,
        "first_zero_lag_s": estimate[1] if estimate else None, "integral_time_s": estimate[0] if estimate else None,
        "longitudinal_length_m": mean * estimate[0] if estimate else None,
    }
    if window is not None:
        if not isfinite(window) or not 0 < window <= n * dt:
            raise ValueError("The averaging window must fit the record and contain a whole number of samples.")
        width = round(window / dt)
        if width < 1 or not isclose(width * dt, window, rel_tol=1e-8):
            raise ValueError("The averaging window must contain a whole number of samples.")
        first = fsum(speeds[:width])
        sums = accumulate((b - a for a, b in zip(speeds, speeds[width:])), initial=first)
        start, total = max(enumerate(sums), key=lambda item: item[1])
        peak = total / width
        report["maximum_window_mean"] = {"window_s": window, "samples": width, "first_sample_time_s": times[start],
                                         "last_sample_time_s": times[start + width - 1], "speed_m_s": peak,
                                         "ratio_to_record_mean": peak / mean}
    if preview:
        width = ceil(n / 128)
        indices = {0, n - 1}
        for start in range(0, n, width):
            group = range(start, min(start + width, n))
            indices.update((min(group, key=speeds.__getitem__), max(group, key=speeds.__getitem__)))
        report["preview"] = [(times[i], speeds[i]) for i in sorted(indices)]
    return report
