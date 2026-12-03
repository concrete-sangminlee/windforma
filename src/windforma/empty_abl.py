"""Solve an empty domain with the same inflow and mesh layout as a box case."""

from dataclasses import asdict
import json
from pathlib import Path

from .abl_audit import case_inlet_audit
from .case import prepare_case
from .config import Job
from .ground_map import GroundMap, MAP_FILE, MAP_LIMIT, map_ground
from .history import continuity_history, iteration_sections, residual_history
from .mesh_quality import read_mesh_quality
from .provenance import observe_run
from .results import RESIDUAL_LIMIT
from .runner import run_openfoam


def solve_empty_abl(job: Job, case: Path, launcher: str | None, *, ground_map: Path | None = None) -> dict:
    case = case.resolve()
    terrain = None
    if ground_map is None:
        count = prepare_case(job, case, obstacle=False)
        run_openfoam(case, job.solver.ranks, launcher)
    else:
        with ground_map.open("rb") as stream:
            raw = stream.read(MAP_LIMIT + 1)
        grid = GroundMap.parse(raw)
        count = prepare_case(job, case, obstacle=False, mapped_ground=True)
        (case / MAP_FILE).write_bytes(raw)
        run_openfoam(case, job.solver.ranks, launcher, stage="map-ground")
        terrain = map_ground(case, grid, raw)
        run_openfoam(case, job.solver.ranks, launcher, stage="solve-mapped")
    check = (case / "log.checkMesh").read_text(encoding="utf-8")
    solver = (case / "log.simpleFoam").read_text(encoding="utf-8")
    export = (case / "log.foamToVTK.inlet").read_text(encoding="utf-8")
    mesh = read_mesh_quality(check, count)
    sections = iteration_sections(solver, job.solver.iterations)
    residuals = residual_history(sections)[-1]
    continuity = continuity_history(sections)[-1]
    passed = max(residuals) <= RESIDUAL_LIMIT
    report = {
        "schema_version": 1, "kind": "empty_abl",
        "fluid": job.reference_fluid_properties(),
        "simple_controls": job.solver.simple_controls(),
        "mesh_quality": asdict(mesh),
        "run": observe_run(solver, (check, export), job.solver.ranks),
        "inlet_audit": case_inlet_audit(case, job),
        "final_max_initial_residual": max(residuals),
        "final_continuity_errors": continuity._asdict(),
        "screening_status": "screening_checks_passed" if passed else "review_required",
    }
    if terrain is not None:
        report["ground_roughness"] = terrain
    (case / "abl-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return report
