"""Align SIMPLE residuals with the corresponding integrated load samples."""

import csv
from math import isfinite
from pathlib import Path
import re
from typing import NamedTuple


FIELDS = ("Ux", "Uy", "Uz", "p", "k", "epsilon")
RESIDUAL = re.compile(r"Solving for (\w+), Initial residual = ([^,]+)")
TIME = re.compile(r"^Time[ \t]*=[ \t]*(\d+)[ \t]*$", re.MULTILINE)
CONTINUITY = re.compile(
    r"continuity errors\s*:\s*sum local = ([^,]+), global = ([^,]+), cumulative = (\S+)"
)


class Continuity(NamedTuple):
    local: float
    global_error: float
    cumulative: float


def iteration_sections(log: str, iterations: int) -> list[str]:
    sections = TIME.split(log)
    actual = [int(value) for value in sections[1::2]]
    if actual != list(range(1, iterations + 1)):
        raise ValueError("solver log iterations do not match the load histories")
    return sections[2::2]


def residual_history(sections: list[str], fields: tuple[str, ...] = FIELDS) -> list[tuple[float, ...]]:
    rows = []
    for iteration, section in enumerate(sections, 1):
        residuals = {name: float(value) for name, value in RESIDUAL.findall(section)}
        if any(field not in residuals or not isfinite(residuals[field]) or residuals[field] < 0
               for field in fields):
            raise ValueError(f"SIMPLE iteration {iteration} is missing valid residuals")
        rows.append(tuple(residuals[field] for field in fields))
    return rows


def continuity_history(sections: list[str]) -> list[Continuity]:
    rows = []
    for iteration, section in enumerate(sections, 1):
        matches = CONTINUITY.findall(section)
        if not matches:
            raise ValueError(f"SIMPLE iteration {iteration} is missing continuity errors")
        # The last pressure correction supplies the reported values for this iteration.
        row = Continuity(*map(float, matches[-1]))
        if not all(map(isfinite, row)) or row.local < 0:
            raise ValueError(f"SIMPLE iteration {iteration} has invalid continuity errors")
        rows.append(row)
    return rows


def write_history(path: Path, residuals, forces, moments, continuity, fields: tuple[str, ...] = FIELDS) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow((
            "iteration", *(f"{field}_initial_residual" for field in fields),
            "force_x_n", "force_y_n", "force_z_n",
            "moment_x_nm", "moment_y_nm", "moment_z_nm",
            "continuity_local", "continuity_global", "continuity_cumulative",
        ))
        samples = zip(residuals, forces, moments, continuity, strict=True)
        for i, (residual, force, moment, mass) in enumerate(samples, 1):
            writer.writerow((i, *residual, *force[1:4], *moment[1:4], *mass))
