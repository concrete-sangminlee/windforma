"""Read and measure triangle geometry from ASCII or binary STL files."""

from hashlib import sha256
from itertools import chain
from math import fsum, hypot, isfinite
from pathlib import Path
import struct


Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]
RECORD = struct.Struct("<12fH")


def read_ascii(data: bytes) -> list[Triangle]:
    try:
        lines = [line.split() for line in data.decode("utf-8-sig").splitlines() if line.strip()]
    except UnicodeError as error:
        raise ValueError("STL is neither a complete binary file nor readable ASCII") from error

    def consume(keyword: tuple[str, ...]) -> list[str]:
        nonlocal index
        if index >= len(lines) or tuple(lines[index][:len(keyword)]) != keyword:
            raise ValueError(f"expected {' '.join(keyword)} in ASCII STL record {index + 1}")
        line = lines[index]
        index += 1
        return line[len(keyword):]

    index = 0
    triangles = []
    while index < len(lines):
        consume(("solid",))
        while index < len(lines) and lines[index][0] == "facet":
            normal = consume(("facet", "normal"))
            if len(normal) != 3 or not all(isfinite(float(value)) for value in normal):
                raise ValueError("invalid ASCII STL facet normal")
            if consume(("outer", "loop")):
                raise ValueError("unexpected fields after ASCII STL outer loop")
            points = tuple(tuple(map(float, consume(("vertex",)))) for _ in range(3))
            if any(len(point) != 3 for point in points):
                raise ValueError("invalid ASCII STL vertex")
            if consume(("endloop",)) or consume(("endfacet",)):
                raise ValueError("unexpected fields at end of ASCII STL facet")
            triangles.append(points)
        consume(("endsolid",))
    return triangles


def decode_stl(data: bytes) -> tuple[str, list[Triangle]]:
    if len(data) >= 84 and 84 + RECORD.size * struct.unpack_from("<I", data, 80)[0] == len(data):
        triangles = [
            (values[3:6], values[6:9], values[9:12])
            for values in RECORD.iter_unpack(memoryview(data)[84:])
        ]
        encoding = "binary"
    else:
        triangles = read_ascii(data)
        encoding = "ascii"
    if not triangles or not all(isfinite(value) for triangle in triangles for point in triangle for value in point):
        raise ValueError("STL must contain at least one triangle with finite vertex coordinates")
    return encoding, triangles


def triangle_normal(triangle: Triangle) -> Point:
    a, b, c = triangle
    ux, uy, uz = (end - start for start, end in zip(a, b, strict=True))
    vx, vy, vz = (end - start for start, end in zip(a, c, strict=True))
    return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx


def triangle_area(triangle: Triangle) -> float:
    return hypot(*triangle_normal(triangle)) / 2


def vertex_bounds(triangles: list[Triangle]) -> tuple[Point, Point]:
    points = chain.from_iterable(triangles)
    first = next(points, None)
    if first is None:
        return (), ()
    min_x, min_y, min_z = max_x, max_y, max_z = first
    for x, y, z in points:
        if x < min_x:
            min_x = x
        elif x > max_x:
            max_x = x
        if y < min_y:
            min_y = y
        elif y > max_y:
            max_y = y
        if z < min_z:
            min_z = z
        elif z > max_z:
            max_z = z
    return (min_x, min_y, min_z), (max_x, max_y, max_z)


def inspect_stl(path: Path, scale_to_metres: float) -> dict:
    if not isfinite(scale_to_metres) or scale_to_metres <= 0:
        raise ValueError("STL unit scale must be finite and positive")
    data = path.read_bytes()
    encoding, triangles = decode_stl(data)
    lower, upper = (tuple(value * scale_to_metres for value in point) for point in vertex_bounds(triangles))
    areas = [triangle_area(triangle) for triangle in triangles]
    area = fsum(areas) * scale_to_metres**2
    if not all(map(isfinite, (*lower, *upper, area))):
        raise ValueError("scaled STL geometry is outside the numeric range")
    return {
        "schema_version": 1,
        "source_sha256": sha256(data).hexdigest(),
        "encoding": encoding,
        "scale_to_metres": scale_to_metres,
        "triangles": len(triangles),
        "zero_area_triangles": sum(value == 0 for value in areas),
        "bounds_min_xyz_m": lower,
        "bounds_max_xyz_m": upper,
        "surface_area_m2": area,
    }
