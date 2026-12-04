"""Regenerate the v1 labels and hardware measurements on a Linux amd64 host with Docker."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys

from windforma.case import prepare_case
from windforma.config import Job
from windforma.pressure_benchmark import DATA, case_job, baseline_predictions, read_split, surface_targets, TARGETS
from windforma.results import summarize


REPO = Path(__file__).resolve().parents[1]
IMAGE = "opencfd/openfoam-default@sha256:1cf4efd92bfc8d5429bb924e7992e6fe481cdd7ee5974dd49ec36313cdb6cfc1"


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def native_runs(spec, work):
    ids = []
    for case in spec["cases"]:
        ids.append(case["id"])
        prepare_case(case_job(spec, case), work / case["id"])
    command = ("cat /proc/sys/kernel/random/boot_id > native-boot-id; uname -m > native-architecture; "
               "uname -r > native-kernel; sed -n 's/^model name[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo "
               "| head -1 > native-cpu; "
               'for id do (cd "$id" && ../measure native-cost.json bash run-openfoam.sh 1 >native.log 2>&1); '
               'echo "$id"; done')
    subprocess.run([REPO / "scripts/openfoam-docker", work, "bash", "-ec", command, "windforma", *ids], check=True)


def collect(spec, work, output):
    output.mkdir()
    for name in ("split.json", "LICENSE", "README.md"):
        shutil.copyfile(DATA / name, output / name)
    faces = output / "faces"
    faces.mkdir()
    records = {}
    for case in spec["cases"]:
        name = case["id"]
        folder = work / name
        job = Job.read_case(folder)
        if job != case_job(spec, case):
            raise ValueError(f"Native inputs differ for {name}")
        report = summarize(job, folder)
        table = faces / f"{name}.csv"
        shutil.copyfile(folder / "facade_pressure.csv", table)
        quality = report["quality"]
        provenance = report["provenance"]
        record = {"faces_sha256": sha256(table.read_bytes()).hexdigest(),
                  "inputs_sha256": sha256((folder / "inputs.json").read_bytes()).hexdigest(),
                  "build": provenance["openfoam_build"], "version": provenance["openfoam_version"],
                  "cells": report["mesh_cells"], "screening_status": quality["status"],
                  "residual_max": max(quality["last_initial_residuals"].values()),
                  "max_force_range": max(quality["force_coefficient_ranges_xyz"]),
                  "max_moment_range": max(quality["moment_coefficient_ranges_xyz"])}
        aggregated = surface_targets(output, name, record)
        for patch, values in aggregated.items():
            if any(abs(values[k] - report["facade_pressure"][patch][k]) > 1e-12 for k in TARGETS):
                raise ValueError(f"Native aggregation differs for {name}/{patch}")
        records[name] = record
    write_json(output / "native.json", {"schema_version": 1, "license": spec["license"], "image": IMAGE,
               "split_sha256": sha256((output / "split.json").read_bytes()).hexdigest(), "cases": records})


def profile(spec, work, output):
    model = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                  if s.startswith("model name")), platform.machine())
    if ((work / "native-boot-id").read_bytes() != Path("/proc/sys/kernel/random/boot_id").read_bytes()
            or (work / "native-cpu").read_text().strip() != model
            or (work / "native-architecture").read_text().strip() != platform.machine()
            or (work / "native-kernel").read_text().strip() != platform.release()):
        raise ValueError("Measure the native solver and Python surrogate on the same booted Linux host")
    native = {c["id"]: json.loads((work / c["id"] / "native-cost.json").read_bytes()) for c in spec["cases"]}
    measured = {}
    for case in spec["cases"]:
        if case["split"] != "test":
            continue
        name = case["id"]
        runs = []
        for _ in range(5):
            path = work / "last-inference-cost.json"
            proc = subprocess.run([work / "measure", path, sys.executable, __file__, "--predict-one", output, name],
                                  check=True, capture_output=True)
            if json.loads(proc.stdout) != baseline_predictions(output, name):
                raise ValueError(f"Measured prediction differs for {name}")
            runs.append(json.loads(path.read_bytes()))
        measured[name] = {"runs": runs, "median_wall_s": median(r["wall_s"] for r in runs),
                          "median_peak_rss_kib": median(r["peak_rss_kib"] for r in runs)}
    cpu_ids = {r["cpu"] for r in native.values()} | {r["cpu"] for m in measured.values() for r in m["runs"]}
    if len(cpu_ids) != 1:
        raise ValueError("Native and surrogate runs used different CPU affinities")
    write_json(output / "cost.json", {"schema_version": 1, "split_sha256": sha256((output / "split.json").read_bytes()).hexdigest(),
               "cpu_model": model, "logical_cpu": cpu_ids.pop(), "architecture": platform.machine(),
               "linux_kernel": platform.release(), "python": platform.python_version(), "native": native, "baseline": measured})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new native case directory, or an existing run with --collect")
    parser.add_argument("output", type=Path, help="new directory for the redistributable dataset")
    parser.add_argument("--collect", action="store_true", help="collect an existing run and repeat the Python measurements")
    args = parser.parse_args()
    work, output = args.work.resolve(), args.output.resolve()
    if output.exists():
        parser.error("Choose a new output directory")
    spec = read_split()
    work.mkdir(parents=True, exist_ok=args.collect)
    subprocess.run(["cc", "-std=c11", "-O2", "-static", REPO / "scripts/measure-pressure-command.c", "-o", work / "measure"], check=True)
    if not args.collect:
        native_runs(spec, work)
    collect(spec, work, output)
    profile(spec, work, output)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--predict-one"] and len(sys.argv) == 4:
        print(json.dumps(baseline_predictions(Path(sys.argv[2]), sys.argv[3]), allow_nan=False))
    else:
        main()
