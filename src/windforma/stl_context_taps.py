"""Compare local cladding pressures at matched coordinates across scenes."""

from hashlib import sha256
from pathlib import Path

from .comparison import difference
from .pressure_taps import parse_taps
from .stl_comparison import compare_stl_solves
from .stl_taps import sample_stl_coordinates


def compare_context_pressure(baseline: Path, candidate: Path, taps_path: Path, max_distance_m: float) -> dict:
    return compare_context_pressure_data(baseline, candidate, taps_path.read_bytes(), max_distance_m)


def compare_context_pressure_data(baseline: Path, candidate: Path, raw: bytes, max_distance_m: float) -> dict:
    match = compare_stl_solves(baseline, candidate, context_experiment=True)
    taps, _ = parse_taps(raw.decode("utf-8-sig"), facade_required=False)
    first, second = (sample_stl_coordinates(case, taps, max_distance_m) for case in (baseline, candidate))
    samples = []
    for a, b in zip(first["samples"], second["samples"], strict=True):
        samples.append({"id": a["id"], "xyz_m": a["xyz_m"], "cp": difference(a["cp"], b["cp"]),
                        "pressure_pa": difference(a["pressure_pa"], b["pressure_pa"]), "baseline": a, "candidate": b})
    return {
        "schema_version": 1, "kind": "stl_surroundings_pressure_comparison",
        "taps_sha256": sha256(raw).hexdigest(), "max_distance_m": max_distance_m,
        "wind_from_deg": first["wind_from_deg"], "reference_dynamic_pressure_pa": first["reference_dynamic_pressure_pa"],
        "canonical_surface_sha256": match["canonical_surface_sha256"], "summary_sha256": match["summary_sha256"],
        "context": match["context"], "both_screening_passed": match["both_screening_passed"],
        "screening_status": match["screening_status"], "samples": samples,
    }
