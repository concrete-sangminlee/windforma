"""Solve an empty domain with the same inflow and mesh layout as a box case."""

from dataclasses import asdict
import json
from pathlib import Path

from .abl_audit import case_inlet_audit
from .case import prepare_case
from .config import Job
from .history import continuity_history, iteration_sections, residual_history
from .mesh_quality import read_mesh_quality
from .provenance import observe_run
from .results import RESIDUAL_LIMIT
from .runner import run_openfoam


def solve_empty_abl(job: Job, case: Path, launcher: str | None) -> dict:
    count = prepare_case(job, case, obstacle=False)
    run_openfoam(case, job.solver.ranks, launcher)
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
    (case / "abl-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return report
