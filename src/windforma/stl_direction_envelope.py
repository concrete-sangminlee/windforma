"""Calculate signed load ranges for an imported-building wind study."""

from pathlib import Path

from .directional_envelope import load_envelope, load_sample
from .stl_directional import stl_study_cases
from .stl_solver import summarize_stl


def stl_direction_envelope(directory: Path) -> dict:
    builds, surfaces = set(), set()
    samples = []
    for case, job in stl_study_cases(directory):
        report = summarize_stl(case)
        mesh = report["mesh"]
        builds.add(report["run"]["openfoam_build"])
        surfaces.add(mesh["canonical_sha256"])
        sample = load_sample(case, job, report)
        sample["mesh_cells"] = mesh["mesh_quality"]["cells"]
        sample["execution_input_status"] = report["execution_inputs"]["status"]
        samples.append(sample)
    if len(builds) != 1:
        raise ValueError("the imported directional results have different OpenFOAM builds")
    if len(surfaces) != 1:
        raise ValueError("the imported directional results have different STL fingerprints")
    return {
        "schema_version": 1, "kind": "stl_direction_envelope",
        "canonical_sha256": surfaces.pop(), "openfoam_build": builds.pop(),
        **load_envelope(samples),
    }
