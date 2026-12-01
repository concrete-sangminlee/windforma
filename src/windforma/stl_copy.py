"""Copy a validated imported mesh for a separate solver experiment."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import shutil

from .config import Job
from .stl_context import context_case_files
from .stl_mesh_report import stl_mesh_report
from .stl_provenance import MESH_SNAPSHOT


FILES = (
    "system/blockMeshDict", "system/snappyHexMeshDict", "system/controlDict", "system/fvSchemes",
    "system/fvSolution", "log.surfaceCheck", "log.blockMesh", "log.snappyHexMesh", "log.checkMesh",
    "constant/triSurface/building.stl",
)


def copy_stl_mesh(source: Path, destination: Path, *, iterations: int | None = None,
                  ranks: int | None = None) -> dict:
    report = stl_mesh_report(source)
    job = Job.read_case(source)
    requested = {name: value for name, value in (("iterations", iterations), ("ranks", ranks))
                 if value is not None}
    if any(type(value) is not int or value <= 0 for value in requested.values()):
        raise ValueError("solver iterations and ranks must be positive integers")
    job = replace(job, solver=replace(job.solver, **requested))
    if job.solver.ranks > report["mesh_quality"]["cells"]:
        raise ValueError("solver ranks exceed the STL mesh cell count")
    poly_mesh = source / "constant/polyMesh"
    sources = [source / name for name in FILES + context_case_files(source)]
    if (source / MESH_SNAPSHOT).is_file():
        sources.extend(source / name for name in (MESH_SNAPSHOT, "mesh-stl.sh"))
    parents = ("system", "constant", "constant/triSurface")
    if (any((source / name).is_symlink() for name in parents)
            or not all(path.is_file() and not path.is_symlink() for path in sources)
            or poly_mesh.is_symlink()
            or any(path.is_symlink() for path in poly_mesh.rglob("*"))):
        raise ValueError("source mesh is missing preparation files or contains symlinks")
    manifest = json.loads((source / "stl-mesh.json").read_bytes())
    boundary_hash = sha256((poly_mesh / "boundary").read_bytes()).hexdigest()
    manifest["copied_boundary_sha256"] = boundary_hash

    destination.mkdir(parents=True, exist_ok=False)
    for path in sources:
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    shutil.copytree(poly_mesh, destination / "constant/polyMesh")
    (destination / "inputs.json").write_text(json.dumps(asdict(job), indent=2) + "\n", encoding="utf-8")
    (destination / "stl-mesh.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    result = stl_mesh_report(destination)
    if result != report:
        raise ValueError("copied mesh report differs from the verified source")
    return {"mesh_cells": result["mesh_quality"]["cells"], "iterations": job.solver.iterations,
            "ranks": job.solver.ranks, "boundary_sha256": boundary_hash}
