"""Compare native OpenFOAM volume probes against observed mean velocity vectors."""

import csv
from collections import Counter
from hashlib import sha256
from io import StringIO
from math import fsum, hypot, isfinite, sqrt
from pathlib import Path

from .config import Job
from .grid_study import estimate_grid_uncertainty
from .pressure_taps import parse_taps
from .stl_context_flow import read_flow_report
from .stl_grid_study import stl_grid_cases
from .stl_summary import read_stl_summary


VELOCITY_COLUMNS = ("u_m_s", "v_m_s", "w_m_s")
DATASET_KINDS = ("wind_tunnel", "field", "synthetic")
KINETIC_COLUMN = "k_m2_s2"


def read_observed_flow(path: Path) -> tuple[dict, str, dict[str, float] | None]:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    points, _ = parse_taps(text, facade_required=False)
    reader = csv.DictReader(StringIO(text, newline=""))
    if not set(VELOCITY_COLUMNS).issubset(reader.fieldnames):
        raise ValueError(f"observation CSV needs columns {', '.join(VELOCITY_COLUMNS)}")
    values = {}
    kinetic = {} if KINETIC_COLUMN in reader.fieldnames else None
    for (identifier, _, coordinate), row in zip(points, reader, strict=True):
        try:
            velocity = tuple(float(row[name]) for name in VELOCITY_COLUMNS)
        except (TypeError, ValueError) as error:
            raise ValueError(f"invalid observed velocity on line {reader.line_num}") from error
        if not all(map(isfinite, velocity)):
            raise ValueError(f"invalid observed velocity on line {reader.line_num}")
        values[identifier] = coordinate, velocity
        if kinetic is not None:
            try:
                value = float(row[KINETIC_COLUMN])
            except (TypeError, ValueError) as error:
                raise ValueError(f"invalid observed turbulent kinetic energy on line {reader.line_num}") from error
            if not isfinite(value) or value < 0:
                raise ValueError(f"invalid observed turbulent kinetic energy on line {reader.line_num}")
            kinetic[identifier] = value
    return values, sha256(raw).hexdigest(), kinetic


def error_statistics(values: list[float]) -> tuple[float, float, float]:
    count = len(values)
    return fsum(values) / count, fsum(map(abs, values)) / count, hypot(*values) / sqrt(count)


def velocity_error(values: list[float], reference_speed: float) -> dict:
    bias, mae, rmse = error_statistics(values)
    return {
        "bias_m_s": bias,
        "mae_m_s": mae,
        "rmse_m_s": rmse,
        "rmse_fraction_of_reference_speed": rmse / reference_speed,
    }


def match_velocity_samples(probes: list, observations: dict, kinetic: dict[str, float] | None = None) -> list[dict]:
    matched = []
    seen = set()
    for probe in probes:
        if not isinstance(probe, dict) or not isinstance(probe.get("id"), str):
            raise ValueError("probe report contains a record with an invalid identifier")
        identifier = probe["id"]
        if identifier in seen or identifier not in observations:
            raise ValueError(f"unexpected or duplicate simulated probe {identifier!r}")
        coordinate, observed = observations[identifier]
        if probe.get("xyz_m") != list(coordinate):
            raise ValueError(f"coordinates differ for probe {identifier!r}")
        simulation = probe.get("velocity_xyz_m_s")
        if (not isinstance(simulation, list) or len(simulation) != 3
                or not all(type(item) in (int, float) and isfinite(item) for item in simulation)):
            raise ValueError(f"invalid simulated velocity for probe {identifier!r}")
        error = tuple(cfd - data for cfd, data in zip(simulation, observed, strict=True))
        sample = {"id": identifier, "xyz_m": coordinate, "simulated_velocity_xyz_m_s": simulation,
                  "observed_velocity_xyz_m_s": observed, "velocity_error_xyz_m_s": error}
        if kinetic is not None:
            simulated_k = probe.get(KINETIC_COLUMN)
            if type(simulated_k) not in (float, int) or not isfinite(simulated_k) or simulated_k < 0:
                raise ValueError(f"invalid simulated turbulent kinetic energy for probe {identifier!r}")
            measured_k = kinetic[identifier]
            sample.update(simulated_k_m2_s2=simulated_k, observed_k_m2_s2=measured_k,
                          k_error_m2_s2=simulated_k - measured_k)
        matched.append(sample)
        seen.add(identifier)
    if seen != observations.keys():
        raise ValueError("probe report does not cover all observation points")
    return matched


