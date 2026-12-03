"""Reproduce paired-wind coherency against SciPy on two pinned public datasets."""

import argparse
import csv
from datetime import datetime
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.signal import csd, welch
from scipy.signal.windows import hann

from windforma.wind_coherence import analyze_coherence


def verified(path: Path, digest: str) -> bytes:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"{path.name} differs from the pinned reference file.")
    return raw


def csv_record(t, velocity) -> bytes:
    stream = StringIO()
    np.savetxt(stream, np.column_stack((t, velocity)), delimiter=",", header="time_s,along_wind_m_s", comments="")
    return stream.getvalue().encode()


def verify_pair(t, a, b, separation, orientation, segment, source, kind) -> dict:
    report = analyze_coherence(csv_record(t, a), csv_record(t, b), source, kind, separation, orientation, segment)
    dt = (t[-1] - t[0]) / (len(t) - 1)
    options = dict(fs=1/dt, window=hann(segment, sym=False), nperseg=segment, noverlap=segment//2,
                   detrend="constant", scaling="density")
    freq, pab = csd(a, b, **options)
    _, paa = welch(a, **options)
    _, pbb = welch(b, **options)
    coherency = pab[1:] / np.sqrt(paa[1:] * pbb[1:])
    bins = report["bins"]
    np.testing.assert_allclose([row["frequency_hz"] for row in bins], freq[1:])
    for key, expected in (("co_coherence", coherency.real), ("quadrature_coherence", coherency.imag),
                          ("magnitude_squared_coherence", abs(coherency)**2)):
        np.testing.assert_allclose([row[key] for row in bins], expected, rtol=1e-9, atol=1e-10)
    phases = np.deg2rad([row["phase_deg"] for row in bins])
    angle_error = np.angle(np.exp(1j * (phases - np.angle(coherency))))
    np.testing.assert_allclose(angle_error, 0, atol=1e-10)
    return report


def m5(path: Path) -> dict:
    raw = verified(path, "24474bca522289f4949d4fba4da9c64c0e07cf6eafc38b793d0bdd27b90217b1")
    rows = list(csv.DictReader(StringIO(raw.decode(), newline="")))[:128]
    dates = [datetime.fromisoformat(row["Date"]) for row in rows]
    t = np.array([(date - dates[0]).total_seconds() for date in dates])
    vectors = []
    for height in (74, 119):
        speed = np.array([float(row[f"Speed (sonic_{height}m)"]) for row in rows])
        angle = np.deg2rad([float(row[f"Direction (sonic_{height}m)"]) for row in rows])
        vectors.append(-speed[:, None] * np.column_stack((np.sin(angle), np.cos(angle))))
    axis = np.mean(vectors, axis=(0, 1))
    axis /= np.linalg.norm(axis)
    return verify_pair(t, vectors[0] @ axis, vectors[1] @ axis, 45, "vertical", 32,
                       "NWTC M5, 74 m and 119 m sonics, 2012-12-01 00:00–21:10 MST, ten-minute records", "field")


def cheynet(path: Path) -> dict:
    raw = verified(path, "65552cd29ab8fc00161d758989cec013e084e2748a9e3225f94f5646d5f746e0")
    data = loadmat(BytesIO(raw), simplify_cells=True)
    separation = float(data["nodes"]["Y"][1] - data["nodes"]["Y"][0])
    return verify_pair(data["t"], data["u"][0], data["u"][1], separation, "lateral", 512,
                       "Cheynet simulated wind field, nodes N1 and N2 at 60 m", "synthetic")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("m5_csv", type=Path)
    parser.add_argument("cheynet_mat", type=Path)
    args = parser.parse_args()
    print(json.dumps([m5(args.m5_csv), cheynet(args.cheynet_mat)], indent=2, allow_nan=False))
