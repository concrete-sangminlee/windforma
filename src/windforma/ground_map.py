"""Assign a georeferenced aerodynamic roughness raster to native ground patch faces."""

import csv
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
from math import cos, floor, isfinite, radians, sin
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .stl_mesh_report import read_boundary_inventory


MAP_FILE = "ground-map.json"
FACES_FILE = "ground-faces.csv"
FIELD_FILE = "constant/windforma/groundZ0"
MAP_LIMIT = 16 * 1024 * 1024


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def number(value) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class GroundMap:
    source: str
    version: str
    crs: str
    case_origin: tuple
    southwest: tuple
    angle: float
    size: float
    rows: list

    @classmethod
    def parse(cls, raw: bytes):
        if len(raw) > MAP_LIMIT:
            raise ValueError("The roughness map exceeds 16 MiB.")
        data = json.loads(raw)
        keys = {"schema_version", "source", "version", "crs", "case_origin_en_m", "southwest_en_m",
                "case_to_grid_deg", "cell_size_m", "z0_m_south_to_north"}
        if not isinstance(data, dict) or set(data) != keys or type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("Use the version 1 ground-map schema and its named fields.")
        if any(not isinstance(data[k], str) or not data[k].strip() or len(data[k]) > 300 for k in ("source", "version")):
            raise ValueError("Specify a map source and version (up to 300 characters each).")
        crs = data["crs"]
        match = re.fullmatch(r"EPSG:(\d{5}|\d{4})", crs) if isinstance(crs, str) else None
        code = int(match[1]) if match else 0
        if not (32601 <= code <= 32660 or 32701 <= code <= 32760 or code in (5179, 5181, 5186)):
            raise ValueError("Use a supported projected metric CRS (WGS 84 UTM, EPSG:5179, 5181 or 5186).")
        for key in ("case_origin_en_m", "southwest_en_m"):
            if not isinstance(data[key], list) or len(data[key]) != 2 or not all(map(number, data[key])):
                raise ValueError(f"{key} must contain finite easting and northing in metres.")
        size, angle = data["cell_size_m"], data["case_to_grid_deg"]
        if not number(size) or size <= 0 or not number(angle) or abs(angle) > 360:
            raise ValueError("Provide a positive cell size and a rotation between -360 and 360 degrees.")
        rows = data["z0_m_south_to_north"]
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]:
            raise ValueError("The ground map needs a rectangular grid of z0 values in metres.")
        if len(rows) * len(rows[0]) > 1_000_000:
            raise ValueError("The ground map exceeds one million raster cells.")
        for row in rows:
            if not isinstance(row, list) or len(row) != len(rows[0]):
                raise ValueError("All ground-map rows must have the same length.")
            if any(z is not None and (not number(z) or z <= 0) for z in row):
                raise ValueError("Roughness lengths must be positive and finite. Use null for masked cells.")
        return cls(data["source"], data["version"], crs, tuple(data["case_origin_en_m"]), tuple(data["southwest_en_m"]),
                   angle, size, rows)


def map_ground(case: Path, grid: GroundMap, raw: bytes) -> dict:
    patch = read_boundary_inventory(case / "constant/polyMesh/boundary").get("ground", {})
    count = patch.get("faces", 0)
    if patch.get("type") != "wall" or not count:
        raise ValueError("A nonempty ground wall patch is required.")
    if grid.angle % 90 == 0:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(grid.angle // 90) % 4]
    else:
        c, s = cos(radians(grid.angle)), sin(radians(grid.angle))
    cells = set()
    min_z0, max_z0 = float("inf"), 0.0
    row_count, col_count = len(grid.rows), len(grid.rows[0])
    stride = max(1, (max(row_count, col_count) + 23) // 24)
    preview = [[None] * ((col_count + stride - 1) // stride) for _ in range((row_count + stride - 1) // stride)]
    with TemporaryDirectory(dir=case) as temp:
        staging = Path(temp)
        mapping = staging / FACES_FILE
        field = staging / "groundZ0"
        with ((case / "ground-centres.foam").open(encoding="ascii") as centres, mapping.open("w", newline="") as out,
              field.open("w", encoding="ascii") as wall):
            wall.write(f"z0 nonuniform List<scalar> {count}\n(\n")
            if (centres.readline().strip() != "nonuniform List<vector>" or int(centres.readline()) != count
                    or centres.readline().strip() != "("):
                raise ValueError("Ground face centres differ from the checked patch inventory.")
            writer = csv.writer(out)
            writer.writerow(("patch_face", "x_m", "y_m", "easting_m", "northing_m", "row_from_south", "column_from_west", "z0_m"))
            for index in range(count):
                line = centres.readline().strip()
                if not line.startswith("(") or not line.endswith(")"):
                    raise ValueError("Invalid OpenFOAM ground face centre.")
                x, y, z = map(float, line[1:-1].split())
                if not all(map(isfinite, (x, y, z))) or abs(z) > 1e-8:
                    raise ValueError("The roughness map requires finite face centres on level ground at z=0.")
                easting = grid.case_origin[0] + c*x - s*y
                northing = grid.case_origin[1] + s*x + c*y
                col = floor((easting - grid.southwest[0]) / grid.size)
                row = floor((northing - grid.southwest[1]) / grid.size)
                if not (0 <= row < len(grid.rows) and 0 <= col < len(grid.rows[0])):
                    raise ValueError(f"Ground face {index} is outside the map at ({easting:g}, {northing:g}) m.")
                value = grid.rows[row][col]
                if value is None:
                    raise ValueError(f"Ground face {index} maps to a masked cell at row {row}, column {col}.")
                wall.write(f"{value}\n")
                min_z0, max_z0 = min(min_z0, value), max(max_z0, value)
                cells.add((row, col))
                bucket = preview[row // stride]
                slot = col // stride
                bucket[slot] = value if bucket[slot] is None else max(bucket[slot], value)
                writer.writerow((index, x, y, easting, northing, row, col, value))
            if centres.read().strip() != ")":
                raise ValueError("Unexpected data after the ground face list.")
            wall.write(");\n")
        mapping.replace(case / FACES_FILE)
        field.replace(case / FIELD_FILE)
    return {"source": grid.source, "version": grid.version, "crs": grid.crs, "case_origin_en_m": grid.case_origin,
            "southwest_en_m": grid.southwest, "case_to_grid_deg": grid.angle, "cell_size_m": grid.size,
            "rows": len(grid.rows), "columns": len(grid.rows[0]), "sampled_cells": len(cells), "ground_faces": count,
            "min_z0_m": min_z0, "max_z0_m": max_z0, "sampling": "ground face centre; south-to-north rows",
            "building_treatment": "empty domain; no explicit buildings; masked ground cells rejected",
            "preview_max_z0_m_south_to_north": preview, "preview_stride_cells": stride,
            "map_sha256": sha256(raw).hexdigest(), "mapping_sha256": digest(case / FACES_FILE),
            "field_sha256": digest(case / FIELD_FILE)}


def terrain_identity(case: Path, summary: dict) -> dict | None:
    terrain = summary.get("ground_roughness")
    if terrain is None:
        if (case / MAP_FILE).exists() or (case / FIELD_FILE).exists():
            raise ValueError("Mapped ground files have no matching solved roughness record.")
        return None
    identity = {}
    for name, key in ((MAP_FILE, "map_sha256"), (FACES_FILE, "mapping_sha256"), (FIELD_FILE, "field_sha256")):
        if not isinstance(terrain, dict) or terrain.get(key) != digest(case / name):
            raise ValueError(f"{name} differs from the ground roughness recorded at solve time.")
        identity[key] = terrain[key]
    return identity
