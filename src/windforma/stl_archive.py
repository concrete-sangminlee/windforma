"""Make and check a portable imported OpenFOAM case archive."""

from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
from stat import S_IFMT, S_IFREG
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from .config import Job
from .stl_context import context_case_files
from .stl_provenance import SNAPSHOT, MESH_SNAPSHOT, solve_files, verify_checked_mesh
from .stl_summary import read_stl_summary


ARCHIVE_MANIFEST = "windforma-archive.json"
ARCHIVE_REPORTS = (
    "stl-summary.json", "log.simpleFoam", "log.checkMesh", "log.snappyHexMesh", "log.foamToVTK",
    "postProcessing/buildingLoads/0/force.dat", "postProcessing/buildingLoads/0/moment.dat",
)


def final_fields(job: Job) -> tuple[str, ...]:
    return ("U", "p", "k", job.solver.dissipation_field, "nut", "phi")


def archive_files(case: Path, job: Job) -> list[Path]:
    iteration = job.solver.iterations
    required = {case / name for name in (*solve_files(job.solver.dissipation_field), *ARCHIVE_REPORTS, *context_case_files(case))}
    fields = {case / str(iteration) / name for name in final_fields(job)}
    surface = list((case / "VTK").rglob("building.vtp"))
    if len(surface) != 1 or not all(path.is_file() for path in required | fields):
        raise ValueError("imported archive needs a complete solved case and its input files")
    optional = {case / name for name in (SNAPSHOT, MESH_SNAPSHOT, "mesh-stl.sh", "convergence.csv",
                                        "building_pressure.csv", "context_pressure.csv")}
    optional.update(case.glob("log.*"))
    for name in (str(iteration), "VTK", "ABL-VTK", "postProcessing"):
        optional.update((case / name).rglob("*"))
    items = required | fields | {path for path in optional if path.is_file()}
    if any(path.is_symlink() or not path.resolve().is_relative_to(case) for path in items):
        raise ValueError("imported archives require regular files within the case directory")
    return sorted(items)


def archive_stl_case(case: Path, output: Path) -> dict:
    case = case.resolve()
    job = Job.read_case(case)
    report, digest = read_stl_summary(case, job)
    verify_checked_mesh(case)
    paths = archive_files(case, job)
    manifest = {
        "schema_version": 1, "kind": "stl_case_archive", "solver_iteration": job.solver.iterations,
        "wind_from_deg": job.wind.from_deg, "source_summary_sha256": digest, "files": {},
        "screening_status": report["quality"]["status"], "openfoam_build": report["run"]["openfoam_build"],
    }
    with NamedTemporaryFile(dir=output.parent, prefix=".windforma-archive-") as temporary:
        with ZipFile(temporary.name, "w") as archive:
            for path in paths:
                name = path.relative_to(case).as_posix()
                hasher = sha256()
                member = ZipInfo(name)
                member.compress_type = ZIP_DEFLATED
                with path.open("rb") as source, archive.open(member, "w", force_zip64=True) as destination:
                    for chunk in iter(lambda: source.read(1 << 20), b""):
                        hasher.update(chunk)
                        destination.write(chunk)
                manifest["files"][name] = hasher.hexdigest()
            archive.writestr(ZipInfo(ARCHIVE_MANIFEST), json.dumps(manifest, indent=2, allow_nan=False) + "\n")
        result = verify_stl_archive(Path(temporary.name))
        os.link(temporary.name, output)
    return {**result, "output": str(output)}


def verify_stl_archive(path: Path) -> dict:
    try:
        with ZipFile(path) as archive:
            members = archive.namelist()
            if (len(set(members)) != len(members) or ARCHIVE_MANIFEST not in members
                    or any(PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts
                           or "\\" in name or PurePosixPath(name).as_posix() != name
                           or name.endswith("/") for name in members)
                    or any(S_IFMT(item.external_attr >> 16) not in (0, S_IFREG) for item in archive.infolist())):
                raise ValueError("invalid or duplicate case archive member names")
            manifest = json.loads(archive.read(ARCHIVE_MANIFEST))
            if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
                    or manifest.get("kind") != "stl_case_archive" or not isinstance(manifest.get("files"), dict)):
                raise ValueError("invalid imported case archive manifest")
            inventory = manifest["files"]
            if inventory.keys() != set(members) - {ARCHIVE_MANIFEST} or "inputs.json" not in inventory:
                raise ValueError("archive inventory differs from its manifest or is missing case inputs")
            job = Job.from_mapping(json.loads(archive.read("inputs.json")))
            if not set((*solve_files(job.solver.dissipation_field), *ARCHIVE_REPORTS)).issubset(inventory):
                raise ValueError("archive is missing required case files")
            iteration = manifest.get("solver_iteration")
            if (type(iteration) is not int or iteration != job.solver.iterations
                    or any(f"{iteration}/{name}" not in inventory for name in final_fields(job))):
                raise ValueError("archive is missing required final solver fields")
            walls = [name for name in inventory if name.startswith("VTK/") and name.endswith("/building.vtp")]
            if len(walls) != 1:
                raise ValueError("archive requires exactly one final target wall export")
            for name, digest in inventory.items():
                with archive.open(name) as stream:
                    if file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError(f"archive file checksum differs from its manifest: {name}")
            if manifest.get("source_summary_sha256") != inventory["stl-summary.json"]:
                raise ValueError("archive source summary checksum differs from the manifest")
            for snapshot_name in (SNAPSHOT, MESH_SNAPSHOT):
                if snapshot_name in inventory:
                    snapshot = json.loads(archive.read(snapshot_name))
                    hashes = snapshot.get("sha256") if isinstance(snapshot, dict) else None
                    if not isinstance(hashes, dict) or not hashes or any(inventory.get(k) != v for k, v in hashes.items()):
                        raise ValueError(f"archive contents do not match {snapshot_name}")
    except BadZipFile as error:
        raise ValueError(f"invalid or damaged imported case archive: {path}") from error
    with path.open("rb") as stream:
        archive_hash = file_digest(stream, "sha256").hexdigest()
    return {
        "schema_version": 1, "kind": "stl_case_archive_verification", "archive_sha256": archive_hash,
        "source_summary_sha256": manifest["source_summary_sha256"], "file_count": len(inventory),
        "solver_iteration": manifest.get("solver_iteration"), "screening_status": manifest.get("screening_status"),
        "checksums_verified": True,
    }
