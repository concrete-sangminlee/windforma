"""Sample the CFD facade result at physical pressure-tap coordinates."""

from bisect import bisect_left, bisect_right
import csv
from hashlib import sha256
from io import StringIO
from itertools import accumulate
from math import fsum, isfinite, sqrt
from pathlib import Path

from .config import Job
from .mesh import FACADES
from .results import pressure_cells


TAP_COORDINATES = ("x_m", "y_m", "z_m")


def parse_taps(text: str, *, observed: bool = False, facade_required: bool = True,
               coordinate_columns: tuple[str, str, str] = TAP_COORDINATES) -> tuple[list, dict]:
    taps = []
    seen = set()
    observations = {}
    columns = ("id", "facade", *coordinate_columns) if facade_required else ("id", *coordinate_columns)
    if observed:
        columns += ("observed_cp",)
    reader = csv.DictReader(StringIO(text, newline=""))
    if reader.fieldnames is None or not set(columns).issubset(reader.fieldnames):
        raise ValueError(f"tap CSV must contain columns: {', '.join(columns)}")
    if len(reader.fieldnames) != len(set(reader.fieldnames)):
        raise ValueError("tap CSV contains duplicate column names")
    for row in reader:
        try:
            identifier = row["id"].strip()
            facade = row["facade"].strip() if facade_required else None
            coords = tuple(float(row[name]) for name in coordinate_columns)
            cp = float(row["observed_cp"]) if observed else 0.0
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"invalid tap record on line {reader.line_num}") from error
        if (not identifier or identifier in seen or (facade_required and facade not in FACADES)
                or not all(map(isfinite, (*coords, cp)))):
            raise ValueError(f"invalid or duplicate tap on line {reader.line_num}")
        taps.append((identifier, facade, coords))
        seen.add(identifier)
        if observed:
            observations[identifier] = cp
    if not taps:
        raise ValueError("tap CSV contains no samples")
    return taps, observations


def read_taps(path: Path) -> list[tuple[str, str, tuple[float, ...]]]:
    return parse_taps(path.read_text(encoding="utf-8-sig"))[0]


def sample_taps(directory: Path, file: Path) -> dict:
    return sample_coordinates(directory, read_taps(file))


class FacadeIndex:
    def __init__(self, faces: list, tolerance: float):
        self.tolerance = tolerance
        self.axis = max(range(3), key=lambda axis: len({bounds[axis][0] for _, bounds in faces}))
        self.faces = sorted(enumerate(faces), key=lambda row: row[1][1][self.axis][0])
        self.starts = tuple(bounds[self.axis][0] - tolerance for _, (_, bounds) in self.faces)
        # Prefix maxima keep overlapping intervals eligible even when their end points are unordered.
        self.ends = tuple(accumulate((bounds[self.axis][1] + tolerance for _, (_, bounds) in self.faces), max))

    def containing(self, point: tuple[float, ...]) -> list:
        coordinate = point[self.axis]
        start = bisect_left(self.ends, coordinate)
        stop = bisect_right(self.starts, coordinate)
        matches = [
            (position, face) for position, (face, bounds) in self.faces[start:stop]
            if all(low - self.tolerance <= value <= high + self.tolerance
                   for value, (low, high) in zip(point, bounds, strict=True))
        ]
        return [face for _, face in sorted(matches)]


def sample_coordinates(directory: Path, taps: list) -> dict:
    job = Job.read_case(directory)
    building = job.building
    # OpenFOAM's ASCII VTK output rounds coordinates before the Python reader sees them.
    tolerance = 1e-6 * max(building.height_m, building.width_m, building.depth_m)
    surfaces = {}
    for facade in dict.fromkeys(facade for _, facade, _ in taps):
        paths = list((directory / "VTK").rglob(f"{facade}.vtp"))
        if len(paths) != 1:
            raise ValueError(f"expected one VTK surface file for facade {facade}")
        faces = list(pressure_cells(
            paths[0], job.solver.iterations,
            job.wind.air_density_kg_m3, job.wind.dynamic_pressure_pa,
        ))
        surfaces[facade] = FacadeIndex(faces, tolerance)

    samples = []
    for identifier, facade, coords in taps:
        matches = surfaces[facade].containing(coords)
        if not matches:
            raise ValueError(f"tap {identifier!r} does not lie on the {facade} facade")
        area = fsum(face.area_m2 for face in matches)
        samples.append({
            "id": identifier,
            "facade": facade,
            "xyz_m": coords,
            "pressure_pa": fsum(face.pressure_pa * face.area_m2 for face in matches) / area,
            "cp": fsum(face.cp * face.area_m2 for face in matches) / area,
            "cells_used": len(matches),
        })
    return {"case": str(directory), "iteration": job.solver.iterations, "samples": samples}

def benchmark_taps(directory: Path, file: Path) -> dict:
    source = file.read_bytes()
    taps, observations = parse_taps(source.decode("utf-8-sig"), observed=True)
    report = sample_coordinates(directory, taps)
    report["observations_sha256"] = sha256(source).hexdigest()
    report["metrics"] = add_pressure_errors(report["samples"], observations)
    return report


def add_pressure_errors(samples: list[dict], observations: dict[str, float]) -> dict:
    errors = []
    for sample in samples:
        observed = observations[sample["id"]]
        error = sample["cp"] - observed
        sample.update(observed_cp=observed, error_cp=error)
        errors.append(error)
    count = len(errors)
    return {
        "count": count,
        "bias_cp": fsum(errors) / count,
        "mae_cp": fsum(abs(error) for error in errors) / count,
        "rmse_cp": sqrt(fsum(error**2 for error in errors) / count),
    }
