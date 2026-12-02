"""Compare two physical time steps on the same native mesh and case inputs."""

from hashlib import sha256
from math import isclose
from pathlib import Path
import re

from .provenance import case_checksums
from .transient import EXECUTION_MESH, PLAN_FILE, read_transient_execution, transient_input_files
from .transient_loads import load_window


CONTROL = "system/controlDict"
TIME_CONTROLS = re.compile(rb"^(endTime|deltaT|writeInterval) [^;]+;", re.MULTILINE)


def fixed_inputs(case: Path, execution: dict) -> tuple[dict, dict]:
    inputs = case_checksums(case, transient_input_files(execution["kind"]))
    if inputs != execution.get("input_sha256"):
        raise ValueError(f"transient inputs differ from the recorded execution in {case}")
    mesh = case_checksums(case, EXECUTION_MESH)
    if "mesh_sha256" in execution and mesh != execution["mesh_sha256"]:
        raise ValueError(f"the native mesh differs from the recorded execution in {case}")
    inputs.pop(PLAN_FILE)
    controls = (case / CONTROL).read_bytes()
    if sha256(controls).hexdigest() != inputs[CONTROL]:
        raise ValueError(f"transient controls changed while reading {case}")
    inputs[CONTROL] = sha256(TIME_CONTROLS.sub(rb"\1 <physical time>;", controls)).hexdigest()
    return inputs, mesh


def compare_time_steps(coarse: Path, refined: Path, start: float, end: float) -> dict:
    source_coarse, base, plan_coarse = read_transient_execution(coarse)
    source_refined, fine, plan_refined = read_transient_execution(refined)
    if plan_refined.time_step_s >= plan_coarse.time_step_s:
        raise ValueError("the refined case must use a smaller physical time step")
    if not isclose(plan_coarse.duration_s, plan_refined.duration_s, rel_tol=1e-9):
        raise ValueError("time-step comparison requires the same executed model duration")
    inputs, mesh = fixed_inputs(coarse, base)
    if (inputs, mesh) != fixed_inputs(refined, fine) or base.get("run") != fine.get("run"):
        raise ValueError("time-step comparison requires the same inputs, native mesh and solver build")

    old = load_window(coarse, start, end)
    new = load_window(refined, start, end)
    manifests = old["transient_summary_sha256"], new["transient_summary_sha256"]
    if manifests != (sha256(source_coarse).hexdigest(), sha256(source_refined).hexdigest()):
        raise ValueError("an execution report changed during comparison")
    if any(not isclose(a, b, rel_tol=1e-9) for a, b in zip(
        old["sampled_time_range_s"], new["sampled_time_range_s"], strict=True,
    )):
        raise ValueError("choose window boundaries with the same first and last recorded times in both cases")

    changes = {}
    for group in ("force_n", "base_moment_nm"):
        changes[group] = {
            axis: {"mean": new[group][axis]["mean"] - old[group][axis]["mean"],
                   "minimum": new[group][axis]["minimum"]["value"] - old[group][axis]["minimum"]["value"],
                   "maximum": new[group][axis]["maximum"]["value"] - old[group][axis]["maximum"]["value"]}
            for axis in "xyz"
        }
    return {"schema_version": 1, "kind": "transient_time_step_sensitivity", "time_basis": "model_seconds",
            "time_step_refinement_ratio": plan_coarse.time_step_s / plan_refined.time_step_s,
            "coarse": old, "refined": new, "refined_minus_coarse": changes,
            "shared_mesh_sha256": mesh, "shared_model_file_sha256": inputs,
            "execution_mesh_checksums_verified": ["mesh_sha256" in entry for entry in (base, fine)]}
