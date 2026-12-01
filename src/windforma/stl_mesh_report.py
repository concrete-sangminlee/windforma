"""Audit a completed imported-geometry mesh and its boundary inventory."""

from dataclasses import asdict
from hashlib import sha256
import json
from math import isfinite, prod
from pathlib import Path
import re

from .domain_diagnostics import domain_bounds
from .mesh_quality import read_mesh_quality
from .provenance import read_build
from .stl_context import context_refinement_level, verified_context
from .stl_layers import retained_layer_report
from .stl_provenance import verify_checked_mesh


def read_boundary_inventory(path: Path) -> dict:
    text = path.read_text(encoding="ascii")
    patches = {}
    for match in re.finditer(r"^\s*([^\s{}()]+)\s*\n\s*\{([^{}]*)\}", text, re.MULTILINE):
        name, content = match.groups()
        if name == "FoamFile":
            continue
        kind = re.search(r"\btype\s+(\S+?)\s*;", content)
        count = re.search(r"\bnFaces\s+(\d+)\s*;", content)
        if name in patches or not kind or not count:
            raise ValueError(f"invalid OpenFOAM boundary patch {name!r} in {path}")
        patches[name] = {"type": kind[1], "faces": int(count[1])}
    if not patches:
        raise ValueError(f"no OpenFOAM patches found in {path}")
    return patches


def stl_mesh_report(case: Path) -> dict:
    checked_mesh = verify_checked_mesh(case)
    manifest = json.loads((case / "stl-mesh.json").read_bytes())
    if not isinstance(manifest, dict) or manifest.get("kind") != "stl_mesh" or manifest.get("schema_version") != 1:
        raise ValueError("invalid STL mesh manifest")
    solid = manifest.get("building_volume_m3")
    if type(solid) not in (int, float) or not isfinite(solid) or solid <= 0:
        raise ValueError("STL mesh manifest must record a positive geometry volume")

    check = (case / "log.checkMesh").read_text(encoding="utf-8")
    mesh = read_mesh_quality(check)
    regions = re.search(r"Number of regions:\s+(\d+)", check)
    if regions is None or int(regions[1]) != 1:
        raise ValueError("STL fluid mesh must contain exactly one connected region")
    lower, upper = domain_bounds(check)
    domain_volume = prod(end - start for start, end in zip(lower, upper, strict=True))
    removed = domain_volume - mesh.total_volume_m3
    if not 0 < removed < domain_volume:
        raise ValueError("fluid mesh does not exclude a measurable solid volume")
    boundary_path = case / "constant/polyMesh/boundary"
    copied_boundary = manifest.get("copied_boundary_sha256")
    if copied_boundary is not None and sha256(boundary_path.read_bytes()).hexdigest() != copied_boundary:
        raise ValueError("copied OpenFOAM boundary no longer matches the source checksum")
    patches = read_boundary_inventory(boundary_path)
    if patches.get("building", {}).get("type") != "wall" or not patches["building"]["faces"]:
        raise ValueError("mesh has no nonempty building wall patch")
    if not all(patches.get(name, {}).get("faces") for name in ("inlet", "outlet", "ground", "top")):
        raise ValueError("mesh is missing an inlet, outlet, ground or top patch")
    context = verified_context(case, manifest, patches)
    scene_volume = solid + (0.0 if context is None else context["volume_m3"])
    build, version = read_build(check)
    canonical = sha256((case / "constant/triSurface/building.stl").read_bytes()).hexdigest()
    if manifest.get("canonical_sha256", canonical) != canonical:
        raise ValueError("the mesh case surface no longer matches its preparation manifest")

    requested = manifest.get("wall_layers")
    layers = None if requested is None else retained_layer_report(
        (case / "log.snappyHexMesh").read_text(encoding="utf-8"),
        requested, mesh.cells, patches["building"]["faces"],
    )
    return {
        "schema_version": 1, "kind": "stl_fluid_mesh_report",
        "openfoam_build": build, "openfoam_version": version, "canonical_sha256": canonical,
        "mesh_quality": asdict(mesh), "fluid_regions": 1, "patches": patches,
        "wall_layer_coverage": layers,
        "mesh_check_fingerprints": checked_mesh,
        "manifest_surface_hash_checked": "canonical_sha256" in manifest,
        "domain_volume_m3": domain_volume, "geometry_volume_m3": solid,
        "context": context, "scene_volume_m3": scene_volume,
        "context_refinement_level": context_refinement_level(manifest),
        "removed_mesh_volume_m3": removed,
        "removed_volume_error_percent": 100 * (removed / scene_volume - 1),
    }
