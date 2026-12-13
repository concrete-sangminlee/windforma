"""Execute the standard OpenFOAM case workflow."""

from pathlib import Path
import subprocess
import sys

from .surface_preview import discard_previews


def foam_command(directory: Path, command: list[str], launcher: str | None) -> list[str]:
    if launcher == "docker":
        return [sys.executable, "-m", "windforma.foam_docker", str(directory), *command]
    if launcher:
        if "/" in launcher:
            launcher = str(Path(launcher).expanduser().absolute())
        command = [launcher, str(directory), *command]
    return command


def run_openfoam(directory: Path, ranks: int, launcher: str | None = None, *, stage: str | None = None) -> None:
    args = ["bash", "run-openfoam.sh", str(ranks)]
    if stage is not None:
        args.append(stage)
    command = foam_command(directory, args, launcher)
    try:
        subprocess.run(command, cwd=directory, check=True)
    finally:
        discard_previews(directory)
