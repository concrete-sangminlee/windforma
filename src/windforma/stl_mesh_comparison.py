"""Compare validated imported meshes before attaching a solver."""

from pathlib import Path

from .comparison import difference
from .config import Job
from .stl_mesh_report import stl_mesh_report


def compare_stl_meshes(baseline: Path, candidate: Path) -> dict:
    original, revised = Job.read_case(baseline), Job.read_case(candidate)
    if (original.building, original.wind, original.domain) != (revised.building, revised.wind, revised.domain):
        raise ValueError("mesh comparison requires identical imported geometry dimensions, wind, and domain")
    first, second = (stl_mesh_report(case) for case in (baseline, candidate))
    if first["canonical_sha256"] != second["canonical_sha256"]:
        raise ValueError("mesh comparison requires the same normalized STL")
    if first.get("context") != second.get("context"):
        raise ValueError("mesh comparison requires the same surrounding geometry")
    geometry = first["geometry_volume_m3"]
    if geometry != second["geometry_volume_m3"]:
        raise ValueError("imported mesh manifests disagree on the STL volume")

    first_grid, second_grid = first["mesh_quality"], second["mesh_quality"]
    metrics = ("cells", "max_aspect_ratio", "max_non_orthogonality_deg", "max_skewness",
               "min_cell_volume_m3", "equivalent_cell_size_m")
    return {
        "schema_version": 1, "kind": "stl_mesh_comparison",
        "canonical_surface_sha256": first["canonical_sha256"],
        "geometry_volume_m3": geometry,
        "openfoam_build": {"baseline": first["openfoam_build"], "candidate": second["openfoam_build"]},
        "grid_metrics": {key: difference(first_grid[key], second_grid[key]) for key in metrics},
        "building_wall_faces": difference(
            first["patches"]["building"]["faces"], second["patches"]["building"]["faces"],
        ),
        "context_wall_faces": None if first.get("context") is None else difference(
            first["patches"]["context"]["faces"], second["patches"]["context"]["faces"],
        ),
        "absolute_volume_error_percent": difference(
            abs(first["removed_volume_error_percent"]), abs(second["removed_volume_error_percent"]),
        ),
        "wall_layer_coverage": {"baseline": first["wall_layer_coverage"],
                                "candidate": second["wall_layer_coverage"]},
    }
