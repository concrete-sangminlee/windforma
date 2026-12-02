"""Summarize wall distance in viscous units using the OpenFOAM yPlus object."""

from math import isclose, isfinite
from pathlib import Path

from .mesh import FACADES


WALLS = frozenset({"ground", *FACADES})
WALL_Y_PLUS_PATH = "postProcessing/wallYPlus/0/yPlus.dat"


def read_wall_y_plus(path: Path, final_iteration: int | float, expected=WALLS) -> dict:
    patches = {}
    for line in path.read_text(encoding="ascii").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 5:
            raise ValueError(f"invalid wall y+ row in {path}")
        time, patch, min_value, max_value, average = fields
        at_end = (float(time) == final_iteration if isinstance(final_iteration, int)
                  else isclose(float(time), final_iteration, rel_tol=1e-9))
        if not at_end:
            continue
        low, high, mean = map(float, (min_value, max_value, average))
        if (patch in patches or not all(map(isfinite, (low, high, mean)))
                or not 0 <= low <= mean <= high):
            raise ValueError(f"invalid y+ statistics for {patch} in {path}")
        patches[patch] = {"min": low, "max": high, "mean": mean}
    if patches.keys() != expected:
        missing = sorted(expected - patches.keys())
        unexpected = sorted(patches.keys() - expected)
        raise ValueError(f"invalid y+ patch set at iteration {final_iteration}: "
                         f"missing={missing}, unexpected={unexpected}")
    return patches


def wall_resolution(directory: Path, final_iteration: int | float, expected=WALLS) -> dict | None:
    path = directory / WALL_Y_PLUS_PATH
    if "wallYPlus" in (directory / "system/controlDict").read_text(encoding="utf-8"):
        return read_wall_y_plus(path, final_iteration, expected)
    return None
