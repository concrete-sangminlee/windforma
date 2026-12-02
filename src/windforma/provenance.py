"""Capture the observed solver build and the case files used for reporting."""

import hashlib
from pathlib import Path
import re


BUILD = re.compile(r"^Build[ \t]*:[ \t]*(\S+)[ \t]+OPENFOAM=(\S+)", re.MULTILINE)
RANKS = re.compile(r"^nProcs[ \t]*:[ \t]*(\d+)[ \t]*$", re.MULTILINE)
ARCH = re.compile(r'^Arch[ \t]*:[ \t]*"([^"]+)"', re.MULTILINE)
MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")
CASE_FILES = (
    "inputs.json", "system/blockMeshDict", "system/controlDict",
    "system/fvSchemes", "system/fvSolution", "system/decomposeParDict",
    "constant/transportProperties", "constant/turbulenceProperties",
    "0/U", "0/p", "0/k", "0/epsilon", "0/nut",
)


def read_build(log: str) -> tuple[str, str]:
    match = BUILD.search(log)
    if match is None:
        raise ValueError("OpenFOAM log is missing its build identity")
    return match[1], match[2]


def observe_run(solver_log: str, related_logs: tuple[str, ...], expected_ranks: int) -> dict:
    build, version = read_build(solver_log)
    if any(read_build(log) != (build, version) for log in related_logs):
        raise ValueError("the OpenFOAM solver, mesh check and export used different builds")
    ranks = RANKS.search(solver_log)
    if ranks is None or int(ranks[1]) != expected_ranks:
        raise ValueError(f"solver log ranks do not match the requested {expected_ranks} ranks")
    arch = ARCH.search(solver_log)
    return {
        "openfoam_version": version,
        "openfoam_build": build,
        "solver_architecture": arch[1] if arch else None,
        "observed_mpi_ranks": int(ranks[1]),
    }


def case_checksums(directory: Path, names: tuple[str, ...] = CASE_FILES) -> dict[str, str]:
    checksums = {}
    for name in names:
        with (directory / name).open("rb") as stream:
            checksums[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return checksums
