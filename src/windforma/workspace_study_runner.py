"""Verify application-prepared studies before dispatching the native runners."""

from importlib.resources import files
import json
from pathlib import Path

from .directional import STUDY_FILE, run_directions, study_cases
from .provenance import CASE_FILES, case_checksums
from .stl_context import SCENE_SURFACE, context_case_files
from .stl_directional import STL_STUDY_FILE, run_stl_directions, stl_study_cases
from .stl_native import surface_check_diagnostic


STUDY_SOURCE = "workspace-study-source.json"
STL_STUDY_INPUTS = (
    "inputs.json", "stl-mesh.json", "mesh-stl.sh", "constant/triSurface/building.stl",
    "system/blockMeshDict", "system/controlDict", "system/snappyHexMeshDict", "system/fvSchemes", "system/fvSolution",
)


def prepared_cases(directory: Path, imported: bool) -> list[Path]:
    records = stl_study_cases(directory) if imported else study_cases(directory)
    return [item[0] for item in records]


def prepared_files(case: Path, imported: bool) -> tuple[str, ...]:
    return STL_STUDY_INPUTS + context_case_files(case) if imported else (*CASE_FILES, "run-openfoam.sh")


def record_study_preparation(directory: Path, source: str, imported: bool) -> None:
    manifest = STL_STUDY_FILE if imported else STUDY_FILE
    record = {
        "schema_version": 1, "source_case": source, "manifest_sha256": case_checksums(directory, (manifest,))[manifest],
        "prepared_inputs": {case.name: case_checksums(case, prepared_files(case, imported))
                            for case in prepared_cases(directory, imported)},
    }
    with (directory / STUDY_SOURCE).open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def verify_study_preparation(directory: Path, imported: bool) -> None:
    source = directory / STUDY_SOURCE
    if source.is_symlink() or not source.is_file():
        raise ValueError("Choose a wind direction study created in the workspace.")
    record = json.loads(source.read_bytes())
    manifest = STL_STUDY_FILE if imported else STUDY_FILE
    if (not isinstance(record, dict) or record.get("schema_version") != 1
            or record.get("manifest_sha256") != case_checksums(directory, (manifest,))[manifest]
            or not isinstance(record.get("prepared_inputs"), dict)):
        raise ValueError("Unable to verify the study inputs. Create a new study from the source case.")
    cases = prepared_cases(directory, imported)
    if set(record["prepared_inputs"]) != {case.name for case in cases}:
        raise ValueError("The inputs differ across directions in the study.")
    script = "mesh-stl.sh" if imported else "run-openfoam.sh"
    template = files("windforma").joinpath("templates", script).read_bytes()
    summary = "stl-summary.json" if imported else "summary.json"
    for case in cases:
        result = case / summary
        if result.is_symlink():
            raise ValueError(f"Results for {case.name} point to a different path.")
        if result.is_file() and (not imported or (case / "log.foamToVTK.inlet").is_file()):
            continue
        required = prepared_files(case, imported)
        parents = ("system", "constant", "constant/triSurface") if imported else ("0", "system", "constant")
        if (any((case / parent).is_symlink() for parent in parents)
                or any(not (case / path).is_file() or (case / path).is_symlink() for path in required)
                or (case / script).read_bytes() != template
                or case_checksums(case, required) != record["prepared_inputs"][case.name]):
            raise ValueError(f"Prepared OpenFOAM files for {case.name} have changed.")
        for parent in parents:
            path = case / parent
            expected = {name.removeprefix(f"{parent}/").split("/", 1)[0]
                        for name in required if name.startswith(f"{parent}/")}
            meshed = imported and (case / "stl-checked-mesh.json").is_file()
            if meshed and parent == "constant":
                expected.add("polyMesh")
            actual = {item.name for item in path.iterdir()
                      if not (meshed and parent == "constant/triSurface"
                              and surface_check_diagnostic(item, scene=SCENE_SURFACE in required))}
            if actual != expected:
                raise ValueError(f"The OpenFOAM input folder for {case.name} contains unexpected files.")


def run_workspace_study(directory: Path, launcher: str | None, imported: bool) -> None:
    if imported:
        run_stl_directions(directory, launcher)
    else:
        run_directions(directory, launcher)
