"""Read retained wall layer cell counts from snappyHexMesh diagnostics."""

import re


def layer_cell_counts(log: str) -> tuple[int, int]:
    before = re.findall(r"^Snapped mesh\s*:\s*cells:(\d+)\b", log, re.MULTILINE)
    after = re.findall(r"^Layer mesh\s*:\s*cells:(\d+)\b", log, re.MULTILINE)
    if len(before) != 1 or len(after) != 1 or not 0 < int(before[0]) <= int(after[0]):
        raise ValueError("snappyHexMesh did not report valid wall layer cell totals")
    return int(before[0]), int(after[0])


def retained_layer_report(log: str, requested: dict, mesh_cells: int, wall_faces: int) -> dict:
    if not isinstance(requested, dict) or type(requested.get("count")) is not int or requested["count"] <= 0:
        raise ValueError("invalid wall layer request in mesh manifest")
    before, after = layer_cell_counts(log)
    if after != mesh_cells:
        raise ValueError("wall layer diagnostics do not match the checked mesh cell count")
    extrusion = re.findall(
        r"^Extruding (\d+) out of (\d+) faces \([^)]*\)\. Removed extrusion at (\d+) faces\.",
        log, re.MULTILINE,
    )
    totals = re.findall(r"^Added (\d+) out of (\d+) cells", log, re.MULTILINE)
    if not extrusion or not totals:
        raise ValueError("snappyHexMesh did not report wall extrusion results")
    faces, attempted, removed = map(int, extrusion[-1])
    added, requested_cells = map(int, totals[-1])
    if (attempted != wall_faces or not 0 <= faces <= attempted
            or added != after - before or requested_cells != wall_faces * requested["count"]):
        raise ValueError("inconsistent snappyHexMesh wall extrusion totals")
    return {
        "requested": requested,
        "snapped_mesh_cells": before, "retained_layer_cells": added,
        "requested_layer_cells": requested_cells,
        "cell_coverage_percent": 100 * added / requested_cells,
        "wall_faces": wall_faces, "last_reported_extruding_faces": faces,
        "last_reported_face_coverage_percent": 100 * faces / wall_faces,
        "last_iteration_removed_faces": removed,
        "status": "layers_retained" if added else "no_layers_retained",
    }
