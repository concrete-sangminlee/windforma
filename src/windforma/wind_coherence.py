"""Estimate signed Welch coherency for two simultaneous along-wind signals."""

from hashlib import sha256
from math import atan2, cos, degrees, isfinite, pi, sqrt
from statistics import fmean

from .force_diagnostics import fft
from .observation_stats import DATASET_KINDS
from .wind_record import read_velocity_samples


ORIENTATIONS = ("vertical", "lateral", "longitudinal", "oblique")


def analyze_coherence(raw_a: bytes, raw_b: bytes, source: str, kind: str, separation_m: float,
                      orientation: str, segment: int | None = None) -> dict:
    if not source.strip() or kind not in DATASET_KINDS:
        raise ValueError("Provide a source and dataset type for the probe pair.")
    if orientation not in ORIENTATIONS or not isfinite(separation_m) or separation_m <= 0:
        raise ValueError("Specify a positive probe separation in metres and its orientation.")
    times, a, dt = read_velocity_samples(raw_a)
    times_b, b, _ = read_velocity_samples(raw_b)
    if times != times_b:
        raise ValueError("Probe timestamps must match row by row on the same clock.")
    n = len(times)
    if n < 16:
        raise ValueError("Paired coherence needs at least 16 synchronized samples for three overlapping segments.")
    if segment is None:
        segment = 1 << (min(n // 2, 256).bit_length() - 1)
    if segment < 8 or segment > 4096 or segment & (segment - 1):
        raise ValueError("Segment length must be a power of two from 8 to 4096 samples.")
    if n < 2 * segment:
        raise ValueError("Supply at least two segment lengths of samples for three overlapping segments.")
    step = segment // 2
    starts = range(0, n - segment + 1, step)
    resolution = (1 / dt) / segment
    if not isfinite(resolution * step) or resolution <= 0:
        raise ValueError("The sample interval cannot produce representable frequencies.")
    taper = [0.5 - 0.5 * cos(2 * pi * i / segment) for i in range(segment)]
    for channel in (a, b):
        scale = max(map(abs, channel))
        if scale:
            channel[:] = [v / scale for v in channel]
    aa, bb, ab = [0.0] * step, [0.0] * step, [0j] * step
    for start in starts:
        spectra = []
        for channel in (a, b):
            chunk = channel[start:start + segment]
            mean = fmean(chunk)
            spectra.append(fft([(v - mean) * w for v, w in zip(chunk, taper, strict=True)], segment))
        x, y = spectra
        for i in range(step):
            ax, by = x[i + 1], y[i + 1]
            aa[i] += abs(ax)**2
            bb[i] += abs(by)**2
            ab[i] += ax.conjugate() * by
    floor_a, floor_b = max(aa) * 1e-24, max(bb) * 1e-24
    bins = []
    for i, (px, py, cross) in enumerate(zip(aa, bb, ab, strict=True)):
        row = {"frequency_hz": (i + 1) * resolution, "co_coherence": None, "quadrature_coherence": None,
               "magnitude_squared_coherence": None, "phase_deg": None}
        if px > floor_a and py > floor_b:
            value = cross / (sqrt(px) * sqrt(py))
            value /= max(1.0, abs(value))
            row.update(co_coherence=value.real, quadrature_coherence=value.imag,
                       magnitude_squared_coherence=abs(value)**2,
                       phase_deg=degrees(atan2(value.imag, value.real)) if abs(value) > 1e-12 else None)
        bins.append(row)
    resolved = [i for i, row in enumerate(bins) if row["co_coherence"] is not None]
    strongest = max(resolved, key=lambda i: sqrt(aa[i]) * sqrt(bb[i])) if resolved else None
    return {"schema_version": 1, "kind": "paired_wind_coherence", "source": source.strip(), "dataset_kind": kind,
            "probe_a_sha256": sha256(raw_a).hexdigest(), "probe_b_sha256": sha256(raw_b).hexdigest(),
            "separation_m": separation_m, "orientation": orientation, "sample_count": n,
            "first_time_s": times[0], "last_time_s": times[-1], "time_step_s": dt, "segment_samples": segment,
            "segment_duration_s": segment * dt, "overlap_samples": step, "segment_count": len(starts),
            "unused_tail_samples": n - starts[-1] - segment, "window": "periodic Hann", "detrend": "segment mean",
            "frequency_resolution_hz": resolution, "cross_spectrum": "conj(A) * B",
            "strongest_joint_power_bin": strongest, "bins": bins}
