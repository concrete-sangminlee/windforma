"""Send solved wall surfaces and face pressures to the 3D viewer."""

import csv
from math import isfinite, sqrt
from pathlib import Path
from xml.etree import ElementTree

from .config import Job
from .mesh import FACADES, horizontal_axis, outer_patch
from .stl import decode_stl
from .surface import ascii_values, surface_field
from .surface_preview import preview_folder


SURFACE_LIMIT = 96 * 1024 * 1024
STL_LIMIT = 32 * 1024 * 1024
PRESSURE_LIMIT = 64 * 1024 * 1024
FACE_LIMIT = 400_000
LABELS = {"building": "Target building", "context": "Surroundings", "roof": "Roof", "east": "East facade",
          "west": "West facade", "north": "North facade", "south": "South facade"}
DOMAIN_SIDES = {"x_low": (-1, 0, 0), "x_high": (1, 0, 0), "y_low": (0, -1, 0), "y_high": (0, 1, 0)}


def regular_file(path: Path) -> bool:
    return not path.is_symlink() and path.is_file()


def exported_surface(case: Path, name: str) -> Path | None:
    folder = case / "VTK"
    if folder.is_dir() and not folder.is_symlink():
        paths = sorted(path for path in folder.rglob(f"{name}.vtp")
                       if regular_file(path) and path.resolve().is_relative_to(case.resolve()))
        return paths[-1] if paths else None
    path = case / f"{name}.vtp"
    return path if regular_file(path) else None


def polygon_surface(path: Path) -> dict:
    return piece_surface(surface_piece(path), path)


def surface_piece(path: Path, iteration: int | None = None):
    if path.stat().st_size > SURFACE_LIMIT:
        raise ValueError("The surface export exceeds the 96 MiB viewer limit.")
    surface = ElementTree.parse(path)
    if iteration is not None and ascii_values(surface, "./PolyData/FieldData/DataArray[@Name='TimeValue']", float, path) != [iteration]:
        raise ValueError("The surface sample belongs to another iteration.")
    piece = surface.find("./PolyData/Piece")
    if piece is None:
        raise ValueError("The surface export has no polygon geometry.")
    return piece


def piece_surface(piece, path: Path) -> dict:
    points = ascii_values(piece, "./Points/DataArray", float, path)
    polys = ascii_values(piece, "./Polys/DataArray[@Name='connectivity']", int, path)
    offsets = ascii_values(piece, "./Polys/DataArray[@Name='offsets']", int, path)
    count = len(points) // 3
    if (len(points) % 3 or not offsets or offsets[-1] != len(polys) or len(offsets) > FACE_LIMIT
            or not all(map(isfinite, points)) or not all(0 <= index < count for index in polys)):
        raise ValueError("The surface export is inconsistent or too large for the viewer.")
    sizes = [end - start for start, end in zip([0, *offsets[:-1]], offsets, strict=True)]
    if min(sizes) < 3:
        raise ValueError("The surface export contains a degenerate face.")
    return {"points": [round(value, 4) for value in points], "polys": polys,
            "sizes": sizes[0] if len(set(sizes)) == 1 else sizes, "face_count": len(sizes)}


def triangle_surface(path: Path) -> dict:
    with path.open("rb") as stream:
        data = stream.read(STL_LIMIT + 1)
    if len(data) > STL_LIMIT:
        raise ValueError("The STL exceeds the 32 MiB viewer limit.")
    _, triangles = decode_stl(data)
    if not triangles or len(triangles) > FACE_LIMIT:
        raise ValueError("The STL has no faces or exceeds the viewer face limit.")
    lookup: dict[tuple, int] = {}
    points: list[float] = []
    polys: list[int] = []
    for triangle in triangles:
        for point in triangle:
            key = tuple(round(value, 4) for value in point)
            index = lookup.get(key)
            if index is None:
                index = lookup[key] = len(lookup)
                points.extend(key)
            polys.append(index)
    return {"points": points, "polys": polys, "sizes": 3, "face_count": len(triangles)}


def box_surfaces(width: float, depth: float, height: float) -> list[dict]:
    x, y = width / 2, depth / 2
    corners = {
        "south": ((-x, -y, 0), (x, -y, 0), (x, -y, height), (-x, -y, height)),
        "east": ((x, -y, 0), (x, y, 0), (x, y, height), (x, -y, height)),
        "north": ((x, y, 0), (-x, y, 0), (-x, y, height), (x, y, height)),
        "west": ((-x, y, 0), (-x, -y, 0), (-x, -y, height), (-x, y, height)),
        "roof": ((-x, -y, height), (x, -y, height), (x, y, height), (-x, y, height)),
    }
    return [{"id": name, "label": LABELS[name], "role": "target", "points": [value for point in corners[name] for value in point],
             "polys": [0, 1, 2, 3], "sizes": 4, "face_count": 1} for name in FACADES]


