"""Reproduce the flat-ground roughness step with the pinned OpenFOAM solver."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from windforma.abl_comparison import compare_profiles
from windforma.abl_probes import sample_empty_abl
from windforma.config import Job
from windforma.empty_abl import solve_empty_abl


ROOT = Path(__file__).resolve().parents[1]
FRACTIONS = [0.1, 0.4, 0.75]
HEIGHTS = [5, 10, 20, 40, 80]


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def verify(scalar, uniform, step):
    original = json.loads((scalar / "probes.json").read_bytes())
    control = json.loads((uniform / "probes.json").read_bytes())
    pairs = list(zip(original["samples"], control["samples"], strict=True))
    if len(pairs) != len(FRACTIONS) * len(HEIGHTS):
        raise ValueError("Expected three stations and five probe heights.")
    checks = {}
    for name, unit in (("velocity_xyz_m_s", "m/s"), ("k_m2_s2", "m²/s²"), ("epsilon_m2_s3", "m²/s³")):
        deltas = []
        for left, right in pairs:
            if left["xyz_m"] != right["xyz_m"]:
                raise ValueError("Control probe coordinates differ.")
            a, b = left[name], right[name]
            if isinstance(a, list):
                deltas.extend(abs(x - y) for x, y in zip(a, b, strict=True))
            else:
                deltas.append(abs(a - b))
        checks[name] = {"maximum_absolute_difference": max(deltas), "unit": unit, "absolute_tolerance": 1e-6}
        if max(deltas) > 1e-6:
            raise ValueError(f"Uniform raster differs from scalar ground for {name}.")
    control_comparison = compare_profiles(scalar, scalar / "probes.json", uniform, uniform / "probes.json",
                                          vary_ground_roughness=True)
    response = compare_profiles(uniform, uniform / "probes.json", step, step / "probes.json", vary_ground_roughness=True)
    if any(case["screening_status"] != "screening_checks_passed" for comparison in (control_comparison, response)
           for case in (comparison["baseline"], comparison["candidate"])):
        raise ValueError("A solver screening check failed.")
    terrain = response["ground_roughness"]
    base, changed = terrain["baseline_map"], terrain["candidate_map"]
    if (base["ground_faces"] != changed["ground_faces"] or base["min_z0_m"] != base["max_z0_m"]
            or (changed["min_z0_m"], changed["max_z0_m"]) != (0.1, 0.45)):
        raise ValueError("The wall assignments differ from the reference experiment.")
    if [station["station_fraction"] for station in response["stations"]] != FRACTIONS:
        raise ValueError("Unexpected comparison stations.")
    downstream = response["stations"][-1]["sample_changes"]
    if [point["xyz_m"][2] for point in downstream] != HEIGHTS or downstream[0]["along_wind_velocity_m_s"]["difference"] >= -0.1:
        raise ValueError("Expected a near-ground speed reduction exceeding 0.1 m/s at the downstream station.")
    solver = json.loads((step / "abl-summary.json").read_bytes())
    return {"schema_version": 1, "kind": "empty_abl_ground_map_check", "solver": solver["run"],
            "mesh_cells": solver["mesh_quality"]["cells"], "inputs_sha256": original["inputs_sha256"],
            "uniform_vs_scalar": checks, "uniform_vs_step": response}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scalar", type=Path, help="solved examples/box.toml with the documented probes.json")
    parser.add_argument("output", type=Path, help="new directory for the uniform and step runs")
    parser.add_argument("--foam-launcher", required=True)
    args = parser.parse_args()
    job = Job.read(ROOT / "examples/box.toml")
    args.output.mkdir(parents=True, exist_ok=False)
    step_map = ROOT / "examples/ground-roughness-step.json"
    raster = json.loads(step_map.read_bytes())
    raster.update(source="Windforma uniform control", z0_m_south_to_north=[
        [job.wind.effective_ground_roughness_length_m for _ in row] for row in raster["z0_m_south_to_north"]])
    control_map = args.output / "uniform-map.json"
    save(control_map, raster)
    uniform, step = (args.output / name for name in ("uniform", "step"))
    for case, mapping in ((uniform, control_map), (step, step_map)):
        report = solve_empty_abl(job, case, args.foam_launcher, ground_map=mapping)
        if report["ground_roughness"]["map_sha256"] != sha256(mapping.read_bytes()).hexdigest():
            raise ValueError("Unexpected map fingerprint.")
        save(case / "probes.json", sample_empty_abl(case, FRACTIONS, HEIGHTS, args.foam_launcher))
    save(args.output / "comparison.json", verify(args.scalar, uniform, step))


if __name__ == "__main__":
    main()
