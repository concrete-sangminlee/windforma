"""Record and verify imported case fingerprints at meshing and solving."""

import json
from pathlib import Path

from .provenance import CASE_FILES, MESH_FILES, case_checksums
from .stl_context import context_case_files


SNAPSHOT = "stl-solve-inputs.json"
MESH_SNAPSHOT = "stl-checked-mesh.json"
CHECKED_MESH_FILES = (
    "system/blockMeshDict", "system/snappyHexMeshDict", "constant/triSurface/building.stl",
    "log.surfaceCheck", "log.blockMesh", "log.snappyHexMesh", "log.checkMesh", "mesh-stl.sh",
    *(f"constant/polyMesh/{name}" for name in MESH_FILES),
)
SOLVE_FILES = (
    *CASE_FILES, "stl-mesh.json", "constant/triSurface/building.stl",
    "system/snappyHexMeshDict", "run-openfoam.sh",
    *(f"constant/polyMesh/{name}" for name in MESH_FILES),
)


def solve_files(dissipation_field: str) -> tuple[str, ...]:
    return tuple(f"0/{dissipation_field}" if name == "0/epsilon" else name for name in SOLVE_FILES)


def record_stl_inputs(case: Path, dissipation_field: str = "epsilon") -> dict:
    return record_snapshot(case, SNAPSHOT, solve_files(dissipation_field) + context_case_files(case))


def record_checked_mesh(case: Path) -> dict:
    return record_snapshot(case, MESH_SNAPSHOT, CHECKED_MESH_FILES + context_case_files(case))


def record_snapshot(case: Path, filename: str, files: tuple[str, ...]) -> dict:
    record = {"schema_version": 1, "sha256": case_checksums(case, files)}
    with (case / filename).open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    return record


def verify_stl_inputs(case: Path) -> dict:
    dissipation = "omega" if (case / "0/omega").is_file() else "epsilon"
    files = solve_files(dissipation) + context_case_files(case)
    return verify_snapshot(case, SNAPSHOT, files, "execution", "imported solver inputs")


def verify_checked_mesh(case: Path) -> dict:
    return verify_snapshot(case, MESH_SNAPSHOT, CHECKED_MESH_FILES + context_case_files(case), "mesh_check", "imported mesh files")


def verify_snapshot(case: Path, filename: str, files: tuple[str, ...], stage: str, subject: str) -> dict:
    snapshot = case / filename
    if not snapshot.exists():
        return {"status": f"no_{stage}_snapshot"}
    record = json.loads(snapshot.read_bytes())
    if (not isinstance(record, dict) or record.get("schema_version") != 1
            or not isinstance(record.get("sha256"), dict)):
        raise ValueError(f"invalid {subject} snapshot")
    expected = record["sha256"]
    if set(expected) != set(files):
        raise ValueError(f"incomplete {subject} snapshot")
    current = case_checksums(case, files)
    changed = [name for name in files if current[name] != expected[name]]
    if changed:
        when = stage.replace("_", " ")
        raise ValueError(f"{subject} changed since {when}: {', '.join(changed)}")
    return {"status": "verified", "sha256": expected}
