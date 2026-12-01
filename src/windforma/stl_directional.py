"""Prepare matched wind directions using one normalized building STL."""

from dataclasses import replace
import json
from pathlib import Path

from .config import Job
from .directional import validate_study_angles
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh


STL_STUDY_FILE = "stl-study.json"


def prepare_stl_directions(job: Job, geometry: Path, directory: Path, angles: list[float], level: int,
                           wake_length_h: float | None = None, wake_level: int | None = None,
                           layers: WallLayers | None = None,
                           near_wall: NearWallRefinement | None = None) -> dict:
    validate_study_angles(angles)
    directory.mkdir(parents=True, exist_ok=False)
    cases = []
    canonical = None
    for index, angle in enumerate(angles, 1):
        directional_job = replace(job, wind=replace(job.wind, from_deg=angle))
        name = f"case-{index:03d}"
        mesh = prepare_stl_mesh(
            directional_job, geometry, directory / name, level, wake_length_h, wake_level, layers, near_wall,
        )
        if canonical is not None and mesh["canonical_sha256"] != canonical:
            raise ValueError("the STL geometry changed while preparing the directional study")
        canonical = mesh["canonical_sha256"]
        cases.append({"directory": name, "wind_from_deg": angle})

    study = {"schema_version": 1, "kind": "stl_wind_direction", "canonical_sha256": canonical, "cases": cases}
    path = directory / STL_STUDY_FILE
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(study, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return study
