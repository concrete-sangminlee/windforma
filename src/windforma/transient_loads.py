"""Describe signed modeled load extrema over a selected physical-time window."""

from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import fmean, pstdev

from .config import TransientPlan
from .transient import LOADS_FOLDER, SUMMARY_FILE, read_transient_loads


def load_window(case: Path, start: float, end: float) -> dict:
    raw = (case / SUMMARY_FILE).read_bytes()
    report = json.loads(raw)
    try:
        if report["schema_version"] != 1 or report["kind"] != "transient_urans_execution":
            raise ValueError("the case needs a completed transient URANS execution")
        settings = report["plan"]
        plan = TransientPlan(settings["time_step_s"], settings["steps"])
    except (KeyError, TypeError) as error:
        raise ValueError("the case needs a completed transient URANS execution") from error
    if (not isfinite(start) or not isfinite(end) or not 0 <= start < end
            or (end > plan.duration_s and not isclose(end, plan.duration_s, rel_tol=1e-9))):
        raise ValueError("choose increasing finite window bounds within the executed model time")

    files = tuple((LOADS_FOLDER / file).as_posix() for file in ("force.dat", "moment.dat"))
    contents = {file: (case / file).read_bytes() for file in files}
    fingerprints = {file: sha256(data).hexdigest() for file, data in contents.items()}
    if fingerprints != report.get("pressure_and_viscous_load_sha256"):
        raise ValueError("transient load files differ from the recorded execution")
    force, moment = (read_transient_loads(case / file, plan, data) for file, data in contents.items())
    samples = [(f[0], f[1:4], m[1:4]) for f, m in zip(force, moment, strict=True)
               if (f[0] >= start or isclose(f[0], start, rel_tol=1e-9))
               and (f[0] <= end or isclose(f[0], end, rel_tol=1e-9))]
    if not samples:
        raise ValueError("the selected model-time window contains no load samples")

    def component(group: int, axis: int) -> dict:
        values = [sample[group][axis] for sample in samples]

        def at(index: int) -> dict:
            time, force_xyz, moment_xyz = samples[index]
            return {"value": values[index], "time_s": time,
                    "force_xyz_n": force_xyz, "base_moment_xyz_nm": moment_xyz}

        return {"mean": fmean(values), "sampled_standard_deviation": pstdev(values),
                "minimum": at(min(range(len(values)), key=values.__getitem__)),
                "maximum": at(max(range(len(values)), key=values.__getitem__))}

    return {
        "schema_version": 1, "kind": "transient_urans_load_window", "load_basis": "modeled_discrete_samples",
        "time_basis": "model_seconds", "sample_count": len(samples), "time_step_s": plan.time_step_s,
        "requested_window_s": (start, end), "sampled_time_range_s": (samples[0][0], samples[-1][0]),
        "force_n": {name: component(1, index) for index, name in enumerate("xyz")},
        "base_moment_nm": {name: component(2, index) for index, name in enumerate("xyz")},
        "transient_summary_sha256": sha256(raw).hexdigest(), "load_files_sha256": fingerprints,
    }
