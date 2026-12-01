"""Execute the standard OpenFOAM case workflow."""

from pathlib import Path
import subprocess


def foam_command(directory: Path, command: list[str], launcher: str | None) -> list[str]:
    if launcher:
        if "/" in launcher:
            launcher = str(Path(launcher).expanduser().absolute())
        command = [launcher, str(directory), *command]
    return command


def run_openfoam(directory: Path, ranks: int, launcher: str | None = None) -> None:
    command = foam_command(directory, ["bash", "run-openfoam.sh", str(ranks)], launcher)
    subprocess.run(command, cwd=directory, check=True)
