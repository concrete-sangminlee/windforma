"""Read the study inventory and its case order without altering solver files."""

from dataclasses import dataclass
import json
from pathlib import Path

from .directional import STUDY_FILE
from .stl_directional import STL_STUDY_FILE


@dataclass(frozen=True)
class DirectionStudy:
    directory: Path
    geometry: str
    cases: tuple[tuple[str, float], ...]
    imported: bool


def read_study(directory: Path) -> DirectionStudy | None:
    if directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir():
        return None
    for filename, kind, geometry in (
        (STL_STUDY_FILE, "stl_wind_direction", "STL 건물"),
        (STUDY_FILE, "wind_direction", "직육면체"),
    ):
        manifest = directory / filename
        if manifest.is_symlink() or not manifest.is_file():
            continue
        try:
            with manifest.open("rb") as stream:
                data = stream.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                return None
            report = json.loads(data)
        except (OSError, ValueError, RecursionError):
            return None
        if (not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("kind") != kind
                or not isinstance(report.get("cases"), list) or not report["cases"]):
            return None
        cases = []
        seen = set()
        for index, entry in enumerate(report["cases"], start=1):
            case = f"case-{index:03d}"
            angle = entry.get("wind_from_deg") if isinstance(entry, dict) else None
            if type(angle) not in (int, float) or not 0 <= angle < 360 or angle in seen or entry.get("directory") != case:
                return None
            seen.add(angle)
            cases.append((case, angle))
        return DirectionStudy(directory, geometry, tuple(cases), filename == STL_STUDY_FILE)
    return None


def study_library(root: Path) -> list[DirectionStudy]:
    folders = sorted(root.iterdir(), key=lambda path: (path.name.casefold(), path.name))
    return [study for folder in folders if (study := read_study(folder)) is not None]


def named_study(root: Path, name: str) -> DirectionStudy | None:
    if not name or name.startswith(".") or "\x00" in name or Path(name).name != name:
        return None
    return read_study(root / name)