def face_pressures(path: Path, counts: dict[str, int]) -> dict[str, dict] | None:
    if not regular_file(path) or path.stat().st_size > PRESSURE_LIMIT:
        return None
    values = {name: {"cp": [], "pressure_pa": [], "face_centres": [], "csv_rows": []} for name in counts}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for number, row in enumerate(csv.DictReader(stream), 1):
            name = row.get("facade", next(iter(counts)))
            target = values.get(name)
            if target is None:
                return None
            try:
                index, cp, pressure = int(row["face_index"]), float(row["cp"]), float(row["pressure_pa"])
                centre = [float(row[key]) for key in ("x_m", "y_m", "z_m")]
            except (KeyError, TypeError, ValueError):
                return None
            if index != len(target["cp"]) or not all(isfinite(value) for value in (cp, pressure, *centre)):
                return None
            target["cp"].append(cp)
            target["pressure_pa"].append(pressure)
            target["face_centres"] += centre
            target["csv_rows"].append(number)
    if any(len(values[name]["cp"]) != count for name, count in counts.items()):
        return None
    for item in values.values():
        item["pressure_file"] = path.name
        if item["csv_rows"] == list(range(1, len(item["cp"]) + 1)):
            del item["csv_rows"]
    return values


def sample_patches(path: Path) -> dict | None:
    if not regular_file(path) or path.stat().st_size > PRESSURE_LIMIT:
        return None
    points, values, pressures, centres = [], [], [], []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for count, row in enumerate(csv.DictReader(stream)):
            if count >= FACE_LIMIT:
                return None
            try:
                centre = [float(row[key]) for key in ("x_m", "y_m", "z_m")]
                area = [float(row[key]) for key in ("area_x_m2", "area_y_m2", "area_z_m2")]
                cp, pressure = float(row["cp"]), float(row["pressure_pa"])
            except (KeyError, TypeError, ValueError):
                return None
            size = sqrt(sum(value * value for value in area))
            if not size > 0 or not all(isfinite(value) for value in (*centre, *area, cp, pressure)):
                return None
            normal = [value / size for value in area]
            helper = (0., 0., 1.) if abs(normal[2]) < 0.9 else (1., 0., 0.)
            first = [helper[1] * normal[2] - helper[2] * normal[1], helper[2] * normal[0] - helper[0] * normal[2],
                     helper[0] * normal[1] - helper[1] * normal[0]]
            length = sqrt(sum(value * value for value in first))
            first = [value / length for value in first]
            second = [normal[1] * first[2] - normal[2] * first[1], normal[2] * first[0] - normal[0] * first[2],
                      normal[0] * first[1] - normal[1] * first[0]]
            half = 0.47 * sqrt(size)
            lift = max(0.02, 0.02 * half)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                points += [centre[k] + lift * normal[k] + half * (a * first[k] + b * second[k]) for k in range(3)]
            values.append(cp)
            pressures.append(pressure)
            centres += centre
    if not values:
        return None
    return {"points": points, "polys": list(range(4 * len(values))), "sizes": 4, "face_count": len(values), "cp": values,
            "pressure_pa": pressures, "face_centres": centres, "pressure_file": path.name, "source": "samples"}


def part(case: Path, name: str, role: str, notes: list[str]) -> dict | None:
    stl = case / "constant" / "triSurface" / f"{name}.stl"
    exported = exported_surface(case, name)
    surface = None
    if exported is not None:
        try:
            surface = {**polygon_surface(exported), "source": "openfoam"}
        except (OSError, ValueError, ElementTree.ParseError) as error:
            notes.append(f"{LABELS.get(name, name)}: {error}")
    if surface is None and regular_file(stl) and not stl.parent.is_symlink():
        try:
            surface = {**triangle_surface(stl), "source": "stl"}
        except (OSError, ValueError) as error:
            notes.append(f"{LABELS.get(name, name)}: {error}")
    if surface is None:
        return None
    return {"id": name, "label": LABELS.get(name, name), "role": role, **surface}


