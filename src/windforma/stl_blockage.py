"""Measure directional blockage using a CAD silhouette and exported inlet faces."""

from hashlib import sha256
from math import fsum, isclose, isfinite
from pathlib import Path

from .config import Job
from .domain_diagnostics import domain_diagnostics
from .stl_context import SCENE_SURFACE
from .stl_mesh_report import stl_mesh_report
from .stl_pressure import polygon_area_center
from .stl_projection import project_stl
from .stl_provenance import verify_stl_inputs
from .surface import polydata


def stl_blockage(case: Path, maximum_percent: float | None = None, *, scope: str = "target") -> dict:
    if maximum_percent is not None and (not isfinite(maximum_percent) or not 0 <= maximum_percent <= 100):
        raise ValueError("maximum blockage percent must be in [0, 100]")
    if scope not in ("target", "scene"):
        raise ValueError("blockage scope must be target or scene")
    job = Job.read_case(case)
    inputs = verify_stl_inputs(case)
    mesh = stl_mesh_report(case)
    projection = project_stl(case / "constant/triSurface/building.stl", 1, [job.wind.from_deg])
    if projection["source_sha256"] != mesh["canonical_sha256"]:
        raise ValueError("projected STL checksum does not match the audited mesh")
    scene = projection
    if mesh["context"] is not None:
        scene = project_stl(case / SCENE_SURFACE, 1, [job.wind.from_deg])
        if scene["source_sha256"] != mesh["context"]["scene_sha256"]:
            raise ValueError("projected scene checksum does not match the audited mesh")

    paths = list((case / "ABL-VTK").rglob("inlet.vtp"))
    if len(paths) != 1:
        raise ValueError("blockage audit requires one final inlet VTP export")
    surface = paths[0]
    _, faces = polydata(surface, job.solver.iterations)
    if len(faces) != mesh["patches"]["inlet"]["faces"]:
        raise ValueError("exported inlet face count differs from the checked mesh")
    dx, dy = job.wind.direction
    areas = []
    for face in faces:
        (ax, ay, _), _center = polygon_area_center(face)
        area_normal_to_wind = -(ax * dx + ay * dy)
        if not isfinite(area_normal_to_wind) or area_normal_to_wind <= 0:
            raise ValueError("the exported inlet contains faces that do not face the wind")
        areas.append(area_normal_to_wind)
    measured_inlet_area = fsum(areas)
    projected_building = projection["directions"][0]["projected_area_m2"]
    projected_scene = scene["directions"][0]["projected_area_m2"]
    if projected_scene < projected_building and not isclose(projected_scene, projected_building, rel_tol=1e-10):
        raise ValueError("combined scene projection must contain the target silhouette")
    bounds = domain_diagnostics((case / "log.checkMesh").read_text(encoding="utf-8"), job, projected_building)
    expected_inlet_area = bounds.pop("projected_inlet_area_m2")
    bounds.pop("projected_inlet_blockage_percent")
    if not 0 < projected_scene < measured_inlet_area:
        raise ValueError("scene silhouette area must fit inside the projected inlet area")
    target_percent = 100 * projected_building / measured_inlet_area
    scene_percent = 100 * projected_scene / measured_inlet_area
    percent = target_percent if scope == "target" else scene_percent
    return {
        "schema_version": 1, "kind": "stl_blockage_audit", "wind_from_deg": job.wind.from_deg,
        "execution_input_status": inputs["status"], "inlet_surface_sha256": sha256(surface.read_bytes()).hexdigest(),
        "inlet_face_count": len(faces), "building_projection": projection, "scene_projection": scene,
        "projected_building_area_m2": projected_building, "projected_inlet_area_m2": measured_inlet_area,
        "projected_scene_area_m2": projected_scene,
        "projected_domain_area_m2": expected_inlet_area,
        "inlet_area_difference_percent": 100 * (measured_inlet_area / expected_inlet_area - 1),
        "blockage_percent": percent, "maximum_blockage_percent": maximum_percent,
        "target_blockage_percent": target_percent, "scene_blockage_percent": scene_percent, "blockage_scope": scope,
        "blockage_limit_met": None if maximum_percent is None else percent <= maximum_percent,
        "domain": bounds,
    }
