"""Conservation diagnostics independently integrated from exported velocities."""

from hashlib import sha256
from math import fsum, isfinite
from pathlib import Path

from .abl_flux import outward_face_flux
from .config import Job
from .stl_mesh_report import read_boundary_inventory
from .stl_pressure import polygon_area_center
from .surface import polydata, surface_field


def patch_volume_flux(surface: Path, iteration: int, expected_count: int) -> dict:
    piece, faces = polydata(surface, iteration)
    if len(faces) != expected_count:
        raise ValueError(f"{surface.name} face count differs from the checked mesh")
    velocities = surface_field(piece, "U", len(faces), 3, surface)
    outward = [outward_face_flux(polygon_area_center(face)[0], velocities[3 * i:3 * i + 3])
               for i, face in enumerate(faces)]
    if not all(map(isfinite, outward)):
        raise ValueError(f"{surface.name} has a non-finite face volume flux")
    return {
        "face_count": len(faces), "surface_sha256": sha256(surface.read_bytes()).hexdigest(),
        "inward_flow_m3_s": fsum(-value for value in outward if value < 0),
        "outward_flow_m3_s": fsum(value for value in outward if value > 0),
        "net_outward_flow_m3_s": fsum(outward),
        "inward_face_count": sum(value < 0 for value in outward),
        "outward_face_count": sum(value > 0 for value in outward),
    }


def audit_open_boundary_flux(case: Path) -> dict:
    job = Job.read_case(case)
    boundary = read_boundary_inventory(case / "constant/polyMesh/boundary")
    patches = {}
    for name in ("inlet", "outlet"):
        paths = list((case / "ABL-VTK").rglob(f"{name}.vtp"))
        if len(paths) != 1 or not boundary.get(name, {}).get("faces"):
            raise ValueError(f"open boundary flux audit requires one final {name}.vtp export for the checked patch")
        patches[name] = patch_volume_flux(paths[0], job.solver.iterations, boundary[name]["faces"])
    inward = fsum(patch["inward_flow_m3_s"] for patch in patches.values())
    outward = fsum(patch["outward_flow_m3_s"] for patch in patches.values())
    if inward <= 0:
        raise ValueError("open boundary flux audit requires positive gross inflow")
    imbalance = fsum(patch["net_outward_flow_m3_s"] for patch in patches.values())
    return {
        "schema_version": 1, "kind": "open_boundary_volume_flux", "iteration": job.solver.iterations,
        "wind_from_deg": job.wind.from_deg, "air_density_kg_m3": job.wind.air_density_kg_m3,
        "patches": patches, "inward_flow_m3_s": inward, "outward_flow_m3_s": outward,
        "net_outward_flow_m3_s": imbalance, "net_outward_mass_flow_kg_s": imbalance * job.wind.air_density_kg_m3,
        "imbalance_percent_of_inflow": 100 * imbalance / inward,
    }
