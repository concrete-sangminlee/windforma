"""Cross-check an STL with the OpenFOAM surfaceCheck utility."""

from pathlib import Path
import re
import subprocess
import tempfile

from .provenance import read_build
from .runner import foam_command
from .stl_topology import check_stl_data


def surface_check_diagnostic(path: Path, *, scene: bool) -> bool:
    stem = "scene" if scene else "building"
    name = path.name
    generated = name == f"{stem}.vtp" or re.fullmatch(rf"{stem}_(?:normal_)?[0-9]+\.obj", name) is not None
    return generated and not path.is_symlink() and path.is_file()


def read_surface_check(log: str) -> dict:
    triangles = re.search(r"^Triangles\s+:\s+(\d+) in (\d+) region", log, re.MULTILINE)
    if triangles is None:
        raise ValueError("surfaceCheck output did not report triangle and region counts")
    build, version = read_build(log)
    closed = "Surface is closed. All edges connected to two faces." in log
    legal = "Surface has no illegal triangles." in log
    no_intersections = "Surface is not self-intersecting" in log
    return {
        "openfoam_version": version, "openfoam_build": build,
        "triangles": int(triangles[1]), "regions": int(triangles[2]),
        "closed_edges": closed, "no_illegal_triangles": legal,
        "no_self_intersections_reported": no_intersections,
        "native_checks_passed": closed and legal and no_intersections,
    }


def check_stl_native(source: Path, launcher: str | None, log_path: Path | None) -> dict:
    data = source.read_bytes()
    topology = check_stl_data(data, 1.0)
    with tempfile.TemporaryDirectory(prefix="windforma-surface-") as temporary:
        work = Path(temporary)
        (work / "geometry.stl").write_bytes(data)
        command = foam_command(work, ["surfaceCheck", "-checkSelfIntersection", "geometry.stl"], launcher)
        response = subprocess.run(command, cwd=work, capture_output=True, text=True)

    log = response.stdout + response.stderr
    if log_path is not None:
        try:
            with log_path.open("x", encoding="utf-8") as stream:
                stream.write(log)
        except FileExistsError as error:
            raise ValueError(f"surface check log already exists: {log_path}") from error
    if response.returncode:
        raise ValueError(f"surfaceCheck failed with status {response.returncode}: {log[-3000:].strip()}")
    native = read_surface_check(log)
    expected = sum(part["triangles"] for part in topology["components"]) + topology["degenerate_faces"]
    return {
        "schema_version": 1, "python_topology": topology, "openfoam_surface_check": native,
        "passed": topology["outward_nonzero_shells"] and native["native_checks_passed"]
                  and native["triangles"] == expected,
    }
