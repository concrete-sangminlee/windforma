"""Assess profile drift in the solved empty atmospheric boundary layer."""

from hashlib import sha256
import json
from math import dist, fsum, isfinite, sqrt
from pathlib import Path

from .abl_profile import inlet_sample
from .config import Job
from .ground_map import terrain_identity


def audit_profile_drift(case: Path, probes: Path, limit_percent: float | None = None) -> dict:
    if limit_percent is not None and (not isfinite(limit_percent) or limit_percent < 0):
        raise ValueError("speed deviation limit must be finite and nonnegative")
    job = Job.read_case(case)
    initial = (case / "inputs.json").read_bytes()
    source = probes.read_bytes()
    data = json.loads(source)
    summary = json.loads((case / "abl-summary.json").read_bytes())
    if (not isinstance(data, dict) or data.get("schema_version") != 1
            or data.get("kind") != "empty_abl_probes" or data.get("iteration") != job.solver.iterations
            or data.get("inputs_sha256") != sha256(initial).hexdigest()):
        raise ValueError("probe report does not match the solved case inputs")
    if not isinstance(summary, dict) or summary.get("kind") != "empty_abl":
        raise ValueError("profile audit requires a solved empty-domain case")
    if terrain_identity(case, summary) != data.get("ground_roughness_identity"):
        raise ValueError("Probe report does not match the solved ground roughness.")
    rows = data.get("samples")
    if not isinstance(rows, list) or not rows:
        raise ValueError("probe report contains no samples")

    stations: dict[float, list[dict]] = {}
    points = set()
    dx, dy = job.wind.direction
    for row in rows:
        try:
            fraction = row["station_fraction"]
            coords, velocity = tuple(row["xyz_m"]), tuple(row["velocity_xyz_m_s"])
            k, epsilon = row["k_m2_s2"], row["epsilon_m2_s3"]
        except (KeyError, TypeError) as error:
            raise ValueError("incomplete ABL probe sample") from error
        if (not all(type(value) in (int, float) and isfinite(value)
                    for value in (fraction, *coords, *velocity, k, epsilon))
                or len(coords) != 3 or len(velocity) != 3 or not 0 < fraction < 1
                or coords[2] <= 0 or min(k, epsilon) < 0 or (fraction, coords[2]) in points):
            raise ValueError("invalid or duplicate ABL probe sample")
        points.add((fraction, coords[2]))
        expected = inlet_sample(job.wind, coords[2])
        speed_error = dist(velocity, expected["velocity_xyz_m_s"])
        stations.setdefault(fraction, []).append({
            "height_m": coords[2],
            "xyz_m": coords,
            "along_wind_velocity_m_s": velocity[0] * dx + velocity[1] * dy,
            "k_m2_s2": k,
            "epsilon_m2_s3": epsilon,
            "velocity_vector_error_m_s": speed_error,
            "velocity_vector_error_percent_of_reference_speed": 100 * speed_error / job.wind.reference_speed_m_s,
            "k_relative_error_percent": 100 * (k / expected["k_m2_s2"] - 1),
            "epsilon_relative_error_percent": 100 * (epsilon / expected["epsilon_m2_s3"] - 1),
        })

    profiles = []
    all_errors = []
    field = "velocity_vector_error_percent_of_reference_speed"
    for fraction, values in sorted(stations.items()):
        errors = [value[field] for value in values]
        all_errors.extend(errors)
        profiles.append({
            "station_fraction": fraction,
            "max_velocity_error_percent": max(errors),
            "rmse_velocity_error_percent": sqrt(fsum(error**2 for error in errors) / len(errors)),
            "samples": sorted(values, key=lambda value: value["height_m"]),
        })
    maximum = max(all_errors)
    return {
        "kind": "empty_abl_profile_audit",
        "schema_version": 1,
        "probes_sha256": sha256(source).hexdigest(),
        "screening_status": summary["screening_status"],
        "max_velocity_error_percent": maximum,
        "velocity_error_limit_percent": limit_percent,
        "velocity_error_limit_passed": None if limit_percent is None else maximum <= limit_percent,
        "stations": profiles,
        **({"ground_roughness": summary["ground_roughness"]} if "ground_roughness" in summary else {}),
    }
