"""Execute the standard OpenFOAM case workflow."""

from pathlib import Path
import subprocess


def run_openfoam(directory: Path, ranks: int, launcher: str | None = None) -> None:
    command = ["bash", "run-openfoam.sh", str(ranks)]
    if launcher:
        if "/" in launcher:
            launcher = str(Path(launcher).expanduser().absolute())
        command = [launcher, str(directory), *command]
    subprocess.run(command, cwd=directory, check=True)
