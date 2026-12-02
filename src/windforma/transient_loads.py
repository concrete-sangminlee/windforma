"""Describe and export modeled loads over a selected physical-time window."""

import csv
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path
from statistics import fmean, pstdev
from typing import TextIO

from .transient import LES_EXECUTION, LOADS_FOLDER, read_transient_execution, read_transient_loads


def load_samples(case: Path, start: float, end: float, *, pressure_only: bool = False) -> tuple[list[tuple], dict]:
    raw, report, plan = read_transient_execution(case)
    if (not isfinite(start) or not isfinite(end) or not 0 <= start < end
            or (end > plan.duration_s and not isclose(end, plan.duration_s, rel_tol=1e-9))):
        raise ValueError("choose increasing finite window bounds within the executed model time")

    files = tuple((LOADS_FOLDER / file).as_posix() for file in ("force.dat", "moment.dat"))
    contents = {file: (case / file).read_bytes() for file in files}
    fingerprints = {file: sha256(data).hexdigest() for file, data in contents.items()}
    if fingerprints != report.get("pressure_and_viscous_load_sha256"):
        raise ValueError("transient load files differ from the recorded execution")
    force, moment = (read_transient_loads(case / file, plan, data) for file, data in contents.items())
    components = slice(4, 7) if pressure_only else slice(1, 4)
    samples = [(f[0], f[components], m[components]) for f, m in zip(force, moment, strict=True)
               if (f[0] >= start or isclose(f[0], start, rel_tol=1e-9))
               and (f[0] <= end or isclose(f[0], end, rel_tol=1e-9))]
    if not samples:
        raise ValueError("the selected model-time window contains no load samples")
    evidence = {
        "time_basis": "model_seconds", "sample_count": len(samples), "time_step_s": plan.time_step_s,
        "requested_window_s": (start, end), "sampled_time_range_s": (samples[0][0], samples[-1][0]),
        "transient_summary_sha256": sha256(raw).hexdigest(), "load_files_sha256": fingerprints,
    }
    if report["kind"] == LES_EXECUTION:
        evidence["flow_model"] = "smagorinsky_les_with_dfsem_inlet"
        evidence["inlet_turbulence"] = report["plan"]["inlet_turbulence"]
    return samples, evidence


def export_load_series(case: Path, start: float, end: float, output: TextIO) -> None:
    samples, _ = load_samples(case, start, end)
    table = csv.writer(output, lineterminator="\n")
    table.writerow(("model_time_s", "fx_n", "fy_n", "fz_n", "mx_nm", "my_nm", "mz_nm"))
    table.writerows((time, *force, *moment) for time, force, moment in samples)


def load_window(case: Path, start: float, end: float) -> dict:
    samples, evidence = load_samples(case, start, end)

    def component(group: int, axis: int) -> dict:
        values = [sample[group][axis] for sample in samples]

        def at(index: int) -> dict:
            time, force_xyz, moment_xyz = samples[index]
            return {"value": values[index], "time_s": time,
                    "force_xyz_n": force_xyz, "base_moment_xyz_nm": moment_xyz}

        return {"mean": fmean(values), "sampled_standard_deviation": pstdev(values),
                "minimum": at(min(range(len(values)), key=values.__getitem__)),
                "maximum": at(max(range(len(values)), key=values.__getitem__))}

    kind = "transient_les_load_window" if "flow_model" in evidence else "transient_urans_load_window"
    return {
        "schema_version": 1, "kind": kind, "load_basis": "modeled_discrete_samples",
        **evidence,
        "force_n": {name: component(1, index) for index, name in enumerate("xyz")},
        "base_moment_nm": {name: component(2, index) for index, name in enumerate("xyz")},
    }
