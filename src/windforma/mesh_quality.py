"""Read mesh topology and quality metrics from OpenFOAM checkMesh."""

from dataclasses import dataclass
from math import isfinite
import re


@dataclass(frozen=True)
class MeshQuality:
    cells: int
    max_non_orthogonality_deg: float
    mean_non_orthogonality_deg: float
    max_aspect_ratio: float
    max_skewness: float
    min_cell_volume_m3: float
    max_cell_volume_m3: float
    total_volume_m3: float
    equivalent_cell_size_m: float


def read_mesh_quality(log: str, expected_cells: int | None = None) -> MeshQuality:
    if "Mesh OK." not in log.splitlines():
        raise ValueError("OpenFOAM mesh check did not pass")
    count = re.search(r"^[ \t]*cells:[ \t]*(\d+)[ \t]*$", log, re.MULTILINE)
    if count is None or int(count[1]) == 0:
        raise ValueError("checkMesh output is missing a positive cell count")
    cells = int(count[1])
    if expected_cells is not None and expected_cells != cells:
        raise ValueError("OpenFOAM mesh check did not match the prepared mesh")

    values = []
    for pattern in (
        r"Mesh non-orthogonality Max: (\S+) average: (\S+)",
        r"Max aspect ratio = (\S+)",
        r"Max skewness = (\S+)",
        r"Min volume = (\S+)\. Max volume = (\S+)\.\s+Total volume = (\S+)\.",
    ):
        match = re.search(pattern, log)
        if match is None:
            raise ValueError("checkMesh output is missing mesh quality metrics")
        values.extend(float(value) for value in match.groups())

    max_angle, mean_angle, aspect, skewness, min_volume, max_volume, total_volume = values
    if (not all(map(isfinite, values)) or not 0 <= mean_angle <= max_angle
            or aspect <= 0 or skewness < 0 or not 0 < min_volume <= max_volume
            or total_volume <= 0):
        raise ValueError("checkMesh output contains invalid mesh quality metrics")
    return MeshQuality(
        cells, max_angle, mean_angle, aspect, skewness, min_volume,
        max_volume, total_volume, (total_volume / cells) ** (1 / 3),
    )
