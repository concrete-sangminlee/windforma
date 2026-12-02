"""Read the study inventory and its case order without altering solver files."""

from dataclasses import dataclass
from html import escape
import json
from math import hypot
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Job
from .directional import STUDY_FILE, prepare_directions, validate_study_angles
from .provenance import case_checksums
from .stl_context import CONTEXT_SURFACE, context_refinement_level
from .stl_directional import STL_STUDY_FILE, prepare_stl_directions
from .stl_mesh import NearWallRefinement, WallLayers
from .workspace_setup import publish_prepared_directory, setup_name
from .workspace_study_runner import record_study_preparation
from .workspace_view import BUILDING_SURFACE, preview_surface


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
        (STL_STUDY_FILE, "stl_wind_direction", "STL building"),
        (STUDY_FILE, "wind_direction", "Rectangular"),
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


def prepare_stl_study_from_case(source: Path, destination: Path, job: Job, angles: list[float]) -> None:
    surface = preview_surface(source)
    manifest_path = source / "stl-mesh.json"
    if surface is None or manifest_path.is_symlink():
        raise ValueError("Unable to verify the source STL and mesh settings.")
    manifest = json.loads(manifest_path.read_bytes())
    if not isinstance(manifest, dict) or manifest.get("kind") != "stl_mesh" or manifest.get("schema_version") != 1:
        raise ValueError("Unable to read the STL mesh settings.")
    rel_surface = BUILDING_SURFACE.as_posix()
    if case_checksums(source, (rel_surface,))[rel_surface] != manifest.get("canonical_sha256"):
        raise ValueError("The building STL fingerprint differs from the mesh settings.")
    context = None
    settings = manifest.get("context")
    if settings is None and (source / CONTEXT_SURFACE).exists():
        raise ValueError("Unable to read the surroundings STL mesh settings.")
    if settings is not None:
        context = source / CONTEXT_SURFACE
        if (not isinstance(settings, dict) or context.is_symlink() or not context.is_file()
                or case_checksums(source, (CONTEXT_SURFACE,))[CONTEXT_SURFACE] != settings.get("sha256")):
            raise ValueError("The surroundings STL differs from the original mesh settings.")
    wake = manifest.get("wake_refinement")
    length = wake_level = None
    try:
        if wake is not None:
            dx, dy = job.wind.direction
            low, high = wake["minimum_xyz_m"], wake["maximum_xyz_m"]
            length = hypot(high[0] - low[0] - job.building.width_m - job.building.height_m * abs(dy),
                           high[1] - low[1] - job.building.depth_m - job.building.height_m * abs(dx)) / job.building.height_m
            wake_level = wake["refinement_level"]
            if type(wake_level) is not int or wake_level < 0:
                raise ValueError("Check the wake refinement level.")
        layers = WallLayers(**manifest["wall_layers"]) if manifest.get("wall_layers") is not None else None
        near_wall = (NearWallRefinement(**manifest["near_wall_refinement"])
                     if manifest.get("near_wall_refinement") is not None else None)
        level = manifest["refinement_level"]
        if type(level) is not int or level < 0:
            raise ValueError("Check the STL surface refinement level.")
    except (IndexError, KeyError, TypeError) as error:
        raise ValueError("Unable to read the STL mesh refinement settings.") from error
    prepare_stl_directions(job, surface, destination, angles, level, length, wake_level, layers, near_wall,
                           context=context, context_level=context_refinement_level(manifest))


def prepare_workspace_study(root: Path, source: Path, values: dict[str, str]) -> str:
    name = setup_name(values)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    try:
        angles = [float(value) for value in values.get("angles", "").replace(",", " ").split()]
        validate_study_angles(angles)
    except ValueError as error:
        raise ValueError("Enter distinct incoming wind bearings from 0° up to 360°, separated by commas or spaces.") from error
    job = Job.read_case(source)
    with TemporaryDirectory(prefix=".windforma-study-", dir=root) as directory:
        study = Path(directory) / "study"
        if (source / "stl-mesh.json").is_file():
            prepare_stl_study_from_case(source, study, job, angles)
            manifest = STL_STUDY_FILE
        else:
            if (source / ".windforma-empty-abl").exists() or not (source / "run-openfoam.sh").is_file():
                raise ValueError("Create a wind direction study from a rectangular or STL case.")
            prepare_directions(job, study, angles)
            manifest = STUDY_FILE
        record_study_preparation(study, source.name, manifest == STL_STUDY_FILE)
        publish_prepared_directory(study, destination, manifest)
    return name


def render_new_study(source: str, token: str, return_url: str, values: dict[str, str], error: str = "") -> str:
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    angles = escape(values.get("angles", "0, 45, 90, 135, 180, 225, 270, 315"))
    return f'''
      <nav class="case-nav" aria-label="Case navigation"><a href="{escape(return_url)}">← Source case</a></nav>
      <div class="intro detail-intro"><div><h1>Create wind direction study</h1><p class="path">Source case {escape(source)}</p></div></div>
      <form class="setup panel" method="post" action="/new-study">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="source" value="{escape(source)}">
        {alert}
        <div class="setup-fields">
          <label>Study name<input name="name" required maxlength="128" value="{escape(values.get('name', ''))}"></label>
          <label>Incoming wind bearings (°)<input name="angles" required value="{angles}" aria-describedby="study-angle-help"></label>
        </div>
        <p class="path" id="study-angle-help">Use commas or spaces. The study uses the geometry and analysis settings of the source case.</p>
        <button type="submit" class="primary geometry-submit">Create wind direction study</button>
      </form>'''
