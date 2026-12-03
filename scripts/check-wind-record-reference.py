"""Compare the wind-record workflow against direct sums on Cheynet's simulated wind field."""

import argparse
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path

import numpy as np
from scipy.io import loadmat

from windforma.wind_record import analyze_wind_record


SOURCE_SHA256 = "65552cd29ab8fc00161d758989cec013e084e2748a9e3225f94f5646d5f746e0"


def direct_time(velocity: np.ndarray, dt: float) -> float:
    x = velocity - velocity.mean()
    energy = np.dot(x, x)
    previous, area = 1.0, 0.0
    for lag in range(1, len(x) // 4 + 1):
        current = np.dot(x[:-lag], x[lag:]) / energy
        if current <= 0:
            return area + 0.5 * dt * previous**2 / (previous - current)
        area += 0.5 * dt * (previous + current)
        previous = current
    raise ValueError("No autocorrelation zero within the comparison interval.")


def compare(path: Path) -> dict:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("The file does not match the pinned TurbulenceLengthScales example.")
    data = loadmat(BytesIO(raw), simplify_cells=True)
    t = data["t"]
    dt = (t[-1] - t[0]) / (len(t) - 1)
    window_samples = round(3 / dt)
    lengths = []
    for node, velocity, height in zip(data["nodes"]["name"], data["u"], data["nodes"]["Z"], strict=True):
        stream = StringIO()
        np.savetxt(stream, np.column_stack((t, velocity)), delimiter=",", header="time_s,along_wind_m_s", comments="")
        record = analyze_wind_record(stream.getvalue().encode(), f"Cheynet synthetic node {node}", "synthetic", height, 3)
        integral = direct_time(velocity, dt)
        maximum = np.convolve(velocity, np.ones(window_samples) / window_samples, mode="valid").max()
        expected = [velocity.mean(), velocity.std() / velocity.mean(), integral, velocity.mean() * integral, maximum]
        actual = [record["mean_speed_m_s"], record["turbulence_intensity"], record["integral_time_s"],
                  record["longitudinal_length_m"], record["maximum_window_mean"]["speed_m_s"]]
        np.testing.assert_allclose(actual, expected, rtol=1e-9, atol=1e-10, err_msg=str(node))
        lengths.append(record["longitudinal_length_m"])
    return {"source_sha256": SOURCE_SHA256, "dataset_kind": "synthetic", "nodes": len(lengths),
            "samples_per_node": len(t), "time_step_s": float(dt), "length_m_minimum": min(lengths),
            "length_m_median": float(np.median(lengths)), "length_m_maximum": max(lengths)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mat", type=Path, help="path to the upstream data.mat")
    print(json.dumps(compare(parser.parse_args().mat), indent=2, allow_nan=False))
