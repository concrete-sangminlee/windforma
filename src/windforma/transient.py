"""Run a fixed-step model-time URANS experiment for a rectangular building."""

from dataclasses import asdict
from hashlib import sha256
import json
from math import isclose
from pathlib import Path

from .case import prepare_case
from .config import Job, TransientPlan
from .mesh_quality import read_mesh_quality
from .provenance import CASE_FILES, MESH_FILES, case_checksums, observe_run
from .results import load_rows
from .runner import run_openfoam
from .stl_mesh_report import read_boundary_inventory
from .stl_provenance import verify_stl_inputs
from .stl_solver import prepare_stl_solve
from .wall_resolution import WALLS, WALL_Y_PLUS_PATH, wall_resolution


PLAN_FILE = "transient-plan.json"
SUMMARY_FILE = "transient-summary.json"
LOADS_FOLDER = Path("postProcessing/buildingLoads/0")
EXECUTION_INPUTS = CASE_FILES + (PLAN_FILE, "run-openfoam.sh")
EXECUTION_MESH = tuple(f"constant/polyMesh/{file}" for file in MESH_FILES)


def write_json(path: Path, values: dict) -> None:
    path.write_text(json.dumps(values, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_transient_execution(directory: Path) -> tuple[bytes, dict, TransientPlan]:
    raw = (directory / SUMMARY_FILE).read_bytes()
    report = json.loads(raw)
    try:
        if report["schema_version"] != 1 or report["kind"] != "transient_urans_execution":
            raise ValueError("the case needs a completed transient URANS execution")
        settings = report["plan"]
        plan = TransientPlan(settings["time_step_s"], settings["steps"])
    except (KeyError, TypeError) as error:
        raise ValueError("the case needs a completed transient URANS execution") from error
    return raw, report, plan


def read_transient_loads(path: Path, plan: TransientPlan, raw: bytes | None = None) -> list[tuple[float, ...]]:
    rows = load_rows(path, raw)
    if len(rows) != plan.steps or any(
        not isclose(row[0], step * plan.time_step_s, rel_tol=1e-9)
        for step, row in enumerate(rows, 1)
    ):
        raise ValueError(f"physical load sample times do not match the transient plan in {path}")
    return rows


def run_transient(job: Job, directory: Path, plan: TransientPlan, launcher: str | None) -> dict:
    count = prepare_case(job, directory, transient=plan)
    return execute_transient(job, directory, plan, launcher, count)


def run_stl_transient(directory: Path, plan: TransientPlan, launcher: str | None) -> dict:
    if (directory / PLAN_FILE).exists():
        raise ValueError("a transient execution has already been prepared in this case")
    job, mesh = prepare_stl_solve(directory, plan)
    return execute_transient(job, directory, plan, launcher, mesh["mesh_quality"]["cells"], imported=True)


def execute_transient(job: Job, directory: Path, plan: TransientPlan, launcher: str | None, count: int,
                      *, imported: bool = False) -> dict:
    geometry = "stl" if imported else "box"
    execution = {"schema_version": 1, "kind": "transient_urans_plan", **asdict(plan),
                 "duration_s": plan.duration_s, "time_basis": "model_seconds",
                 "geometry": geometry,
                 "start_from": "uniform_fields_with_configured_boundaries"}
    write_json(directory / PLAN_FILE, execution)
    fingerprints = case_checksums(directory, EXECUTION_INPUTS)
    run_openfoam(directory, job.solver.ranks, launcher)
    if case_checksums(directory, EXECUTION_INPUTS) != fingerprints:
        raise ValueError("transient OpenFOAM inputs changed during execution")

    check = (directory / "log.checkMesh").read_text(encoding="utf-8")
    solver_log = (directory / "log.pimpleFoam").read_bytes()
    solver = solver_log.decode("utf-8")
    export = (directory / "log.foamToVTK").read_text(encoding="utf-8")
    if "End" not in solver.splitlines():
        raise ValueError("pimpleFoam did not record a normal end")
    files = (LOADS_FOLDER / "force.dat", LOADS_FOLDER / "moment.dat")
    for file in files:
        read_transient_loads(directory / file, plan)
    wall_patches = WALLS
    if imported:
        boundary = read_boundary_inventory(directory / "constant/polyMesh/boundary")
        wall_patches = {name for name, patch in boundary.items() if patch["type"] == "wall"}
    wall_y_plus = wall_resolution(directory, plan.duration_s, wall_patches)
    report = {
        "schema_version": 1, "kind": "transient_urans_execution", "solver": "pimpleFoam",
        "geometry": geometry,
        "purpose": "fixed_step_model_time_execution", "plan": execution,
        "wind_from_deg": job.wind.from_deg, "fluid": job.reference_fluid_properties(),
        "mesh_quality": asdict(read_mesh_quality(check, count)),
        "run": observe_run(solver, (check, export), job.solver.ranks),
        "sample_count": plan.steps,
        "solver_log_sha256": sha256(solver_log).hexdigest(),
        "pressure_and_viscous_load_sha256": case_checksums(directory, tuple(file.as_posix() for file in files)),
        "input_sha256": fingerprints,
        "mesh_sha256": case_checksums(directory, EXECUTION_MESH),
        "wall_y_plus": wall_y_plus, "wall_y_plus_model_time_s": plan.duration_s,
        "wall_y_plus_sha256": case_checksums(directory, (WALL_Y_PLUS_PATH,))[WALL_Y_PLUS_PATH],
    }
    if imported:
        report["stl_execution_inputs"] = verify_stl_inputs(directory)
    write_json(directory / SUMMARY_FILE, report)
    return report
