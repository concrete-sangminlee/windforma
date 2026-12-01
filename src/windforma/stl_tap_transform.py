"""Apply the same source-coordinate transformation to CAD and pressure taps."""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite
from pathlib import Path

from .pressure_taps import TAP_COORDINATES, parse_taps
from .stl_transform import normalized_coordinates, read_coordinate_transform


def normalize_stl_taps(source: Path, transform: Path, output: Path) -> dict:
    frame = read_coordinate_transform(transform)

    raw = source.read_bytes()
    text = raw.decode("utf-8-sig")
    observed = "observed_cp" in next(csv.reader(StringIO(text, newline="")), [])
    taps, observations = parse_taps(text, facade_required=False, observed=observed,
                                    coordinate_columns=("x", "y", "z"))
    table = StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    fields = ("id", *TAP_COORDINATES)
    writer.writerow((*fields, "observed_cp") if observed else fields)
    for identifier, _, point in taps:
        normalized = normalized_coordinates(point, frame.origin, frame.scale)
        if not all(map(isfinite, normalized)):
            raise ValueError(f"tap {identifier!r} has non-finite normalized coordinates")
        row = (identifier, *normalized)
        writer.writerow((*row, observations[identifier]) if observed else row)

    content = table.getvalue().encode("utf-8")
    with output.open("xb") as stream:
        stream.write(content)
    return {
        "schema_version": 1, "kind": "normalized_stl_pressure_taps", "tap_count": len(taps),
        "output": str(output), "source_taps_sha256": sha256(raw).hexdigest(),
        "output_taps_sha256": sha256(content).hexdigest(), "transform_sha256": frame.report_sha256,
        "source_stl_sha256": frame.source_sha256, "normalized_stl_sha256": frame.target_sha256,
        "scale_to_metres": frame.scale, "origin_in_source_units_xyz": list(frame.origin),
    }
