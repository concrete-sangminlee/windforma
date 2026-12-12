"""Run one OpenFOAM command inside the pinned container image on any desktop platform."""

import os
from pathlib import Path
import shutil
import subprocess
import sys


IMAGE = "opencfd/openfoam-default@sha256:1cf4efd92bfc8d5429bb924e7992e6fe481cdd7ee5974dd49ec36313cdb6cfc1"
RELEASE = "OpenFOAM v2512"
PLATFORM = "linux/amd64"


def docker_program() -> str | None:
    return shutil.which("docker")


def image_present(program: str, *, timeout: float = 8.) -> bool:
    try:
        result = subprocess.run([program, "image", "inspect", IMAGE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def run_arguments(program: str, directory: Path, command: list[str]) -> list[str]:
    arguments = [program, "run", "--rm", "--platform", PLATFORM, "--network", "none"]
    user = os.getuid() if hasattr(os, "getuid") else 0
    if user:
        arguments += ["--user", f"{user}:{os.getgid()}"]
    else:
        arguments += ["--env", "OMPI_ALLOW_RUN_AS_ROOT=1", "--env", "OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1"]
    arguments += ["--mount", f"type=bind,source={directory},target=/case", "--workdir", "/case", IMAGE,
                  "bash", "-ec", 'cd /case; exec "$@"', "bash", *command]
    return arguments


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) < 2:
        print("Usage: python -m windforma.foam_docker CASE_DIRECTORY COMMAND [ARG ...]", file=sys.stderr)
        return 2
    directory = Path(arguments[0]).resolve()
    if not directory.is_dir():
        print(f"Case directory not found: {directory}", file=sys.stderr)
        return 2
    program = docker_program()
    if program is None:
        print("Docker was not found. Install Docker Desktop or Docker Engine, start it, and retry.", file=sys.stderr)
        return 127
    if not image_present(program, timeout=30.):
        pulled = subprocess.run([program, "pull", "--platform", PLATFORM, IMAGE], check=False)
        if pulled.returncode:
            print("Unable to pull the OpenFOAM image. Check that Docker is running and online.", file=sys.stderr)
            return pulled.returncode
    return subprocess.run(run_arguments(program, directory, arguments[1:]), check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
