"""Report which solvers this computer can run and choose an OpenFOAM launcher."""

from importlib import metadata, util
import os
import platform
import shutil
import subprocess
import sys
from threading import Lock
from time import monotonic

from .foam_docker import IMAGE, RELEASE, docker_program, image_present


DOCKER = "docker"
NATIVE_PROGRAMS = ("simpleFoam", "blockMesh", "bash")
CACHE_SECONDS = 20.
_lock = Lock()
_cache: dict[str, tuple[float, dict]] = {}


def native_openfoam() -> dict:
    missing = [name for name in NATIVE_PROGRAMS if shutil.which(name) is None]
    return {"available": not missing, "version": os.environ.get("WM_PROJECT_VERSION", ""), "missing_programs": missing}


def docker_state(*, timeout: float = 4.) -> dict:
    program = docker_program()
    state = {"installed": program is not None, "running": False, "server_version": "", "image_present": False,
             "image": IMAGE, "release": RELEASE}
    if program is None:
        return state
    try:
        result = subprocess.run([program, "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return state
    if result.returncode == 0 and result.stdout.strip():
        state["running"] = True
        state["server_version"] = result.stdout.strip()[:40]
        state["image_present"] = image_present(program, timeout=timeout)
    return state


def package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return ""


def opensees_state() -> dict:
    installed = util.find_spec("openseespy") is not None and util.find_spec("numpy") is not None
    return {"available": installed, "version": package_version("openseespy"), "numpy": package_version("numpy")}


def resolve_launcher(requested: str | None) -> str | None:
    if requested in (None, "", "auto"):
        if native_openfoam()["available"]:
            return None
        return DOCKER if docker_program() is not None else None
    if requested == "native":
        return None
    return requested


def describe(launcher: str | None) -> dict:
    key = launcher or ""
    now = monotonic()
    with _lock:
        cached = _cache.get(key)
        if cached is not None and now - cached[0] < CACHE_SECONDS:
            return cached[1]
    native = native_openfoam()
    docker = docker_state()
    if launcher == DOCKER:
        mode = "docker"
        available = docker["running"]
        if available and docker["image_present"]:
            summary = f"{RELEASE} in Docker"
        elif available:
            summary = f"{RELEASE} image downloads on the first run"
        elif docker["installed"]:
            summary = "Docker is installed but not running"
        else:
            summary = "Docker was not found"
    elif launcher:
        mode = "custom"
        program = launcher if os.sep in launcher or "/" in launcher else shutil.which(launcher)
        available = bool(program) and os.path.isfile(program)
        summary = f"Custom launcher {launcher}" if available else f"Launcher not found: {launcher}"
    else:
        mode = "native"
        available = native["available"]
        version = f" {native['version']}" if native["version"] else ""
        summary = f"Native OpenFOAM{version}" if available else "OpenFOAM was not found on this computer"
    structural = opensees_state()
    report = {
        "openfoam": {"available": available, "mode": mode, "summary": summary, "launcher": launcher or "", "native": native,
                     "docker": docker},
        "opensees": {**structural,
                     "summary": (f"OpenSeesPy {structural['version']}" if structural["available"]
                                 else "Install the structural extra to run OpenSees")},
        "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(),
                     "python": platform.python_version(), "executable": sys.executable, "processors": os.cpu_count() or 1},
        "packages": {name: package_version(name) for name in ("windforma", "numpy", "openseespy", "shapely", "scipy", "pywebview")},
    }
    with _lock:
        _cache[key] = (now, report)
    return report
