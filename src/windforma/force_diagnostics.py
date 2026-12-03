"""Describe fluctuation bands and sample-peak sensitivity at a matched cadence."""

from cmath import exp
from functools import lru_cache
from math import cos, fsum, isfinite, pi
from statistics import fmean, median


def twiddle_factors(stride: int) -> tuple[complex, ...]:
    return tuple(exp(-2j * pi * index / stride) for index in range(stride // 2))


cached_twiddles = lru_cache(maxsize=12)(twiddle_factors)


def fft(values: list[float], size: int) -> list[complex]:
    """Use a radix-two transform, padding the real input with trailing zeros."""
    output = [complex(value) for value in values] + [0j] * (size - len(values))
    reversed_index = 0
    for index in range(1, size):
        bit = size >> 1
        while reversed_index & bit:
            reversed_index ^= bit
            bit >>= 1
        reversed_index ^= bit
        if index < reversed_index:
            output[index], output[reversed_index] = output[reversed_index], output[index]

    stride = 2
    while stride <= size:
        half = stride // 2
        weights = cached_twiddles(stride) if stride <= 4096 else twiddle_factors(stride)
        for start in range(0, size, stride):
            for index, weight in enumerate(weights, start):
                low = output[index]
                high = weight * output[index + half]
                output[index], output[index + half] = low + high, low - high
        stride *= 2
    return output


def welch_density(values: list[float], dt: float, segment: int, size: int, starts: range) -> list[float]:
    taper = [0.5 - 0.5 * cos(2 * pi * index / segment) for index in range(segment)]
    scale = dt / (fsum(weight * weight for weight in taper) * len(starts))
    bins = [0.0] * (size // 2 + 1)
    for start in starts:
        chunk = values[start:start + segment]
        mean = fmean(chunk)
        amplitudes = fft([(value - mean) * weight for value, weight in zip(chunk, taper, strict=True)], size)
        for index, amplitude in enumerate(amplitudes[:len(bins)]):
            bins[index] += amplitude.real * amplitude.real + amplitude.imag * amplitude.imag
    return [value * scale * (1 if index in (0, size // 2) else 2) for index, value in enumerate(bins)]


def force_spectrum(modeled: list[float], reference: list[float], dt: float,
                   segment: int, band_edges: tuple[float, ...]) -> dict:
    if type(segment) is not int or not 4 <= segment <= len(modeled):
        raise ValueError("spectrum segment length must be at least four samples and fit the selected history")
    nyquist = 0.5 / dt
    if band_edges and (len(band_edges) < 2 or any(not isfinite(edge) for edge in band_edges)
                       or not 0 <= band_edges[0] < band_edges[-1] <= nyquist
                       or any(low >= high for low, high in zip(band_edges, band_edges[1:]))):
        raise ValueError("frequency band edges must increase between zero and the reference Nyquist frequency")

    size = 1 << (segment - 1).bit_length()
    hop = segment - segment // 2
    starts = range(0, len(modeled) - segment + 1, hop)
    spacing = 1 / (size * dt)
    frequency = [spacing * index for index in range(size // 2 + 1)]
    frequency[-1] = nyquist
    model, observed = (welch_density(values, dt, segment, size, starts) for values in (modeled, reference))
    summary = {}
    for key, density in (("model", model), ("reference", observed)):
        peak = max(range(1, len(density)), key=density.__getitem__)
        summary[key] = {"total_band_power_coefficient_squared": fsum(density) * spacing,
                        "peak_bin_hz": frequency[peak] if density[peak] > 0 else None}

    bands = []
    for lower, upper in zip(band_edges, band_edges[1:]):
        indices = [index for index, value in enumerate(frequency)
                   if lower <= value < upper or value == upper == nyquist]
        first, second = (fsum(values[index] for index in indices) * spacing for values in (model, observed))
        bands.append({"lower_hz": lower, "upper_hz": upper, "bin_count": len(indices),
                      "model_power": first, "reference_power": second, "model_to_reference": first / second if second else None})
    return {
        "method": "one_sided_welch_periodic_hann_segment_mean_removed",
        "density_unit": "force_coefficient_squared_per_hz", "segment_samples": segment, "fft_samples": size,
        "segment_count": len(starts), "overlap_samples": segment - hop,
        "unused_tail_samples": len(modeled) - starts[-1] - segment,
        "nominal_resolution_hz": 1 / (segment * dt), "bin_spacing_hz": spacing, "nyquist_hz": nyquist,
        "summary": summary, "bands": bands, "bins_hz_model_reference": list(zip(frequency, model, observed, strict=True)),
    }


def duration_extrema(modeled: list[float], reference: list[float], dt: float, block_steps: list[int]) -> list[dict]:
    if any(not 2 <= size <= len(modeled) for size in block_steps) or len(set(block_steps)) != len(block_steps):
        raise ValueError("use distinct peak durations with at least two samples that fit the selected history")
    output = []
    for size in sorted(block_steps):
        count, tail = divmod(len(modeled), size)
        starts = range(0, count * size, size)
        row = {"block_duration_s": size * dt, "samples_per_block": size, "block_count": count, "unused_tail_samples": tail}
        for key, values in (("model", modeled), ("reference", reference)):
            lows, highs = [], []
            for start in starts:
                block = values[start:start + size]
                lows.append(min(block))
                highs.append(max(block))
            row[key] = {"median_minimum": median(lows), "median_maximum": median(highs),
                        "minimum_range": (min(lows), max(lows)), "maximum_range": (min(highs), max(highs))}
        row["model_minus_reference"] = {key: row["model"][key] - row["reference"][key]
                                       for key in ("median_minimum", "median_maximum")}
        output.append(row)
    return output
