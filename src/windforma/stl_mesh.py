"""Build an external fluid mesh around a normalized building STL."""

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from importlib.resources import files
import json
from math import isclose, isfinite
from pathlib import Path
import subprocess

from .case import control_dict, write_foam, write_fv_solution
from .config import Building, Job
from .mesh import FACES, foam_vector, horizontal_axis, outer_patch
from .runner import foam_command
from .stl import decode_stl
from .stl_context import CONTEXT_SURFACE, SCENE_SURFACE, prepare_context
from .stl_layers import layer_cell_counts
from .stl_mesh_report import stl_mesh_report
from .stl_provenance import MESH_SNAPSHOT, record_checked_mesh
from .stl_topology import check_stl_data
from .stl_transform import ascii_surface


def background_mesh(job: Job) -> tuple[str, tuple, tuple]:
    b, s = job.building, job.solver
    dx, dy = job.wind.direction
    xs, nx, _ = horizontal_axis(b.width_m, b.height_m, dx, s.cells_per_height, domain=job.domain)
    ys, ny, _ = horizontal_axis(b.depth_m, b.height_m, dy, s.cells_per_height, domain=job.domain)
    zs = (0.0, b.height_m * (1 + job.domain.above_roof_h))
    lo, hi = (xs[0], ys[0], zs[0]), (xs[-1], ys[-1], zs[1])
    vertices = [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]),
                (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]),
                (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]),
                (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])]
    nz = max(6, round((1 + job.domain.above_roof_h) * s.cells_per_height / 3))
    patches = {}
    for offset, face, _ in FACES:
        patch = outer_patch(offset, (dx, dy))
        patches.setdefault(patch, []).append(foam_vector(face))
    types = {"inlet": "patch", "outlet": "patch", "sides": "symmetry",
             "ground": "wall", "top": "symmetry"}
    boundary = "\n".join(
        f"{name} {{ type {types[name]}; faces ({' '.join(faces)}); }}"
        for name, faces in patches.items()
    )
    coordinates = "\n".join(map(foam_vector, vertices))
    divisions = (sum(nx), sum(ny), nz)
    dimensions = foam_vector(divisions)
    return f"""scale 1;
vertices (
{coordinates}
);
blocks ( hex (0 1 2 3 4 5 6 7) {dimensions} simpleGrading (1 1 1) );
boundary (
{boundary}
);
""", (lo, hi), divisions


@dataclass(frozen=True)
class WakeRegion:
    minimum_xyz_m: tuple[float, float, float]
    maximum_xyz_m: tuple[float, float, float]
    refinement_level: int


def wake_region(job: Job, bounds: tuple, length_h: float, level: int) -> WakeRegion:
    if not isfinite(length_h) or length_h <= 0 or level < 0:
        raise ValueError("wake length must be positive and its refinement level nonnegative")
    width, depth, height = job.building.width_m, job.building.depth_m, job.building.height_m
    dx, dy = job.wind.direction
    delta_x, delta_y = dx * length_h * height, dy * length_h * height
    margin_x, margin_y = 0.5 * height * abs(dy), 0.5 * height * abs(dx)
    lower = (-width / 2 + min(0, delta_x) - margin_x, -depth / 2 + min(0, delta_y) - margin_y, 0.0)
    upper = (width / 2 + max(0, delta_x) + margin_x, depth / 2 + max(0, delta_y) + margin_y, 1.5 * height)
    if any(a < b or c > d for a, b, c, d in zip(lower, bounds[0], upper, bounds[1], strict=True)):
        raise ValueError("wake region exceeds domain bounds; enlarge the domain or shorten the wake")
    return WakeRegion(lower, upper, level)


@dataclass(frozen=True)
class WallLayers:
    count: int
    first_layer_m: float
    expansion_ratio: float = 1.25

    def __post_init__(self):
        if (type(self.count) is not int or self.count <= 0
                or not isfinite(self.first_layer_m) or self.first_layer_m <= 0
                or not isfinite(self.expansion_ratio) or self.expansion_ratio <= 0):
            raise ValueError("wall layer count, first thickness, and expansion must be positive")


