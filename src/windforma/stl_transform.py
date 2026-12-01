"""Prepare a validated, locally referenced building surface in metres."""

from hashlib import sha256
import json
from math import hypot, isfinite
from pathlib import Path
import re
from typing import NamedTuple

from .stl import Triangle, decode_stl, triangle_normal
from .stl_topology import shell_topology


def ascii_surface(triangles: list[Triangle]) -> bytes:
    def values(point):
        return " ".join(format(value, ".17g") for value in point)

    records = ["solid windforma_building"]
    for triangle in triangles:
        normal = triangle_normal(triangle)
        magnitude = hypot(*normal)
        if not isfinite(magnitude) or magnitude == 0:
            raise ValueError("transformed STL contains a degenerate triangle")
        unit_normal = tuple(value / magnitude for value in normal)
        records.extend((f"  facet normal {values(unit_normal)}", "    outer loop"))
        records.extend(f"      vertex {values(vertex)}" for vertex in triangle)
        records.extend(("    endloop", "  endfacet"))
    records.append("endsolid windforma_building")
    return ("\n".join(records) + "\n").encode("ascii")


def normalized_coordinates(point, origin, scale: float) -> tuple:
    return tuple((value - shift) * scale for value, shift in zip(point, origin, strict=True))


def transform_surface(triangles: list[Triangle], origin: tuple, scale: float) -> bytes:
    return ascii_surface([tuple(normalized_coordinates(vertex, origin, scale) for vertex in face) for face in triangles])


def normalize_stl(source: Path, output: Path, scale: float) -> dict:
    if not isfinite(scale) or scale <= 0:
        raise ValueError("STL unit scale must be finite and positive")
    data = source.read_bytes()
    _, triangles = decode_stl(data)
    topology = shell_topology(triangles, scale)
    if not topology["outward_nonzero_shells"]:
        raise ValueError("normalization requires closed, outward STL shells; inspect with check-stl")

    coordinates = tuple(zip(*(point for triangle in triangles for point in triangle), strict=True))
    lower = tuple(min(axis) for axis in coordinates)
    upper = tuple(max(axis) for axis in coordinates)
    origin = ((lower[0] + upper[0]) / 2, (lower[1] + upper[1]) / 2, lower[2])
    output_data = transform_surface(triangles, origin, scale)
    with output.open("xb") as stream:
        stream.write(output_data)

    return {
        "source_sha256": sha256(data).hexdigest(),
        "output_sha256": sha256(output_data).hexdigest(),
        "output": str(output),
        "scale_to_metres": scale,
        "origin_in_source_units_xyz": origin,
        "triangles": len(triangles),
        "volumes_m3": [part["signed_volume_m3"] for part in topology["components"]],
    }
class CoordinateTransform(NamedTuple):
    scale: float
    origin: tuple[float, float, float]
    source_sha256: str
    target_sha256: str
    report_sha256: str


def read_coordinate_transform(path: Path) -> CoordinateTransform:
    raw = path.read_bytes()
    report = json.loads(raw)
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
    return CoordinateTransform(scale, tuple(origin), *fingerprints, sha256(raw).hexdigest())




def normalize_stl_context(source: Path, transform: Path, output: Path) -> dict:
    frame = read_coordinate_transform(transform)
    raw = source.read_bytes()
    _, triangles = decode_stl(raw)
    topology = shell_topology(triangles, frame.scale)
    if not topology["outward_nonzero_shells"]:
        raise ValueError("context normalization requires closed, outward STL shells")
    content = transform_surface(triangles, frame.origin, frame.scale)
    with output.open("xb") as stream:
        stream.write(content)
    return {
        "schema_version": 1, "kind": "normalized_stl_context", "output": str(output),
        "source_context_sha256": sha256(raw).hexdigest(), "output_context_sha256": sha256(content).hexdigest(),
        "target_stl_sha256": frame.target_sha256, "transform_sha256": frame.report_sha256,
        "scale_to_metres": frame.scale, "origin_in_source_units_xyz": frame.origin,
        "volumes_m3": [part["signed_volume_m3"] for part in topology["components"]],
    }
