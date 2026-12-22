"""Prepare a local run from the bundled tower geometry and wind inputs."""

from functools import cache
from hashlib import sha256
from itertools import count
from pathlib import Path

from .config import Job
from .workspace_setup import AIR_FIELDS, DOMAIN_FIELDS, SOLVER_FIELDS, WIND_FIELDS, prepare_workspace_stl


EXAMPLE_ROOT = Path(__file__).with_name("workspace_assets") / "examples"
EXAMPLE_NAME = "tower"
TOWER = EXAMPLE_ROOT / EXAMPLE_NAME
SURFACES = TOWER / "constant/triSurface"
EXAMPLE_SCHEDULE = TOWER / "trapezoid-stories.csv"
FRAME_SCHEDULE = TOWER / "frame-floors.csv"
FRAME_LOADS = TOWER / "frame-story-loads.csv"
FRAME_MODEL = TOWER / "frame-model.json"
FRAME_RECORD = TOWER / "frame-response.json"
FRAME_COMBINATION = {"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False,
                     "wind_load_multiplier": 2.0}
FRAME_BEAMS = {"concrete_strength_mpa": 40.0, "rebar_yield_mpa": 400.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 65.0}
SEISMIC = EXAMPLE_ROOT / "seismic"
SEISMIC_MODEL = SEISMIC / "building.json"
SEISMIC_RECORDS = {"x": SEISMIC / "ground-motion-x.csv", "y": SEISMIC / "ground-motion-y.csv"}
SEISMIC_RECORD = SEISMIC / "time-history.json"
SEISMIC_SUITE = EXAMPLE_ROOT / "seismic-suite"
SUITE_RECORDS = tuple((f"Synthetic {number}", {axis: SEISMIC_SUITE / f"synthetic-{number}-{axis}.csv" for axis in ("x", "y")})
                      for number in range(1, 8))
SUITE_RECORD = SEISMIC_SUITE / "suite.json"
SUITE_TARGET = {"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5.0, "lower_period_factor": 0.2, "upper_period_factor": 1.5,
                "required_ratio": 1.0}
SUITE_DRIFT_LIMIT_PCT = "1.5"
SUITE_DESIGN = {"system": "rc_intermediate_moment_frame", "seismic_class": "i"}
SPECTRUM_RECORD = SEISMIC / "response-spectrum.json"
SPECTRUM = {key: SUITE_TARGET[key] for key in ("sds_g", "sd1_g", "long_period_s")}
SPECTRUM_GRAVITY = {"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}
SUITE_GRAVITY = SPECTRUM_GRAVITY
SEISMIC_BEAMS = FRAME_BEAMS
COLUMN_BARS = 4
GUST = EXAMPLE_ROOT / "gust"
GUST_RECORD = GUST / "wind-speed.csv"
GUST_HISTORY = GUST / "time-history.json"


def tower_setup_values(root: Path) -> dict[str, str]:
    job = Job.read_case(TOWER)
    base = "tower-45"
    name = base
    for number in count(2):
        if not (root / name).exists() and not (root / name).is_symlink():
            break
        name = f"{base}-{number}"
    values = {"name": name, "scene": "surrounded", "turbulence_model": job.solver.turbulence_model,
              "turbulence_advection": job.solver.turbulence_advection}
    for section, fields in ((job.wind, WIND_FIELDS + AIR_FIELDS), (job.solver, SOLVER_FIELDS),
                            (job.domain, DOMAIN_FIELDS)):
        for key, _, _ in fields:
            value = getattr(section, key)
            values[key] = "" if value is None else format(value, "g")
    return values


def prepare_tower_case(root: Path, values: dict[str, str]) -> str:
    scene = values.get("scene")
    if scene not in ("surrounded", "isolated"):
        raise ValueError("Choose the tower alone or the tower with the neighboring building.")
    surroundings = ("context.stl", (SURFACES / "context.stl").read_bytes()) if scene == "surrounded" else None
    return prepare_workspace_stl(root, "building.stl", "m", (SURFACES / "building.stl").read_bytes(),
                                 values, surroundings)


@cache
def tower_reference_surface() -> tuple[bytes, str]:
    surface = (SURFACES / "building.stl").read_bytes()
    return surface, sha256(surface).hexdigest()


def matches_tower_surface(case: Path, report_hash: str | None) -> bool:
    surface, expected_hash = tower_reference_surface()
    directory = case / "constant/triSurface"
    path = directory / "building.stl"
    if report_hash != expected_hash or directory.parent.is_symlink() or directory.is_symlink() or path.is_symlink():
        return False
    try:
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            return stream.read(len(surface) + 1) == surface
    except OSError:
        return False