def layer_settings(layers: WallLayers | None) -> str:
    if layers is None:
        return ""
    return f"""
    relativeSizes false;
    layers {{ building {{ nSurfaceLayers {layers.count}; }} }}
    expansionRatio {layers.expansion_ratio:.12g};
    firstLayerThickness {layers.first_layer_m:.12g};
    minThickness {0.3 * layers.first_layer_m:.12g};
    nGrow 0;
    featureAngle 60;
    nRelaxIter 5;
    nSmoothSurfaceNormals 1;
    nSmoothNormals 3;
    nSmoothThickness 10;
    maxFaceThicknessRatio 0.5;
    maxThicknessToMedialRatio 0.3;
    minMedialAxisAngle 90;
    nBufferCellsNoExtrude 0;
    nLayerIter 50;
"""


@dataclass(frozen=True)
class NearWallRefinement:
    distance_m: float
    level: int

    def __post_init__(self):
        if not isfinite(self.distance_m) or self.distance_m <= 0 or type(self.level) is not int or self.level < 0:
            raise ValueError("wall refinement needs a positive distance and a nonnegative level")


def snappy_settings(level: int, point: tuple, wake: WakeRegion | None = None,
                    layers: WallLayers | None = None,
                    near_wall: NearWallRefinement | None = None, *, context_level: int | None = None) -> str:
    geometry = refinement = ""
    if wake is not None:
        geometry = (f"wake {{ type searchableBox; min {foam_vector(wake.minimum_xyz_m)}; "
                    f"max {foam_vector(wake.maximum_xyz_m)}; }}")
        refinement = f"wake {{ mode inside; levels ((1e15 {wake.refinement_level})); }}"
    if near_wall is not None:
        refinement += (
            f" building {{ mode distance; levels (({near_wall.distance_m:.12g} {near_wall.level})); }}"
        )
    context_refinement = ""
    if context_level is not None:
        geometry += " context.stl { type triSurfaceMesh; name context; }"
        context_refinement = f"context {{ level ({context_level} {context_level}); patchInfo {{ type wall; }} }}"
    return f"""castellatedMesh true;
snap true;
addLayers {'true' if layers is not None else 'false'};

geometry {{ building.stl {{ type triSurfaceMesh; name building; }} {geometry} }}
castellatedMeshControls
{{
    maxLocalCells 2000000;
    maxGlobalCells 2000000;
    minRefinementCells 0;
    nCellsBetweenLevels 2;
    features ();
    refinementSurfaces
    {{
        building {{ level ({level} {level}); patchInfo {{ type wall; }} }}
        {context_refinement}
    }}
    resolveFeatureAngle 30;
    refinementRegions {{ {refinement} }}
    locationInMesh {foam_vector(point)};
    allowFreeStandingZoneFaces true;
}}
snapControls
{{
    nSmoothPatch 3;
    tolerance 2;
    nSolveIter 30;
    nRelaxIter 5;
    nFeatureSnapIter 10;
    implicitFeatureSnap true;
    explicitFeatureSnap false;
    multiRegionFeatureSnap false;
}}
addLayersControls {{{layer_settings(layers)}}}
meshQualityControls
{{
    #includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg"
}}
mergeTolerance 1e-6;
"""


