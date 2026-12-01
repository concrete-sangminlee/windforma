"""Read ASCII polygon boundary data from OpenFOAM VTK exports."""

from math import isfinite
from pathlib import Path
from xml.etree import ElementTree


def ascii_values(parent, path, convert, source):
    item = parent.find(path)
    if item is None or item.get("format") != "ascii" or not item.text:
        raise ValueError(f"missing ASCII array {path} in {source}")
    return [convert(value) for value in item.text.split()]


def polydata(path: Path, iteration: int):
    """Read oriented polygon vertices from a VTK boundary patch."""
    surface = ElementTree.parse(path)
    time, = ascii_values(surface, "./PolyData/FieldData/DataArray[@Name='TimeValue']", float, path)
    if time != iteration:
        raise ValueError(f"unexpected solver iteration in {path}")

    piece = surface.find("./PolyData/Piece")
    if piece is None:
        raise ValueError(f"missing surface geometry in {path}")
    xyz = ascii_values(piece, "./Points/DataArray", float, path)
    points = list(zip(xyz[0::3], xyz[1::3], xyz[2::3], strict=True))
    indices = ascii_values(piece, "./Polys/DataArray[@Name='connectivity']", int, path)
    offsets = ascii_values(piece, "./Polys/DataArray[@Name='offsets']", int, path)

    if (len(points) != int(piece.get("NumberOfPoints", "-1"))
            or not offsets or len(offsets) != int(piece.get("NumberOfPolys", "-1"))
            or offsets[-1] != len(indices)
            or any(end - start < 3 for start, end in zip([0, *offsets[:-1]], offsets, strict=True))
            or not all(0 <= index < len(points) for index in indices)
            or not all(map(isfinite, xyz))):
        raise ValueError(f"inconsistent polygon surface data in {path}")

    polygons = [
        [points[index] for index in indices[start:end]]
        for start, end in zip([0, *offsets[:-1]], offsets, strict=True)
    ]
    return piece, polygons


def rectangular_surface(path: Path, iteration: int):
    """Measure a VTK patch of axis-aligned rectangular cells."""
    piece, polygons = polydata(path, iteration)
    geometry = []
    for corners in polygons:
        if len(corners) != 4:
            raise ValueError(f"expected four vertices on each rectangular face in {path}")
        coords = list(zip(*corners))
        center = tuple(sum(axis) / 4 for axis in coords)
        bounds = tuple((min(axis), max(axis)) for axis in coords)
        spans = sorted(high - low for low, high in bounds)
        area = spans[1] * spans[2]
        if spans[0] != 0 or not isfinite(area) or area <= 0:
            raise ValueError(f"nonrectangular or degenerate face in {path}")
        geometry.append((center, bounds, area))
    return piece, geometry


def surface_field(piece, name: str, count: int, components: int, path: Path) -> list[float]:
    values = ascii_values(piece, f"./CellData/DataArray[@Name='{name}']", float, path)
    if len(values) != count * components or not all(map(isfinite, values)):
        raise ValueError(f"invalid {name} cell data in {path}")
    return values
