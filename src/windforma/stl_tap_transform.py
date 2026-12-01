"""Apply the same source-coordinate transformation to CAD and pressure taps."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import isfinite
from pathlib import Path
import re

from .pressure_taps import TAP_COORDINATES, parse_taps
from .stl_transform import normalized_coordinates


def normalize_stl_taps(source: Path, transform: Path, output: Path) -> dict:
    transform_bytes = transform.read_bytes()
    report = json.loads(transform_bytes)
    if not isinstance(report, dict):
        raise ValueError("expected a normalize-stl JSON report")
    scale, origin = report.get("scale_to_metres"), report.get("origin_in_source_units_xyz")
    if type(scale) not in (int, float) or not isfinite(scale) or scale <= 0:
        raise ValueError("STL normalization report needs a positive finite scale")
    if (not isinstance(origin, list) or len(origin) != 3
            or any(type(value) not in (int, float) or not isfinite(value) for value in origin)):
        raise ValueError("STL normalization report needs three finite origin coordinates")
    fingerprints = (report.get("source_sha256"), report.get("output_sha256"))
    if any(not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{64}", item) for item in fingerprints):
        raise ValueError("STL normalization report needs source and output digests")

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
        normalized = normalized_coordinates(point, origin, scale)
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
        "output_taps_sha256": sha256(content).hexdigest(), "transform_sha256": sha256(transform_bytes).hexdigest(),
        "source_stl_sha256": fingerprints[0], "normalized_stl_sha256": fingerprints[1],
        "scale_to_metres": scale, "origin_in_source_units_xyz": origin,
    }
