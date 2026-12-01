"""Prepare a validated, locally referenced building surface in metres."""

from hashlib import sha256
from math import hypot, isfinite
from pathlib import Path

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
    normalized = [
        tuple(normalized_coordinates(vertex, origin, scale) for vertex in triangle)
        for triangle in triangles
    ]
    output_data = ascii_surface(normalized)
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