def live_surface(case: Path, iteration: int, *, geometry: bool = True) -> dict:
    job = Job.read_case(case)
    folder = preview_folder(case)
    names = ("building", "context") if regular_file(case / "stl-mesh.json") else FACADES
    density, reference = job.wind.air_density_kg_m3, job.wind.dynamic_pressure_pa
    parts = []
    for name in names:
        path = None if folder is None else folder / str(iteration) / f"{name}.vtp"
        if path is None or path.parent.is_symlink() or not regular_file(path):
            if name == "context":
                continue
            raise FileNotFoundError("This pressure sample is no longer stored.")
        try:
            piece = surface_piece(path, iteration)
        except ElementTree.ParseError as error:
            raise ValueError("This pressure sample could not be read.") from error
        surface = piece_surface(piece, path)
        pressures = [density * value for value in surface_field(piece, "p", surface["face_count"], 1, path)]
        item = {"id": name, "face_count": surface["face_count"], "cp": [round(value / reference, 5) for value in pressures],
                "pressure_pa": [round(value, 3) for value in pressures]}
        if geometry:
            item.update(surface, label=LABELS[name], role="context" if name == "context" else "target", source="openfoam")
        parts.append(item)
    return {"iteration": iteration, "iterations": job.solver.iterations, "parts": parts}


def flow_domain(job: Job) -> dict:
    building = job.building
    towards_x, towards_y = job.wind.direction
    xs, _, _ = horizontal_axis(building.width_m, building.height_m, towards_x, job.solver.cells_per_height, domain=job.domain)
    ys, _, _ = horizontal_axis(building.depth_m, building.height_m, towards_y, job.solver.cells_per_height, domain=job.domain)
    return {"low": [xs[0], ys[0], 0.0], "high": [xs[-1], ys[-1], building.height_m * (1 + job.domain.above_roof_h)],
            "patches": {side: outer_patch(offset, job.wind.direction) for side, offset in DOMAIN_SIDES.items()}}


def surface_scene(case: Path) -> dict:
    notes: list[str] = []
    parts = []
    try:
        job = Job.read_case(case)
    except (OSError, ValueError, OverflowError, RecursionError):
        job = None
    target = part(case, "building", "target", notes)
    if target is not None:
        parts.append(target)
        context = part(case, "context", "context", notes)
        if context is not None:
            parts.append(context)
        for item in list(parts):
            path = case / f'{item["id"]}_pressure.csv'
            try:
                if item["source"] == "openfoam":
                    pressures = face_pressures(path, {item["id"]: item["face_count"]})
                    if pressures is not None:
                        item.update(pressures[item["id"]])
                    elif item["role"] == "target":
                        notes.append("Face pressures do not match the exported surface, so the map is hidden.")
                else:
                    samples = sample_patches(path)
                    if samples is not None:
                        parts.append({"id": f'{item["id"]}-samples', "label": item["label"], "role": item["role"], **samples})
            except (OSError, ValueError, csv.Error):
                continue
    elif job is not None:
        exported = {name: exported_surface(case, name) for name in FACADES}
        if all(exported.values()):
            try:
                parts = [{"id": name, "label": LABELS[name], "role": "target", "source": "openfoam", **polygon_surface(path)}
                         for name, path in exported.items()]
                pressures = face_pressures(case / "facade_pressure.csv", {item["id"]: item["face_count"] for item in parts})
            except (OSError, ValueError, csv.Error, ElementTree.ParseError) as error:
                notes.append(str(error))
                parts, pressures = [], None
            if pressures is not None:
                for item in parts:
                    item.update(pressures[item["id"]])
            elif parts:
                notes.append("Face pressures do not match the exported surface, so the map is hidden.")
        if not parts:
            building = job.building
            parts = [{**item, "source": "inputs"} for item in box_surfaces(building.width_m, building.depth_m, building.height_m)]
    if not parts:
        raise ValueError("This case has no surface to display.")
    scene = {"units": "m", "parts": parts, "notes": notes,
             "has_pressure": any("cp" in item for item in parts if item["role"] == "target")}
    if job is not None:
        wind = job.wind
        scene["wind"] = {"from_deg": wind.from_deg, "towards_xy": wind.direction, "reference_speed_m_s": wind.reference_speed_m_s,
                         "reference_height_m": wind.reference_height_m, "dynamic_pressure_pa": wind.dynamic_pressure_pa}
        scene["building"] = {"height_m": job.building.height_m}
        scene["domain"] = flow_domain(job)
    return scene
