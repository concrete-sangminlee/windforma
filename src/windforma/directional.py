"""Prepare independent OpenFOAM cases for a directional pressure/load study."""

from dataclasses import replace
import json
from math import isfinite
from pathlib import Path
import subprocess

from .case import prepare_case
from .config import Job
from .results import summarize
from .runner import run_openfoam


STUDY_FILE = "study.json"


def validate_study_angles(angles: list[float]) -> None:
    if not angles or any(not isfinite(angle) or not 0 <= angle < 360 for angle in angles):
        raise ValueError("study angles must be finite degrees in [0, 360)")
    if len(set(angles)) != len(angles):
        raise ValueError("study angles must be unique")


def prepare_directions(job: Job, directory: Path, angles: list[float]) -> dict:
    validate_study_angles(angles)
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


def study_cases(directory: Path) -> list[tuple[Path, Job, int]]:
    path = directory / STUDY_FILE
    with path.open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
            or manifest.get("kind") != "wind_direction"):
        raise ValueError(f"unsupported directional study in {path}")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"missing directional cases in {path}")

    result = []
    angles = set()
    for index, item in enumerate(cases, 1):
        name = f"case-{index:03d}"
        if not isinstance(item, dict) or item.get("directory") != name:
            raise ValueError(f"unexpected directional case path for entry {index}")
        case = directory / name
        if case.is_symlink():
            raise ValueError(f"directional case cannot be a symlink: {case}")
        job = Job.read_case(case)
        angle, count = item.get("wind_from_deg"), item.get("mesh_cells")
        if (type(angle) not in (float, int) or job.wind.from_deg != angle
                or angle in angles or type(count) is not int or count < job.solver.ranks):
            raise ValueError(f"directional case inputs do not match study entry {index}")
        angles.add(angle)
        result.append((case, job, count))

    first_job = result[0][1]
    for _, job, _ in result[1:]:
        if replace(job, wind=replace(job.wind, from_deg=first_job.wind.from_deg)) != first_job:
            raise ValueError("directional cases must share all settings other than wind direction")
    return result


def run_directions(directory: Path, launcher: str | None = None) -> list[dict]:
    cases = study_cases(directory)
    lock = directory / ".windforma-run-lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f"another runner owns {directory}. Check for an active solve") from error
    try:
        return solve_study_cases(cases, launcher)
    finally:
        lock.rmdir()


def solve_study_cases(cases: list[tuple[Path, Job, int]], launcher: str | None) -> list[dict]:
    reports = []
    for case, job, count in cases:
        print(f"{case.name}: {job.wind.from_deg:g}°", flush=True)
        if not (case / "summary.json").exists():
            marker = case / ".windforma-attempted"
            if (any(case.glob("log.*")) or (case / "constant/polyMesh").exists()
                    or (case / "VTK").exists() or any(case.glob("processor*"))):
                raise ValueError(f"existing OpenFOAM outputs in {case}. Regenerate the report or use a new study")
            try:
                marker.touch(exist_ok=False)
            except FileExistsError as error:
                raise ValueError(f"solver already attempted {case}. Use a new study") from error
            try:
                run_openfoam(case, job.solver.ranks, launcher)
            except subprocess.CalledProcessError as error:
                raise ValueError(f"OpenFOAM failed in {case}. See its log files") from error
        reports.append(summarize(job, case, count))
    return reports
