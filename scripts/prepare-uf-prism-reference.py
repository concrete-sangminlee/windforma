"""Build the along-wind force reference from the pinned UF pressure record in WE-UQ."""

import argparse
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path

import numpy as np
from scipy.io import loadmat

from windforma.transient_force_benchmark import COEFFICIENT, COLUMNS, TIME_BASIS


SOURCE = ("https://github.com/NHERI-SimCenter/WE-UQ/blob/2e6a617135111e618f0622ae3ee051e0c93e7d8b/"
          "Examples/weuq-0016/src/CpSimCenter.mat")
SOURCE_SHA256 = "8b376c5dc49d4b3a39f4d0fbea1fa3c6be6489ce2b6e97988470737bf2cb8f78"


def grid_widths(coordinates: set[float], span: float) -> dict[float, float]:
    axis = sorted(coordinates)
    if not axis or not 0 < axis[0] <= axis[-1] < span:
        raise ValueError("pressure taps must be inside the rectangular face")
    edges = [0.0, *((a + b) / 2 for a, b in zip(axis, axis[1:])), span]
    return {origin: hi - lo for origin, lo, hi in zip(axis, edges[:-1], edges[1:], strict=True)}


def face_mean(taps: list[dict], pressure: dict, face: int, span: float, height: float) -> np.ndarray:
    coordinates = {(round(tap["xLoc"], 12), round(tap["yLoc"], 12)): tap["id"]
                   for tap in taps if tap["face"] == face}
    horizontal = grid_widths({x for x, _ in coordinates}, span)
    vertical = grid_widths({y for _, y in coordinates}, height)
    if len(horizontal) * len(vertical) != len(coordinates) or len(coordinates) != 130:
        raise ValueError(f"face {face} is missing rectangular tap grid points")
    area_fraction = [horizontal[x] * vertical[y] / (span * height) for x, y in coordinates]
    face_pressure = np.array([pressure[identifier] for identifier in coordinates.values()], dtype=np.float64)
    if face_pressure.shape != (130, 20_000) or not np.isfinite(face_pressure).all():
        raise ValueError(f"face {face} does not contain the expected finite pressure samples")
    return np.einsum("i,ij->j", area_fraction, face_pressure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mat_file", type=Path, help="pinned CpSimCenter.mat from WE-UQ example weuq-0016")
    parser.add_argument("output", type=Path, help="new output directory")
    args = parser.parse_args()
    raw = args.mat_file.read_bytes()
    if sha256(raw).hexdigest() != SOURCE_SHA256:
        parser.error("CpSimCenter.mat differs from the pinned source checksum")
    data = loadmat(BytesIO(raw), simplify_cells=True)
    pressure = {row["id"]: row["data"] for row in data["pressureCoefficients"]}
    span, height = data["depth"], data["height"]
    windward = face_mean(data["tapLocations"], pressure, 1, span, height)
    leeward = face_mean(data["tapLocations"], pressure, 3, span, height)
    dt = 1 / data["frequency"]
    csv_buffer = StringIO(newline="")
    writer = csv.writer(csv_buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows((f"{index * dt:.7f}", f"{value:.12g}") for index, value in enumerate(windward - leeward, 1))
    csv_bytes = csv_buffer.getvalue().encode("utf-8")
    record = {
        "schema_version": 1, "time_basis": TIME_BASIS, "coefficient_definition": COEFFICIENT,
        "source_kind": "wind_tunnel", "source": f"Duarte et al. (2023), UF NHERI data via {SOURCE}",
        "source_data_sha256": SOURCE_SHA256, "series_sha256": sha256(csv_bytes).hexdigest(), "time_step_s": dt,
        "conditions": {"width_m": data["breadth"], "depth_m": span, "height_m": height, "wind_from_deg": 270,
                       "reference_speed_m_s": data["windSpeed"], "reference_height_m": height},
        "reduction": {"windward_face": 1, "leeward_face": 3, "taps_per_face": 130, "samples": len(windward),
                      "weighting": "midpoint_partition_area"},
    }
    args.output.mkdir(parents=True)
    (args.output / "along-wind-force.csv").write_bytes(csv_bytes)
    (args.output / "reference.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
