"""Run the steady RANS workflow on an imported-building fluid mesh."""

import json
from math import hypot, isfinite
from pathlib import Path
import re

from .abl_audit import case_inlet_audit
from .case import control_dict, initial_fields, write_foam, write_model_files, write_numerics
from .config import Job, TransientPlan
from .history import FIELDS, continuity_history, iteration_sections, residual_history, write_history
from .provenance import observe_run
from .results import LOAD_WINDOW, read_loads, screening
from .runner import run_openfoam
from .stl_mesh_report import stl_mesh_report
from .stl_pressure import audit_stl_pressure
from .stl_provenance import record_stl_inputs, verify_stl_inputs
from .wall_resolution import wall_resolution


STL_SOLVE_MARKER = ".windforma-stl-solve-attempted"
TURBULENCE_BOUNDING = re.compile(r"^bounding (k|epsilon|omega), min: (\S+)", re.MULTILINE)


def recent_turbulence_bounding(sections: list[str], dissipation: str) -> dict:
    window = sections[-LOAD_WINDOW:]
    fields = {}
    for field in ("k", dissipation):
        count = 0
        minimum = 0.0
        for step in window:
            values = [float(value) for name, value in TURBULENCE_BOUNDING.findall(step) if name == field]
            if not all(map(isfinite, values)):
                raise ValueError(f"OpenFOAM logged a non-finite pre-bounding {field}")
            lowest = min(values, default=0)
            if lowest < 0:
                count += 1
                minimum = min(minimum, lowest)
        fields[field] = {"iterations_with_negative_minimum": count, "minimum_before_bounding": minimum}
    return {"window_iterations": len(window), "fields": fields}


def summarize_stl(case: Path) -> dict:
    inputs = verify_stl_inputs(case)
    job = Job.read_case(case)
    mesh = stl_mesh_report(case)
    wind, building, solver = job.wind, job.building, job.solver
    dx, dy = wind.direction
    dx_area = building.depth_m * building.height_m
    dy_area = building.width_m * building.height_m
    box_area = abs(dx) * dx_area + abs(dy) * dy_area
    load_scale = wind.dynamic_pressure_pa * box_area
    load_dir = case / "postProcessing/buildingLoads/0"
    forces = read_loads(load_dir / "force.dat", solver.iterations)
    moments = read_loads(load_dir / "moment.dat", solver.iterations)
    log = (case / "log.simpleFoam").read_text(encoding="utf-8")
    observed = observe_run(log, tuple(
        (case / f"log.{name}").read_text(encoding="utf-8") for name in ("checkMesh", "foamToVTK")
    ), solver.ranks)
    if f"Selecting RAS turbulence model {solver.turbulence_model}" not in log:
        raise ValueError("OpenFOAM log does not identify the requested turbulence model")
    fields = (*FIELDS[:-1], solver.dissipation_field)
    sections = iteration_sections(log, solver.iterations)
    residuals = residual_history(sections, fields)
    continuity = continuity_history(sections)
    quality = screening(log, forces, moments, load_scale, load_scale * building.height_m, fields)
    quality["last_continuity_errors"] = continuity[-1]._asdict()
    bounding = recent_turbulence_bounding(sections, solver.dissipation_field)
    quality["turbulence_bounding"] = bounding
    if any(field["iterations_with_negative_minimum"] for field in bounding["fields"].values()):
        quality["status"] = "review_required"
    pressure = audit_stl_pressure(case)
    control = (case / "system/controlDict").read_text(encoding="ascii")
    surrounding_pressure = audit_stl_pressure(case, "context") if "contextLoads" in control else None
    if not pressure["matches_openfoam_loads"] or (surrounding_pressure and not surrounding_pressure["matches_openfoam_loads"]):
        quality["status"] = "review_required"
    fx, fy, fz = forces[-1][1:4]
    mx, my, mz = moments[-1][1:4]
    report = {
        "schema_version": 1, "kind": "stl_steady_rans", "solver_iteration": solver.iterations,
        "wind_from_deg": wind.from_deg, "run": observed, "mesh": mesh,
        "execution_inputs": inputs, "turbulence_model": solver.turbulence_model,
        "fluid": job.reference_fluid_properties(),
        "simple_controls": solver.simple_controls(imported=True),
        "inlet_audit": case_inlet_audit(case, job),
        "pressure_integration": pressure,
        "context_pressure_integration": surrounding_pressure,
        "wall_y_plus": wall_resolution(case, solver.iterations,
                                       {name for name, patch in mesh["patches"].items() if patch["type"] == "wall"}),
        "projected_bounding_box_area_m2": box_area,
        "force_n": {"xyz": (fx, fy, fz), "along_wind": fx * dx + fy * dy,
                    "cross_wind_left": -fx * dy + fy * dx, "pressure_xyz": forces[-1][4:7],
                    "viscous_xyz": forces[-1][7:10]},
        "base_moment_nm": {"xyz": (mx, my, mz), "overturning_resultant": hypot(mx, my),
                           "torsion_z": mz, "pressure_xyz": moments[-1][4:7], "viscous_xyz": moments[-1][7:10]},
        "quality": quality,
    }
    write_history(case / "convergence.csv", residuals, forces, moments, continuity, fields)
    (case / "stl-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def prepare_stl_solve(case: Path, transient: TransientPlan | None = None) -> tuple[Job, dict]:
    if any((case / name).exists() for name in ("0", "log.simpleFoam", "log.pimpleFoam", "postProcessing", "VTK")):
        raise ValueError("STL solve requires a freshly prepared mesh without solver outputs")
    mesh = stl_mesh_report(case)
    job = Job.read_case(case)
    if transient is not None and (
        job.solver.turbulence_model == "kOmegaSST" or job.solver.turbulence_advection != "limitedLinear"
    ):
        raise ValueError("kOmegaSST and upwind turbulence transport are supported for steady imported STL cases")
    if job.solver.ranks > mesh["mesh_quality"]["cells"]:
        raise ValueError("solver ranks exceed the STL mesh cell count")
    marker = case / STL_SOLVE_MARKER
    try:
        marker.touch(exist_ok=False)
    except FileExistsError as error:
        raise ValueError("solver has already attempted this STL mesh") from error
    patches = {name: patch["type"] for name, patch in mesh["patches"].items()}
    walls = tuple(name for name, kind in patches.items() if kind == "wall" and name != "ground")
    initial_fields(job.wind, case, patches, wall_names=walls, dissipation_field=job.solver.dissipation_field)
    write_foam(case / "system/controlDict",
               control_dict(job, load_patches=("building",), context_loads="context" in patches, transient=transient))
    write_model_files(job, case)
    write_foam(case / "system/decomposeParDict",
               f"numberOfSubdomains {job.solver.ranks};\nmethod scotch;")
    write_numerics(job, case, imported=True, transient=transient is not None)
    record_stl_inputs(case, job.solver.dissipation_field)
    return job, mesh


def solve_stl(case: Path, launcher: str | None) -> dict:
    job, _ = prepare_stl_solve(case)
    run_openfoam(case, job.solver.ranks, launcher)
    return summarize_stl(case)
