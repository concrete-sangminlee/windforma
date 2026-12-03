"""Compare changes in loads and wall resolution for the same imported building."""

import json
from pathlib import Path

from .comparison import difference
from .config import Job
from .stl_mesh_report import stl_mesh_report
from .stl_summary import read_stl_summary


def compare_stl_solves(baseline: Path, candidate: Path, *, context_experiment: bool = False) -> dict:
    before, after = (Job.read_case(case) for case in (baseline, candidate))
    if (before.building, before.wind, before.domain) != (after.building, after.wind, after.domain):
        raise ValueError("STL comparison requires identical building dimensions, wind and domain")
    first_mesh, second_mesh = (stl_mesh_report(case) for case in (baseline, candidate))
    if first_mesh["canonical_sha256"] != second_mesh["canonical_sha256"]:
        raise ValueError("STL comparison requires the same normalized surface")

    first, first_digest = read_stl_summary(baseline, before)
    second, second_digest = read_stl_summary(candidate, after)
    context = {"baseline": first_mesh.get("context"), "candidate": second_mesh.get("context")}
    if context_experiment:
        if before != after:
            raise ValueError("surroundings experiment requires identical target, wind, domain, and solver settings")
        if first_mesh["openfoam_build"] != second_mesh["openfoam_build"]:
            raise ValueError("surroundings experiment requires the same OpenFOAM build")
        keys = ("refinement_level", "wake_refinement", "wall_layers", "near_wall_refinement")
        a, b = (json.loads((case / "stl-mesh.json").read_bytes()) for case in (baseline, candidate))
        if any(a.get(key) != b.get(key) for key in keys):
            raise ValueError("surroundings experiment requires identical meshing controls")
        levels = (first_mesh["context_refinement_level"], second_mesh["context_refinement_level"])
        if None not in levels and levels[0] != levels[1]:
            raise ValueError("surroundings experiment requires matching refinement of the two context surfaces")
        if context["baseline"] == context["candidate"]:
            raise ValueError("surroundings experiment requires a difference in context geometry")
    try:
        statuses = [report["quality"]["status"] for report in (first, second)]
        y_plus = [
            (report.get("wall_y_plus") or {}).get("building", {}).get("mean")
            for report in (first, second)
        ]
        result = {
            "schema_version": 1, "kind": "stl_solve_comparison",
            "canonical_surface_sha256": first_mesh["canonical_sha256"],
            "summary_sha256": {"baseline": first_digest, "candidate": second_digest},
            "turbulence_model": {"baseline": before.solver.turbulence_model, "candidate": after.solver.turbulence_model},
            "screening_status": {"baseline": statuses[0], "candidate": statuses[1]},
            "both_screening_passed": all(status == "screening_checks_passed" for status in statuses),
            "context": context,
            "wall_layers": {"baseline": first_mesh["wall_layer_coverage"],
                            "candidate": second_mesh["wall_layer_coverage"]},
            "changes": {
                "mesh_cells": difference(
                    first_mesh["mesh_quality"]["cells"], second_mesh["mesh_quality"]["cells"],
                ),
                "building_mean_y_plus": None if None in y_plus else difference(*y_plus),
                "along_wind_force_n": difference(first["force_n"]["along_wind"], second["force_n"]["along_wind"]),
                "overturning_moment_nm": difference(
                    first["base_moment_nm"]["overturning_resultant"],
                    second["base_moment_nm"]["overturning_resultant"],
                ),
            },
        }
        if context_experiment:
            result.update(kind="stl_surroundings_comparison", openfoam_build=first_mesh["openfoam_build"])
            result["context_refinement_levels"] = {"baseline": levels[0], "candidate": levels[1]}
            result["component_changes"] = {
                section: {
                    label: {axis: difference(a, b) for axis, a, b in zip(
                        "xyz", first[section][label], second[section][label], strict=True,
                    )}
                    for label in ("xyz", "pressure_xyz", "viscous_xyz")
                }
                for section in ("force_n", "base_moment_nm")
            }
        return result
    except (KeyError, TypeError) as error:
        raise ValueError("imported case comparison requires complete solve reports") from error
