"""Prepare matched wind directions using one normalized building STL."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
from subprocess import CalledProcessError

from .config import Job
from .directional import validate_study_angles
from .stl_context import CONTEXT_SURFACE
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh, run_stl_mesh
from .stl_mesh_report import stl_mesh_report
from .stl_solver import solve_stl, summarize_stl
from .stl_summary import read_stl_summary


STL_STUDY_FILE = "stl-study.json"
STUDY_LOCK = ".windforma-run-lock"
SOLVER_TIME = re.compile(r"^Time\s*=\s*(\d+)\s*$")


def prepare_stl_directions(job: Job, geometry: Path, directory: Path, angles: list[float], level: int,
                           wake_length_h: float | None = None, wake_level: int | None = None,
                           layers: WallLayers | None = None,
                           near_wall: NearWallRefinement | None = None, *, context: Path | None = None,
                           context_level: int | None = None) -> dict:
    validate_study_angles(angles)
    directory.mkdir(parents=True, exist_ok=False)
    cases = []
    canonical = None
    context_digest = None
    for index, angle in enumerate(angles, 1):
        directional_job = replace(job, wind=replace(job.wind, from_deg=angle))
        name = f"case-{index:03d}"
        mesh = prepare_stl_mesh(
            directional_job, geometry, directory / name, level, wake_length_h, wake_level, layers, near_wall,
            context=context, context_level=context_level,
        )
        current_context = mesh.get("context", {}).get("sha256")
        if canonical is not None and (mesh["canonical_sha256"], current_context) != (canonical, context_digest):
            raise ValueError("the STL scene changed while preparing the directional study")
        canonical = mesh["canonical_sha256"]
        context_digest = current_context
        cases.append({"directory": name, "wind_from_deg": angle})

    study = {"schema_version": 1, "kind": "stl_wind_direction", "canonical_sha256": canonical, "cases": cases}
    if context_digest is not None:
        study["context_sha256"] = context_digest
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
        surrounding = case / CONTEXT_SURFACE
        context_digest = sha256(surrounding.read_bytes()).hexdigest() if surrounding.is_file() else None
        if context_digest != manifest.get("context_sha256"):
            raise ValueError(f"surrounding geometry differs from study manifest in {case}")
        results.append((case, job))

    validate_study_angles([job.wind.from_deg for _, job in results])
    base = results[0][1]
    for case, job in results[1:]:
        if replace(job, wind=replace(job.wind, from_deg=base.wind.from_deg)) != base:
            raise ValueError(f"directional inputs besides wind direction differ in {case}")
    return results


def run_stl_directions(directory: Path, launcher: str | None, *, angles: list[float] | None = None) -> list[dict]:
    cases = stl_study_cases(directory)
    if angles is not None:
        validate_study_angles(angles)
        by_angle = {job.wind.from_deg: (case, job) for case, job in cases}
        missing = sorted(set(angles) - by_angle.keys())
        if missing:
            raise ValueError(f"directions are absent from the prepared study: {missing}")
        cases = [by_angle[angle] for angle in angles]
    lock = directory / STUDY_LOCK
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


def direction_progress(case: Path, job: Job) -> dict:
    logs = sorted(path.name for path in case.glob("log.*") if path.is_file())
    result = {
        "case": case.name, "wind_from_deg": job.wind.from_deg, "target_iteration": job.solver.iterations,
        "last_logged_iteration": None, "screening_status": None, "logs": logs,
    }
    try:
        if "log.simpleFoam" in logs:
            with (case / "log.simpleFoam").open(encoding="utf-8") as stream:
                for line in stream:
                    match = SOLVER_TIME.match(line)
                    if match is not None and line.endswith("\n"):
                        result["last_logged_iteration"] = int(match[1])
        if (case / "stl-summary.json").is_file():
            report, _ = read_stl_summary(case, job)
            result.update(stage="reported", screening_status=report["quality"]["status"])
        elif "log.foamToVTK.inlet" in logs:
            result["stage"] = "export_attempted"
        elif (case / ".windforma-stl-solve-attempted").exists() or "log.simpleFoam" in logs:
            result["stage"] = "solve_attempted"
        elif "log.checkMesh" in logs:
            mesh = stl_mesh_report(case)
            layers = mesh["wall_layer_coverage"]
            if layers is not None and not layers["retained_layer_cells"]:
                raise ValueError("OpenFOAM retained no requested wall-layer cells")
            result.update(stage="mesh_checked", mesh_cells=mesh["mesh_quality"]["cells"])
        elif logs or (case / "constant/polyMesh").exists():
            result["stage"] = "mesh_attempted"
        else:
            result["stage"] = "prepared"
    except (KeyError, TypeError, OSError, ValueError) as error:
        result.update(stage="review_required", diagnostic=str(error))
    return result


def stl_direction_status(directory: Path) -> dict:
    lock_present = (directory / STUDY_LOCK).exists()
    cases = [direction_progress(case, job) for case, job in stl_study_cases(directory)]
    return {
        "schema_version": 1, "kind": "stl_direction_status", "run_lock_present": lock_present,
        "reported_count": sum(case["stage"] == "reported" for case in cases),
        "screening_pass_count": sum(case["screening_status"] == "screening_checks_passed" for case in cases),
        "cases": cases,
    }
