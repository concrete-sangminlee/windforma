"""Prepare inlet statistics for OpenFOAM's divergence-free synthetic eddy method."""

from dataclasses import dataclass
from math import expm1, isfinite, log1p, sqrt
from pathlib import Path
import tomllib

from .abl_profile import inlet_speed
from .config import Job
from .inlet_table import interpolate
from .mesh import foam_vector


PROFILE_FILE = "constant/dfsem-profile.toml"
BOUNDARY = "constant/boundaryData/inlet"
BOUNDARY_FILES = (f"{BOUNDARY}/points", f"{BOUNDARY}/0/U", f"{BOUNDARY}/0/R", f"{BOUNDARY}/0/L")


@dataclass(frozen=True)
class DfsemInlet:
    source: str
    source_kind: str
    delta_m: float
    cells_per_eddy: int
    samples: tuple[tuple[float, ...], ...]
    raw: bytes

    @classmethod
    def read(cls, path: Path) -> "DfsemInlet":
        raw = path.read_bytes()
        settings = tomllib.loads(raw.decode("utf-8"))
        source, kind = settings.get("source"), settings.get("source_kind")
        delta, cells = settings.get("delta_m"), settings.get("minimum_cells_per_eddy", 5)
        rows = settings.get("profile")
        if not isinstance(source, str) or not source.strip() or kind not in ("measured", "assumed"):
            raise ValueError("DFSEM settings must identify the source and say whether statistics are measured or assumed")
        if (type(delta) not in (int, float) or not isfinite(delta) or delta <= 0
                or type(cells) is not int or cells < 1):
            raise ValueError("DFSEM delta_m and minimum_cells_per_eddy must be positive")
        if not isinstance(rows, list) or len(rows) < 2:
            raise ValueError("DFSEM profile needs at least two height records")
        profile = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("DFSEM profile records must be TOML tables")
            height, length = row.get("height_m"), row.get("integral_length_m")
            stress = row.get("reynolds_stress_m2_s2")
            if not isinstance(stress, list) or len(stress) != 6:
                raise ValueError("supply six DFSEM Reynolds stress components in uu, uv, uw, vv, vw, ww order")
            values = (height, *stress, length)
            if any(type(value) not in (int, float) or not isfinite(value) for value in values):
                raise ValueError("DFSEM heights, length scales and Reynolds stresses must be finite numbers")
            if height < 0 or length <= 0 or (profile and height <= profile[-1][0]):
                raise ValueError("DFSEM heights must increase from a nonnegative value and length scales must be positive")
            uu, uv, uw, vv, vw, ww = stress
            if min(uu, vv, ww) <= 0:
                raise ValueError("DFSEM Reynolds stress must be positive definite")
            a, b, c = uv / sqrt(uu) / sqrt(vv), uw / sqrt(uu) / sqrt(ww), vw / sqrt(vv) / sqrt(ww)
            determinant = 1 + 2 * a * b * c - a * a - b * b - c * c
            if max(abs(a), abs(b), abs(c)) >= 1 or determinant <= 0:
                raise ValueError("DFSEM Reynolds stress must be positive definite")
            profile.append(values)
        return cls(source.strip(), kind, delta, cells, tuple(profile), raw)

    def boundary_condition(self) -> str:
        return (f"type turbulentDFSEMInlet; delta {self.delta_m}; nCellPerEddy {self.cells_per_eddy}; "
                "U { type mappedFile; } R { type mappedFile; } L { type mappedFile; } value $internalField;")


def dfsem_boundary_data(job: Job, inlet: DfsemInlet) -> tuple:
    dx, dy = job.wind.direction
    if dx and dy:
        raise ValueError("DFSEM requires a single planar rectangular inlet and a cardinal wind direction")
    wind, building, domain = job.wind, job.building, job.domain
    height = building.height_m
    top = (1 + domain.above_roof_h) * height
    if dx:
        inlet_coordinate = -dx * (building.width_m / 2 + domain.upstream_h * height)
        side = building.depth_m / 2 + domain.lateral_h * height
        locations = ((inlet_coordinate, lateral) for lateral in (-side, side))
    else:
        inlet_coordinate = -dy * (building.depth_m / 2 + domain.upstream_h * height)
        side = building.width_m / 2 + domain.lateral_h * height
        locations = ((lateral, inlet_coordinate) for lateral in (-side, side))
    columns = tuple(locations)
    heights = {0, top, *(row[0] for row in inlet.samples if row[0] < top)}
    if 0 < wind.reference_height_m < top:
        heights.add(wind.reference_height_m)
    if wind.inlet_velocity_profile is not None:
        heights.update(z for z, _ in wind.inlet_velocity_profile if z < top)
    else:
        span = log1p(top / wind.roughness_length_m)
        heights.update(wind.roughness_length_m * expm1(span * i / 32) for i in range(1, 32))
    statistics = [tuple((row[0], row[column]) for row in inlet.samples) for column in range(1, 8)]
    points, velocities, stresses, lengths = [], [], [], []
    distinct_heights = {format(z, ".12g"): z for z in sorted(heights)}
    for z in distinct_heights.values():
        speed = inlet_speed(wind, z)
        uu, uv, uw, vv, vw, ww, length = (interpolate(table, z) for table in statistics)
        stress = (dx * dx * uu - 2 * dx * dy * uv + dy * dy * vv,
                  dx * dy * (uu - vv) + (dx * dx - dy * dy) * uv, dx * uw - dy * vw,
                  dy * dy * uu + 2 * dx * dy * uv + dx * dx * vv, dy * uw + dx * vw, ww)
        for x, y in columns:
            points.append(foam_vector((x, y, z)))
            velocities.append(foam_vector((dx * speed, dy * speed, 0)))
            stresses.append(foam_vector(stress))
            lengths.append(format(length, ".12g"))
    return tuple(zip(BOUNDARY_FILES, ("vectorField", "vectorField", "symmTensorField", "scalarField"),
                     (points, velocities, stresses, lengths), strict=True))
