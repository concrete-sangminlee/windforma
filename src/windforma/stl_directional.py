"""Prepare matched wind directions using one normalized building STL."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from subprocess import CalledProcessError

from .config import Job
from .directional import validate_study_angles
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh, run_stl_mesh
from .stl_mesh_report import stl_mesh_report
from .stl_solver import solve_stl, summarize_stl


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


def stl_study_cases(directory: Path) -> list[tuple[Path, Job]]:
    manifest = json.loads((directory / STL_STUDY_FILE).read_bytes())
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
            or manifest.get("kind") != "stl_wind_direction"):
        raise ValueError("unsupported STL directional study")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("STL directional study must contain cases")

    results = []
    for index, entry in enumerate(cases, 1):
        name = f"case-{index:03d}"
        if not isinstance(entry, dict) or entry.get("directory") != name:
            raise ValueError(f"unexpected STL directional case path for entry {index}")
        case = directory / name
        if case.is_symlink():
            raise ValueError(f"STL directional case cannot be a symlink: {case}")
        job = Job.read_case(case)
        angle = entry.get("wind_from_deg")
        if type(angle) not in (int, float) or angle != job.wind.from_deg:
            raise ValueError(f"wind direction differs from study manifest in {case}")
        surface = case / "constant/triSurface/building.stl"
        if sha256(surface.read_bytes()).hexdigest() != manifest.get("canonical_sha256"):
            raise ValueError(f"normalized STL differs from study manifest in {case}")
        results.append((case, job))

    validate_study_angles([job.wind.from_deg for _, job in results])
    base = results[0][1]
    for case, job in results[1:]:
        if replace(job, wind=replace(job.wind, from_deg=base.wind.from_deg)) != base:
            raise ValueError(f"directional inputs besides wind direction differ in {case}")
    return results


def run_stl_directions(directory: Path, launcher: str | None) -> list[dict]:
    cases = stl_study_cases(directory)
    lock = directory / ".windforma-run-lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f"another runner owns {directory}. Check for an active solve") from error
    try:
        return [run_stl_direction(case, job, launcher) for case, job in cases]
    finally:
        lock.rmdir()


def run_stl_direction(case: Path, job: Job, launcher: str | None) -> dict:
    print(f"{case.name} {job.wind.from_deg:g}°", flush=True)
    try:
        if (case / "log.foamToVTK.inlet").is_file():
            return summarize_stl(case)
        if not (case / "log.checkMesh").is_file():
            if any(case.glob("log.*")) or (case / "constant/polyMesh").exists():
                raise ValueError("the mesh attempt did not finish. Inspect the case logs")
            run_stl_mesh(case, launcher)
        mesh = stl_mesh_report(case)
        layers = mesh["wall_layer_coverage"]
        if layers is not None and not layers["retained_layer_cells"]:
            raise ValueError("the mesh retained no requested wall-layer cells")
        return solve_stl(case, launcher)
    except CalledProcessError as error:
        raise ValueError(f"OpenFOAM failed in {case}. Inspect the case logs") from error
    except (OSError, ValueError) as error:
        raise ValueError(f"{case}: {error}") from error