def prepare_stl_mesh(job: Job, geometry: Path, directory: Path, level: int,
                     wake_length_h: float | None = None, wake_level: int | None = None,
                     layers: WallLayers | None = None,
                     near_wall: NearWallRefinement | None = None, *, context: Path | None = None,
                     context_level: int | None = None) -> dict:
    if context_level is not None and (context is None or type(context_level) is not int or context_level < 0):
        raise ValueError("context refinement requires a context STL and a nonnegative integer level")
    if context is not None and context_level is None:
        context_level = level
    if wake_length_h is None and wake_level is not None:
        raise ValueError("wake refinement needs an explicit wake length")
    if level < 0:
        raise ValueError("STL surface refinement level must be nonnegative")
    if any(value is not None for value in (
        job.solver.ground_first_cell_m, job.solver.roof_first_cell_m, job.solver.facade_first_cell_m,
    )):
        raise ValueError("first-cell grading settings apply to box meshes only")
    data = geometry.read_bytes()
    topology = check_stl_data(data, 1.0)
    if not topology["outward_nonzero_shells"]:
        raise ValueError("STL meshing requires closed outward geometry")
    _, triangles = decode_stl(data)
    bounds = tuple(zip(*(point for triangle in triangles for point in triangle), strict=True))
    low, high = tuple(map(min, bounds)), tuple(map(max, bounds))
    width, depth, height = (b - a for a, b in zip(low, high, strict=True))
    if (min(width, depth, height) <= 0 or low[2] != 0
            or not all(isclose(low[axis], -high[axis], rel_tol=1e-9) for axis in (0, 1))):
        raise ValueError("STL needs metre-scale centered and grounded geometry; use normalize-stl")
    job = replace(job, building=Building(width, depth, height))
    block, bounds, divisions = background_mesh(job)
    wake = None if wake_length_h is None else wake_region(
        job, bounds, wake_length_h, 1 if wake_level is None else wake_level,
    )
    upper = bounds[1]
    surroundings = None if context is None else prepare_context(context, triangles, bounds)
    scene_height = height if surroundings is None else max(height, surroundings[0]["bounds_max_xyz_m"][2])
    # Seed the exterior above all geometry, inside a background cell and away
    # from the dyadic splits created by surface and wake refinement.
    lower = bounds[0]
    cell = tuple((end - start) / count for start, end, count in zip(lower, upper, divisions, strict=True))
    fraction = 0.38196601125
    point = (lower[0] + fraction * cell[0], lower[1] + fraction * cell[1],
             upper[2] - fraction * min(cell[2], upper[2] - scene_height))
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "system").mkdir()
    surfaces = directory / "constant/triSurface"
    surfaces.mkdir(parents=True)
    canonical = ascii_surface(triangles)
    (surfaces / "building.stl").write_bytes(canonical)
    if surroundings is not None:
        (directory / CONTEXT_SURFACE).write_bytes(surroundings[1])
        (directory / SCENE_SURFACE).write_bytes(surroundings[2])
    write_foam(directory / "system/blockMeshDict", block)
    write_foam(directory / "system/controlDict", control_dict(job, obstacle=False))
    write_foam(directory / "system/snappyHexMeshDict",
               snappy_settings(level, point, wake, layers, near_wall, context_level=context_level))
    templates = files("windforma").joinpath("templates")
    write_foam(directory / "system" / "fvSchemes", templates.joinpath("fvSchemes").read_text(encoding="ascii"))
    write_fv_solution(job, directory, imported=True)
    script = templates.joinpath("mesh-stl.sh")
    (directory / "mesh-stl.sh").write_text(script.read_text(encoding="ascii"), encoding="ascii")
    (directory / "inputs.json").write_text(json.dumps(asdict(job), indent=2) + "\n", encoding="utf-8")
    manifest = {
        "schema_version": 1, "kind": "stl_mesh",
        "source_sha256": topology["source_sha256"], "refinement_level": level,
        "canonical_sha256": sha256(canonical).hexdigest(),
        "wake_refinement": None if wake is None else asdict(wake),
        "wall_layers": None if layers is None else asdict(layers),
        "near_wall_refinement": None if near_wall is None else asdict(near_wall),
        "building_volume_m3": sum(part["signed_volume_m3"] for part in topology["components"]),
    }
    if surroundings is not None:
        manifest["context"] = surroundings[0]
        manifest["context_refinement_level"] = context_level
    (directory / "stl-mesh.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def run_stl_mesh(directory: Path, launcher: str | None) -> None:
    if (directory / MESH_SNAPSHOT).exists():
        raise ValueError("the existing STL mesh already has a completed mesh check")
    command = foam_command(directory, ["bash", "mesh-stl.sh"], launcher)
    subprocess.run(command, cwd=directory, check=True)
    manifest = json.loads((directory / "stl-mesh.json").read_bytes())
    if manifest.get("wall_layers") is not None:
        before, after = layer_cell_counts((directory / "log.snappyHexMesh").read_text(encoding="utf-8"))
        if before == after:
            raise ValueError("OpenFOAM retained no wall-layer cells; inspect log.snappyHexMesh")
    record_checked_mesh(directory)
    if "context" in manifest:
        stl_mesh_report(directory)
