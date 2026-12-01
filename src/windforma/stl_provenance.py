"""Record and verify the imported mesh and solver inputs used at execution."""

import json
from pathlib import Path

from .provenance import CASE_FILES, case_checksums


SNAPSHOT = "stl-solve-inputs.json"
MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")
SOLVE_FILES = (
    *CASE_FILES, "stl-mesh.json", "constant/triSurface/building.stl",
    "system/snappyHexMeshDict", "run-openfoam.sh",
    *(f"constant/polyMesh/{name}" for name in MESH_FILES),
)


def record_stl_inputs(case: Path) -> dict:
    record = {"schema_version": 1, "sha256": case_checksums(case, SOLVE_FILES)}
    with (case / SNAPSHOT).open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    return record


def verify_stl_inputs(case: Path) -> dict:
    snapshot = case / SNAPSHOT
    if not snapshot.exists():
        return {"status": "no_execution_snapshot"}
    record = json.loads(snapshot.read_bytes())
    if (not isinstance(record, dict) or record.get("schema_version") != 1
            or not isinstance(record.get("sha256"), dict)):
        raise ValueError("invalid imported solver input snapshot")
    expected = record["sha256"]
    if set(expected) != set(SOLVE_FILES):
        raise ValueError("incomplete imported solver input snapshot")
    current = case_checksums(case, SOLVE_FILES)
    changed = [name for name in SOLVE_FILES if current[name] != expected[name]]
    if changed:
        raise ValueError(f"imported solver inputs changed since execution: {', '.join(changed)}")
    return {"status": "verified", "sha256": expected}
