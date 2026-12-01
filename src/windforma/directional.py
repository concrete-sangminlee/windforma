"""Prepare independent OpenFOAM cases for a directional pressure/load study."""

from dataclasses import replace
import json
from math import isfinite
from pathlib import Path

from .case import prepare_case
from .config import Job


STUDY_FILE = "study.json"


def prepare_directions(job: Job, directory: Path, angles: list[float]) -> dict:
    if not angles or any(not isfinite(angle) or not 0 <= angle < 360 for angle in angles):
        raise ValueError("study angles must be finite degrees in [0, 360)")
    if len(set(angles)) != len(angles):
        raise ValueError("study angles must be unique")

    directory.mkdir(parents=True, exist_ok=False)
    cases = []
    for index, angle in enumerate(angles, 1):
        directional_job = replace(job, wind=replace(job.wind, from_deg=angle))
        name = f"case-{index:03d}"
        cells = prepare_case(directional_job, directory / name)
        cases.append({"directory": name, "wind_from_deg": angle, "mesh_cells": cells})

    study = {"schema_version": 1, "kind": "wind_direction", "cases": cases}
    path = directory / STUDY_FILE
    finalized = path.with_suffix(".tmp")
    finalized.write_text(json.dumps(study, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    finalized.replace(path)
    return study
