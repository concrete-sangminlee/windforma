"""Shared statistics for differences between simulations and observations."""

from math import fsum, hypot, sqrt


DATASET_KINDS = ("wind_tunnel", "field", "synthetic")


def error_statistics(values: list[float]) -> tuple[float, float, float]:
    count = len(values)
    return fsum(values) / count, fsum(map(abs, values)) / count, hypot(*values) / sqrt(count)
