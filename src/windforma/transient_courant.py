"""Pair native pre-step Courant numbers with physical time."""

from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path
import re
from statistics import fmean

from .config import TransientPlan
from .transient import read_transient_execution


COURANT = re.compile(r"Courant Number mean: (\S+) max: (\S+)")


def courant_samples(log: str, plan: TransientPlan) -> list[dict]:
    lines = iter(log.splitlines())
    if "Starting time loop" not in lines:
        raise ValueError("pimpleFoam log is missing the physical time loop")
    observed = None
    samples = []
    for line in lines:
        match = COURANT.fullmatch(line.strip())
        if match:
            if observed is not None:
                raise ValueError("more than one Courant record precedes a physical step")
            observed = tuple(map(float, match.groups()))
        elif line.startswith("Time = "):
            time = float(line.removeprefix("Time = "))
            if observed is None or not isclose(time, (len(samples) + 1) * plan.time_step_s, rel_tol=1e-9):
                raise ValueError("pimpleFoam Courant records do not match the planned physical steps")
            mean, maximum = observed
            if not 0 <= mean <= maximum or not isfinite(maximum):
                raise ValueError("invalid Courant numbers in pimpleFoam log")
            samples.append({"time_s": time, "domain_mean": mean, "cell_maximum": maximum})
            observed = None
    if len(samples) != plan.steps or observed is not None:
        raise ValueError("pimpleFoam Courant records do not match the planned physical steps")
    return samples


def courant_report(case: Path, maximum_limit: float | None) -> dict:
    if maximum_limit is not None and (not isfinite(maximum_limit) or maximum_limit <= 0):
        raise ValueError("maximum Courant limit must be positive and finite")
    source, execution, plan = read_transient_execution(case)
    raw = (case / "log.pimpleFoam").read_bytes()
    digest = sha256(raw).hexdigest()
    recorded = execution.get("solver_log_sha256")
    if recorded is not None and digest != recorded:
        raise ValueError("pimpleFoam solver log differs from the recorded execution")
    samples = courant_samples(raw.decode("utf-8"), plan)
    peak = max(samples, key=lambda row: row["cell_maximum"])
    count = None if maximum_limit is None else sum(row["cell_maximum"] > maximum_limit for row in samples)
    return {
        "schema_version": 1, "kind": "transient_pre_step_courant", "time_basis": "model_seconds",
        "samples": samples, "sample_count": len(samples), "largest_cell_maximum": peak,
        "average_domain_mean": fmean(row["domain_mean"] for row in samples),
        "maximum_courant_limit": maximum_limit, "steps_above_limit": count,
        "limit_met": None if count is None else count == 0,
        "transient_summary_sha256": sha256(source).hexdigest(), "solver_log_sha256": digest,
        "log_matches_execution_checksum": True if recorded is not None else None,
    }
