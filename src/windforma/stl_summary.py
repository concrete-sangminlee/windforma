"""Read an imported solver report and check its execution provenance."""

from hashlib import sha256
import json
from pathlib import Path

from .config import Job
from .stl_provenance import verify_stl_inputs


def read_stl_summary(case: Path, job: Job) -> tuple[dict, str]:
    source = (case / "stl-summary.json").read_bytes()
    report = json.loads(source)
    if (not isinstance(report, dict) or report.get("schema_version") != 1
            or report.get("kind") != "stl_steady_rans"
            or report.get("solver_iteration") != job.solver.iterations
            or report.get("wind_from_deg") != job.wind.from_deg
            or report.get("turbulence_model", "kEpsilon") != job.solver.turbulence_model):
        raise ValueError("imported solver report does not match case inputs")

    inputs = verify_stl_inputs(case)
    if inputs["status"] == "verified" and report.get("execution_inputs") != inputs:
        raise ValueError("imported solver report is not tied to this execution snapshot; regenerate it")
    return report, sha256(source).hexdigest()
