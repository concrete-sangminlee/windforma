"""Align SIMPLE residuals with the corresponding integrated load samples."""

import csv
from math import isfinite
from pathlib import Path
import re


FIELDS = ("Ux", "Uy", "Uz", "p", "k", "epsilon")
RESIDUAL = re.compile(r"Solving for (\w+), Initial residual = ([^,]+)")
TIME = re.compile(r"^Time\s*=\s*(\d+)\s*$", re.MULTILINE)


def residual_history(log: str, iterations: int) -> list[tuple[float, ...]]:
    sections = TIME.split(log)
    actual = [int(value) for value in sections[1::2]]
    if actual != list(range(1, iterations + 1)):
        raise ValueError("solver log iterations do not match the load histories")

    rows = []
    for iteration, section in zip(actual, sections[2::2], strict=True):
        residuals = {name: float(value) for name, value in RESIDUAL.findall(section)}
        if any(field not in residuals or not isfinite(residuals[field]) or residuals[field] < 0
               for field in FIELDS):
            raise ValueError(f"SIMPLE iteration {iteration} is missing valid residuals")
        rows.append(tuple(residuals[field] for field in FIELDS))
    return rows


def write_history(path: Path, residuals, forces, moments) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow((
            "iteration", *(f"{field}_initial_residual" for field in FIELDS),
            "force_x_n", "force_y_n", "force_z_n",
            "moment_x_nm", "moment_y_nm", "moment_z_nm",
        ))
        for i, (residual, force, moment) in enumerate(zip(residuals, forces, moments, strict=True), 1):
            writer.writerow((i, *residual, *force[1:4], *moment[1:4]))
