"""Prepare and verify surrounding geometry in the target building frame."""

from hashlib import sha256
from math import fsum, isfinite
from pathlib import Path

from .stl import decode_stl
from .stl_topology import check_stl_data
from .stl_transform import ascii_surface


CONTEXT_SURFACE = "constant/triSurface/context.stl"
SCENE_SURFACE = "constant/triSurface/scene.stl"
CONTEXT_FILES = (CONTEXT_SURFACE, SCENE_SURFACE)


def context_case_files(case: Path) -> tuple[str, ...]:
    return CONTEXT_FILES if any((case / name).exists() for name in CONTEXT_FILES) else ()


def context_refinement_level(manifest: dict) -> int | None:
    if not manifest.get("context"):
        return None
    level = manifest.get("context_refinement_level", manifest.get("refinement_level"))
    if type(level) is not int or level < 0:
        raise ValueError("context refinement level must be a nonnegative integer")
    return level


def prepare_context(path: Path, building: list, bounds: tuple) -> tuple[dict, bytes, bytes]:
    raw = path.read_bytes()
    topology = check_stl_data(raw, 1.0)
    if not topology["outward_nonzero_shells"]:
        raise ValueError("context STL requires closed, outward surfaces in the target coordinate frame")
    _, triangles = decode_stl(raw)
    axes = tuple(zip(*(point for face in triangles for point in face), strict=True))
    lower, upper = tuple(map(min, axes)), tuple(map(max, axes))
    if (lower[2] < 0 or upper[2] >= bounds[1][2]
            or any(lower[axis] <= bounds[0][axis] or upper[axis] >= bounds[1][axis] for axis in (0, 1))):
        raise ValueError("context STL must lie inside the external domain and above or on the ground")
    canonical = ascii_surface(triangles)
    scene = ascii_surface([*building, *triangles])
    return ({"sha256": sha256(canonical).hexdigest(), "scene_sha256": sha256(scene).hexdigest(),
             "volume_m3": fsum(part["signed_volume_m3"] for part in topology["components"]),
             "bounds_min_xyz_m": lower, "bounds_max_xyz_m": upper}, canonical, scene)


def verified_context(case: Path, manifest: dict, patches: dict) -> dict | None:
    context = manifest.get("context")
    if context is None:
        if "context" in patches or context_case_files(case):
            raise ValueError("imported case contains an undeclared context surface or patch")
        return None
    if not isinstance(context, dict):
        raise ValueError("invalid context geometry manifest")
    volume = context.get("volume_m3")
    if type(volume) not in (float, int) or not isfinite(volume) or volume <= 0:
        raise ValueError("context geometry must have a positive finite volume")
    patch = patches.get("context", {})
    if patch.get("type") != "wall" or not patch.get("faces"):
        raise ValueError("mesh has no nonempty context wall patch")
    for name, key in zip(CONTEXT_FILES, ("sha256", "scene_sha256"), strict=True):
        if sha256((case / name).read_bytes()).hexdigest() != context.get(key):
            raise ValueError(f"context geometry checksum changed for {name}")
    return context
