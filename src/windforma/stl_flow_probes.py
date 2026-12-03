"""Sample steady flow at physical points around an imported building."""

from hashlib import sha256
from math import hypot
from pathlib import Path

from .abl_probes import sample_volume_fields
from .config import Job
from .domain_diagnostics import domain_bounds
from .pressure_taps import parse_taps
from .provenance import read_build
from .stl_summary import read_stl_summary


def sample_stl_flow(case: Path, points: Path, launcher: str | None = None) -> dict:
    data = points.read_bytes()
    taps, _ = parse_taps(data.decode("utf-8-sig"), facade_required=False)
    return {**sample_stl_flow_points(case, taps, launcher), "points_sha256": sha256(data).hexdigest()}


def sample_stl_flow_points(case: Path, points: list, launcher: str | None) -> dict:
    job = Job.read_case(case)
    report, summary_hash = read_stl_summary(case, job)
    lower, upper = domain_bounds((case / "log.checkMesh").read_text(encoding="utf-8"))
    locations = []
    for identifier, _, location in points:
        if not all(lo < value < hi for value, lo, hi in zip(location, lower, upper, strict=True)):
            raise ValueError(f"flow probe {identifier!r} must lie strictly inside the case domain")
        locations.append(location)
    iteration = job.solver.iterations
    dissipation = job.solver.dissipation_field
    key = "omega_per_s" if dissipation == "omega" else "epsilon_m2_s3"
    fields, output = sample_volume_fields(case, iteration, locations, {"U": 3, "p": 1, "k": 1, dissipation: 1}, launcher)
    build, _ = read_build((case / output / "postProcess.log").read_text(encoding="utf-8"))
    if report["run"]["openfoam_build"] != build:
        raise ValueError("the probe executable and saved solver results used different OpenFOAM builds")
    dx, dy = job.wind.direction
    samples = []
    for index, (identifier, _, location) in enumerate(points):
        velocity = fields["U"][3 * index:3 * index + 3]
        speed = hypot(*velocity)
        samples.append({
            "id": identifier, "xyz_m": location, "velocity_xyz_m_s": velocity,
            "mean_speed_m_s": speed, "speed_ratio": speed / job.wind.reference_speed_m_s,
            "along_wind_velocity_m_s": velocity[0] * dx + velocity[1] * dy,
            "pressure_pa": fields["p"][index] * job.wind.air_density_kg_m3,
            "k_m2_s2": fields["k"][index], key: fields[dissipation][index],
        })
    return {
        "schema_version": 1, "kind": "stl_flow_probes", "iteration": iteration,
        "wind_from_deg": job.wind.from_deg, "screening_status": report["quality"]["status"],
        "reference_speed_m_s": job.wind.reference_speed_m_s, "reference_height_m": job.wind.reference_height_m,
        "canonical_sha256": report["mesh"]["canonical_sha256"], "source_summary_sha256": summary_hash,
        "openfoam_build": build, "raw_output": output, "samples": samples,
    }
