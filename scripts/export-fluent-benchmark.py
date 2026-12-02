"""Export and round-trip-check the geometry of an executed transient box case."""

import argparse
from dataclasses import asdict
from hashlib import file_digest, sha256
from importlib.resources import files
import json
from math import isclose
import os
from pathlib import Path
import re
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory

from windforma.case import write_foam
from windforma.config import Job
from windforma.domain_diagnostics import domain_bounds
from windforma.mesh_quality import read_mesh_quality
from windforma.provenance import case_checksums, read_build
from windforma.runner import foam_command
from windforma.stl_mesh_report import read_boundary_inventory
from windforma.transient import EXECUTION_MESH, read_transient_execution, transient_input_files, write_json


CONTROL = """
application foamMeshToFluent;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 1;
deltaT 1;
writeControl timeStep;
writeInterval 1;
"""
TRANSFER = r"""
trap 'for log in export.log import.log checkMesh.log; do if [[ -f "$log" ]]; then tail -12 "$log" >&2; fi; done' ERR
foamMeshToFluent -case foam > export.log 2>&1
mesh=(foam/fluentInterface/*.msh)
[[ ${#mesh[@]} -eq 1 && -s ${mesh[0]} ]]
cp "${mesh[0]}" roundtrip/building.msh
fluentMeshToFoam -case roundtrip "$PWD/roundtrip/building.msh" > import.log 2>&1
checkMesh -case roundtrip > checkMesh.log 2>&1
"""
ZONE = re.compile(r"^\(39 \(\d+ ([^\s()]+) ([^\s()]+)\)\(\)\)$")


def export_fluent(case: Path, destination: Path, launcher: str | None) -> dict:
    if destination.exists():
        raise FileExistsError(f"output already exists: {destination}")
    raw, summary, plan = read_transient_execution(case)
    if summary.get("geometry") != "box":
        raise ValueError("Fluent benchmark export supports completed rectangular transient cases")
    mesh = case_checksums(case, EXECUTION_MESH)
    inputs = case_checksums(case, transient_input_files(summary["kind"]))
    if mesh != summary.get("mesh_sha256") or inputs != summary.get("input_sha256"):
        raise ValueError("case inputs or mesh differ from the completed execution")
    source_log = (case / "log.checkMesh").read_text(encoding="utf-8")
    original = read_mesh_quality(source_log, summary["mesh_quality"]["cells"])
    boundaries = read_boundary_inventory(case / "constant/polyMesh/boundary")
    job_bytes = (case / "inputs.json").read_bytes()
    if sha256(job_bytes).hexdigest() != inputs["inputs.json"]:
        raise ValueError("case inputs changed during the copy")
    job = Job.from_mapping(json.loads(job_bytes))
    schemes = files("windforma").joinpath("templates", "fvSchemes").read_text(encoding="ascii")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".fluent-export-", dir=destination.parent) as temporary:
        stage = Path(temporary)
        for subdir in ("foam", "roundtrip"):
            system = stage / subdir / "system"
            system.mkdir(parents=True)
            write_foam(system / "controlDict", CONTROL)
            write_foam(system / "fvSchemes", schemes)
            write_foam(system / "fvSolution", "solvers {}")
        (stage / "foam/constant/polyMesh").mkdir(parents=True)
        for name in EXECUTION_MESH:
            copyfile(case / name, stage / "foam" / name)
        if case_checksums(stage / "foam", EXECUTION_MESH) != mesh:
            raise ValueError("case mesh changed during the copy")
        subprocess.run(foam_command(stage, ["bash", "-ec", TRANSFER], launcher), cwd=stage, check=True)

        log = (stage / "checkMesh.log").read_text(encoding="utf-8")
        converted = read_mesh_quality(log, original.cells)
        zones = read_boundary_inventory(stage / "roundtrip/constant/polyMesh/boundary")
        if {name: patch["faces"] for name, patch in zones.items()} != {name: patch["faces"] for name, patch in boundaries.items()}:
            raise ValueError("the Fluent round trip changed boundary zone names or face counts")
        lower, upper = domain_bounds(source_log)
        if (domain_bounds(log) != (lower, upper)
                or not isclose(converted.total_volume_m3, original.total_volume_m3, rel_tol=1e-6)):
            raise ValueError("the Fluent round trip changed the bounding box or fluid volume")

        msh = stage / "roundtrip/building.msh"
        with msh.open(encoding="ascii") as stream:
            raw_zones = {match[2]: match[1] for line in stream if (match := ZONE.match(line))}
        if not boundaries.keys() <= raw_zones.keys():
            raise ValueError("could not verify all exported Fluent boundary zone names")
        with msh.open("rb") as stream:
            mesh_sha256 = file_digest(stream, "sha256").hexdigest()
        wind = job.wind
        build, version = read_build(log)
        report = {"schema_version": 1, "kind": "fluent_mesh_benchmark_handoff", "units": "m",
                  "transient_summary_sha256": sha256(raw).hexdigest(), "fluent_mesh_sha256": mesh_sha256,
                  "openfoam_build": build, "openfoam_version": version, "source_mesh_sha256": mesh,
                  "bounding_box_m": (lower, upper), "original_mesh": asdict(original), "roundtrip_mesh": asdict(converted),
                  "boundary_zones": {name: {**patch, "fluent_export_type": raw_zones[name]}
                                     for name, patch in boundaries.items()},
                  "conditions": {**asdict(job.building), "wind_from_deg": wind.from_deg,
                                 "reference_speed_m_s": wind.reference_speed_m_s, "reference_height_m": wind.reference_height_m},
                  "native_run": {"kind": summary["kind"], **asdict(plan)}}
        bundle = stage / "bundle"
        bundle.mkdir()
        copyfile(msh, bundle / "building.msh")
        (bundle / "windforma-inputs.json").write_bytes(job_bytes)
        write_json(bundle / "mesh-transfer.json", report)
        for name in ("export.log", "import.log", "checkMesh.log"):
            copyfile(stage / name, bundle / name)
        destination.mkdir()
        bundle.replace(destination)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="completed Windforma transient rectangular case")
    parser.add_argument("output", type=Path, help="new directory for the Fluent mesh and verification record")
    parser.add_argument("--foam-launcher", default=os.environ.get("WINDFORMA_FOAM_LAUNCHER"))
    args = parser.parse_args()
    try:
        report = export_fluent(args.case.resolve(), args.output.resolve(), args.foam_launcher)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Unable to export Fluent mesh. {error}\n")
    print(f"Fluent mesh transfer verified for {report['roundtrip_mesh']['cells']:,} cells")


if __name__ == "__main__":
    main()
