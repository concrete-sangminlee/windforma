"""Compare archived volume probes from a controlled surroundings experiment."""

from hashlib import sha256
import json
from pathlib import Path

from .comparison import difference
from .stl_comparison import compare_stl_solves


def read_flow_report(path: Path, summary_sha256: str, canonical_sha256: str) -> tuple[dict, str]:
    raw = path.read_bytes()
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("kind") != "stl_flow_probes"
            or data.get("source_summary_sha256") != summary_sha256 or data.get("canonical_sha256") != canonical_sha256
            or not isinstance(data.get("samples"), list) or not data["samples"]
            or not isinstance(data.get("points_sha256"), str)):
        raise ValueError(f"flow probe report does not belong to the selected solved case: {path}")
    return data, sha256(raw).hexdigest()


def compare_context_flow(baseline: Path, baseline_report: Path, candidate: Path, candidate_report: Path) -> dict:
    match = compare_stl_solves(baseline, candidate, context_experiment=True)
    identity = match["canonical_surface_sha256"]
    first, first_hash = read_flow_report(baseline_report, match["summary_sha256"]["baseline"], identity)
    second, second_hash = read_flow_report(candidate_report, match["summary_sha256"]["candidate"], identity)
    if first["points_sha256"] != second["points_sha256"]:
        raise ValueError("surroundings flow comparison requires the same probe coordinate file")
    if first["wind_from_deg"] != second["wind_from_deg"] or first["openfoam_build"] != second["openfoam_build"]:
        raise ValueError("surroundings flow comparison requires the same wind direction and OpenFOAM build")
    decay = "omega_per_s" if match["turbulence_model"]["baseline"] == "kOmegaSST" else "epsilon_m2_s3"
    keys = ("mean_speed_m_s", "speed_ratio", "along_wind_velocity_m_s", "pressure_pa", "k_m2_s2", decay)
    samples = []
    try:
        for a, b in zip(first["samples"], second["samples"], strict=True):
            if (a["id"], a["xyz_m"]) != (b["id"], b["xyz_m"]):
                raise ValueError("surroundings flow comparison requires identical probe IDs and coordinates")
            values = {key: difference(a[key], b[key]) for key in keys}
            samples.append({"id": a["id"], "xyz_m": a["xyz_m"], **values})
    except (TypeError, KeyError) as error:
        raise ValueError("flow probes are missing coordinates or measured fields") from error
    return {
        "schema_version": 1, "kind": "stl_surroundings_flow_comparison", "canonical_sha256": identity,
        "wind_from_deg": first["wind_from_deg"], "points_sha256": first["points_sha256"],
        "probe_report_sha256": {"baseline": first_hash, "candidate": second_hash},
        "context": match["context"], "screening_status": match["screening_status"],
        "both_screening_passed": match["both_screening_passed"], "samples": samples,
    }