def benchmark_stl_flow(case: Path, probes: Path, observations: Path, source: str, kind: str) -> dict:
    if not source.strip() or kind not in DATASET_KINDS:
        raise ValueError("provide a dataset citation and wind_tunnel, field, or synthetic kind")
    job = Job.read_case(case)
    summary, summary_hash = read_stl_summary(case, job)
    identity = summary["mesh"]["canonical_sha256"]
    measured, observation_hash, kinetic = read_observed_flow(observations)
    simulated, probe_hash = read_flow_report(probes, summary_hash, identity)
    if (simulated.get("wind_from_deg") != job.wind.from_deg or simulated.get("iteration") != job.solver.iterations
            or simulated.get("openfoam_build") != summary["run"]["openfoam_build"]):
        raise ValueError("probe report metadata differs from selected solve")
    matches = match_velocity_samples(simulated["samples"], measured, kinetic)
    component_errors = zip(*(row["velocity_error_xyz_m_s"] for row in matches), strict=True)
    speed = job.wind.reference_speed_m_s
    reference_errors = {
        axis: velocity_error(list(errors), speed)
        for axis, errors in zip("xyz", component_errors, strict=True)
    }
    report = {
        "schema_version": 1, "kind": "stl_flow_benchmark", "observation_source": source,
        "observation_dataset_kind": kind, "observation_csv_sha256": observation_hash,
        "probe_report_sha256": probe_hash, "solver_summary_sha256": summary_hash,
        "canonical_sha256": identity, "coordinate_frame": "case_xyz_metres",
        "wind_from_deg": job.wind.from_deg, "solver_iteration": job.solver.iterations,
        "reference_speed_m_s": speed, "reference_height_m": job.wind.reference_height_m,
        "screening_status": summary["quality"]["status"],
        "point_count": len(matches), "metrics_by_axis": reference_errors, "samples": matches,
    }
    if kinetic is not None:
        bias, mae, rmse = error_statistics([sample["k_error_m2_s2"] for sample in matches])
        report["turbulent_kinetic_energy"] = {
            "bias_m2_s2": bias, "mae_m2_s2": mae, "rmse_m2_s2": rmse,
            "rmse_fraction_of_reference_speed_squared": rmse / speed**2,
        }
    return report


def benchmark_stl_flow_grid(case_probes: list[tuple[Path, Path]], observations: Path, source: str, kind: str) -> dict:
    probes = dict(case_probes)
    if len(case_probes) != 3 or len(probes) != 3:
        raise ValueError("supply three distinct imported cases and their matching flow probe reports")
    cases = stl_grid_cases(list(probes))
    sizes = [report["mesh"]["mesh_quality"]["equivalent_cell_size_m"] for _, _, report in cases]
    results = [benchmark_stl_flow(case, probes[case], observations, source, kind) for case, _, _ in cases]
    if len({result["observation_csv_sha256"] for result in results}) != 1:
        raise ValueError("observation table changed while comparing the three grids")
    observations_by_grid = [{sample["id"]: sample for sample in result["samples"]} for result in results]
    points = []
    statuses = {axis: Counter() for axis in "xyz"}
    for row in results[0]["samples"]:
        identifier = row["id"]
        velocities = [grid[identifier]["simulated_velocity_xyz_m_s"] for grid in observations_by_grid]
        sensitivities = {}
        for index, axis in enumerate("xyz"):
            result = estimate_grid_uncertainty(sizes, [vector[index] for vector in velocities])
            statuses[axis][result["status"]] += 1
            sensitivities[axis] = result
        points.append({"id": identifier, "xyz_m": row["xyz_m"],
                       "observed_velocity_xyz_m_s": row["observed_velocity_xyz_m_s"],
                       "velocity_sensitivity_by_axis": sensitivities})
    return {
        "schema_version": 1, "kind": "stl_flow_benchmark_grid", "observation_source": source,
        "observation_dataset_kind": kind, "observation_csv_sha256": results[0]["observation_csv_sha256"],
        "canonical_sha256": results[0]["canonical_sha256"], "coordinate_frame": results[0]["coordinate_frame"],
        "reference_speed_m_s": results[0]["reference_speed_m_s"], "point_count": len(points),
        "cases_fine_to_coarse": [
            {"case": str(case), "cell_count": summary["mesh"]["mesh_quality"]["cells"], "cell_size_m": size,
             "cells_per_height": job.solver.cells_per_height, "probe_report_sha256": result["probe_report_sha256"],
             "solver_summary_sha256": result["solver_summary_sha256"], "metrics_by_axis": result["metrics_by_axis"]}
            for (case, job, summary), size, result in zip(cases, sizes, results, strict=True)
        ],
        "sensitivity_status_counts_by_axis": statuses, "points": points,
    }
