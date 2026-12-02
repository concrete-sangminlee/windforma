"""Run the steady RANS workflow on an imported-building fluid mesh."""

from importlib.resources import files
import json
from math import hypot
from pathlib import Path

from .abl_audit import case_inlet_audit
from .case import control_dict, initial_fields, write_foam, write_fv_solution, write_model_files
from .config import Job
from .history import continuity_history, iteration_sections, residual_history, write_history
from .provenance import observe_run
from .results import read_loads, screening
from .runner import run_openfoam
from .stl_mesh_report import stl_mesh_report
from .stl_pressure import audit_stl_pressure
from .stl_provenance import record_stl_inputs, verify_stl_inputs
from .wall_resolution import wall_resolution


STL_SOLVE_MARKER = ".windforma-stl-solve-attempted"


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
    sections = iteration_sections(log, solver.iterations)
    residuals = residual_history(sections)
    continuity = continuity_history(sections)
    quality = screening(log, forces, moments, load_scale, load_scale * building.height_m)
    quality["last_continuity_errors"] = continuity[-1]._asdict()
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
        "execution_inputs": inputs,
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
    write_history(case / "convergence.csv", residuals, forces, moments, continuity)
    (case / "stl-summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def solve_stl(case: Path, launcher: str | None) -> dict:
    if any((case / name).exists() for name in ("0", "log.simpleFoam", "postProcessing", "VTK")):
        raise ValueError("STL solve requires a freshly prepared mesh without solver outputs")
    mesh = stl_mesh_report(case)
    job = Job.read_case(case)
    if job.solver.ranks > mesh["mesh_quality"]["cells"]:
        raise ValueError("solver ranks exceed the STL mesh cell count")
    marker = case / STL_SOLVE_MARKER
    try:
        marker.touch(exist_ok=False)
    except FileExistsError as error:
        raise ValueError("solver has already attempted this STL mesh") from error
    patches = {name: patch["type"] for name, patch in mesh["patches"].items()}
    walls = tuple(name for name, kind in patches.items() if kind == "wall" and name != "ground")
    initial_fields(job.wind, case, patches, wall_names=walls)
    write_foam(case / "system/controlDict",
               control_dict(job, load_patches=("building",), context_loads="context" in patches))
    write_model_files(job, case)
    write_foam(case / "system/decomposeParDict",
               f"numberOfSubdomains {job.solver.ranks};\nmethod scotch;")
    templates = files("windforma").joinpath("templates")
    write_fv_solution(job, case, imported=True)
    (case / "run-openfoam.sh").write_text(
        templates.joinpath("run-openfoam.sh").read_text(encoding="ascii"), encoding="ascii",
    )
    record_stl_inputs(case)
    run_openfoam(case, job.solver.ranks, launcher)
    return summarize_stl(case)
