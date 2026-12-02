"""Time the TPU-format reader against an independent per-tap scalar reduction."""

import argparse
from math import fsum, sqrt
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from scipy.io import savemat

from windforma.tpu_mat import inspect_tpu_mat


SAMPLES, TAPS = 32768, 500
STATISTICS = ("mean_cp", "rms_fluctuation_cp", "sample_min_cp", "sample_max_cp")


def scalar_statistics(values):
    result = []
    for column in values.T:
        signal = column.tolist()
        mean = fsum(signal) / len(signal)
        rms = sqrt(fsum((value - mean) ** 2 for value in signal) / len(signal))
        result.append((mean, rms, min(signal), max(signal)))
    return result


def mat_statistics(path):
    report = inspect_tpu_mat(path, "high-rise")
    return [tuple(tap[metric] for metric in STATISTICS) for tap in report["taps"]]


def measure(operation, repetitions):
    times = []
    for _ in range(repetitions):
        start = perf_counter()
        result = operation()
        times.append(perf_counter() - start)
    return result, median(times)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    rng = np.random.default_rng(1714)
    coefficients = np.asfortranarray(rng.standard_normal((SAMPLES, TAPS), dtype=np.float32))
    indices = np.arange(TAPS)
    metadata = np.vstack((indices, np.zeros(TAPS), indices + 1, indices % 4 + 1))
    with TemporaryDirectory(prefix="windforma-tpu-") as folder:
        path = Path(folder) / "synthetic-tpu.mat"
        savemat(path, {
            "Location_of_measured_points": metadata, "Wind_pressure_coefficients": coefficients,
            "Building_breadth": 0.1, "Building_depth": 0.1, "Building_height": 0.4,
            "Wind_direction_angle": 30, "Sample_frequency": 1000, "Sample_period": SAMPLES / 1000,
            "Uh_AverageWindSpeed": 11,
        })
        expected, scalar_time = measure(lambda: scalar_statistics(coefficients), args.repetitions)
        actual, mat_time = measure(lambda: mat_statistics(path), args.repetitions)
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)
    maximum_error = np.max(np.abs(np.asarray(actual) - expected))
    print(f"{SAMPLES:,} samples × {TAPS:,} taps, synthetic float32 MAT record")
    print(f"Scalar reference in memory: {scalar_time:.4f} s median")
    print(f"Windforma MAT read and reduction: {mat_time:.4f} s median")
    print(f"Wall-clock ratio: {scalar_time / mat_time:.1f}×; maximum statistic difference: {maximum_error:.3g}")


if __name__ == "__main__":
    main()
