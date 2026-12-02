"""Compare native OpenFOAM volume probes against observed mean velocity vectors."""

import csv
from hashlib import sha256
from io import StringIO
from math import fsum, hypot, isfinite, sqrt
from pathlib import Path

from .config import Job
from .pressure_taps import parse_taps
from .stl_context_flow import read_flow_report
from .stl_summary import read_stl_summary


VELOCITY_COLUMNS = ("u_m_s", "v_m_s", "w_m_s")
DATASET_KINDS = ("wind_tunnel", "field", "synthetic")


def read_observed_flow(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    points, _ = parse_taps(text, facade_required=False)
    reader = csv.DictReader(StringIO(text, newline=""))
    if not set(VELOCITY_COLUMNS).issubset(reader.fieldnames):
        raise ValueError(f"observation CSV needs columns {', '.join(VELOCITY_COLUMNS)}")
    values = {}
    for (identifier, _, coordinate), row in zip(points, reader, strict=True):
        try:
            velocity = tuple(float(row[name]) for name in VELOCITY_COLUMNS)
        except (TypeError, ValueError) as error:
            raise ValueError(f"invalid observed velocity on line {reader.line_num}") from error
        if not all(map(isfinite, velocity)):
            raise ValueError(f"invalid observed velocity on line {reader.line_num}")
        values[identifier] = coordinate, velocity
    return values, sha256(raw).hexdigest()


def velocity_error(values: list[float], reference_speed: float) -> dict:
    count = len(values)
    rmse = hypot(*values) / sqrt(count)
    return {
        "bias_m_s": fsum(values) / count,
        "mae_m_s": fsum(map(abs, values)) / count,
        "rmse_m_s": rmse,
        "rmse_fraction_of_reference_speed": rmse / reference_speed,
    }


def match_velocity_samples(probes: list, observations: dict) -> list[dict]:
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
        matched.append({"id": identifier, "xyz_m": coordinate, "simulated_velocity_xyz_m_s": simulation,
                        "observed_velocity_xyz_m_s": observed, "velocity_error_xyz_m_s": error})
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
    measured, observation_hash = read_observed_flow(observations)
    simulated, probe_hash = read_flow_report(probes, summary_hash, identity)
    if (simulated.get("wind_from_deg") != job.wind.from_deg or simulated.get("iteration") != job.solver.iterations
            or simulated.get("openfoam_build") != summary["run"]["openfoam_build"]):
        raise ValueError("probe report metadata differs from selected solve")
    matches = match_velocity_samples(simulated["samples"], measured)
    component_errors = zip(*(row["velocity_error_xyz_m_s"] for row in matches), strict=True)
    speed = job.wind.reference_speed_m_s
    reference_errors = {
        axis: velocity_error(list(errors), speed)
        for axis, errors in zip("xyz", component_errors, strict=True)
    }
    return {
        "schema_version": 1, "kind": "stl_flow_benchmark", "observation_source": source,
        "observation_dataset_kind": kind, "observation_csv_sha256": observation_hash,
        "probe_report_sha256": probe_hash, "solver_summary_sha256": summary_hash,
        "canonical_sha256": identity, "coordinate_frame": "case_xyz_metres",
        "wind_from_deg": job.wind.from_deg, "solver_iteration": job.solver.iterations,
        "reference_speed_m_s": speed, "reference_height_m": job.wind.reference_height_m,
        "screening_status": summary["quality"]["status"],
        "point_count": len(matches), "metrics_by_axis": reference_errors, "samples": matches,
    }
