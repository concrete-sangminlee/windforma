from dataclasses import dataclass, replace
import json
from math import cos, isfinite, log1p, radians, sin
from pathlib import Path
import tomllib

from .inlet_table import HeightTable, interpolate, read_height_table


VON_KARMAN = 0.41
RANS_C_MU = 0.09
RANS_MODELS = ("kEpsilon", "kOmegaSST")
STL_TURBULENCE_ADVECTION = ("limitedLinear", "upwind")


def wind_direction(from_deg: float) -> tuple[float, float]:
    angle = radians(from_deg)
    x, y = -sin(angle), -cos(angle)
    return (0.0 if abs(x) < 1e-12 else x, 0.0 if abs(y) < 1e-12 else y)


@dataclass(frozen=True)
class Building:
    width_m: float
    depth_m: float
    height_m: float


@dataclass(frozen=True)
class Wind:
    from_deg: float
    reference_speed_m_s: float
    reference_height_m: float
    roughness_length_m: float
    air_density_kg_m3: float = 1.225
    ground_roughness_length_m: float | None = None
    inlet_velocity_profile: HeightTable | None = None
    inlet_tke_profile: HeightTable | None = None

    @property
    def direction(self) -> tuple[float, float]:
        return wind_direction(self.from_deg)

    @property
    def friction_velocity(self) -> float:
        return VON_KARMAN * self.reference_speed_m_s / log1p(
            self.reference_height_m / self.roughness_length_m
        )

    @property
    def dynamic_pressure_pa(self) -> float:
        return 0.5 * self.air_density_kg_m3 * self.reference_speed_m_s**2

    @property
    def effective_ground_roughness_length_m(self) -> float:
        value = self.ground_roughness_length_m
        return self.roughness_length_m if value is None else value

    @property
    def velocity_profile_scale(self) -> float:
        return self.reference_speed_m_s / interpolate(self.inlet_velocity_profile, self.reference_height_m)


@dataclass(frozen=True)
class Solver:
    cells_per_height: int = 8
    iterations: int = 400
    ranks: int = 1
    ground_first_cell_m: float | None = None
    roof_first_cell_m: float | None = None
    facade_first_cell_m: float | None = None
    equilibrium_abl_diffusion: bool = False
    kinematic_viscosity_m2_s: float = 1.5e-5
    non_orthogonal_correctors: int | None = None
    pressure_relaxation: float = 0.25
    velocity_relaxation: float = 0.55
    turbulence_relaxation: float = 0.55
    turbulence_model: str = "kEpsilon"
    turbulence_advection: str = "limitedLinear"

    @property
    def dissipation_field(self) -> str:
        return "omega" if self.turbulence_model == "kOmegaSST" else "epsilon"

    def simple_controls(self, *, imported: bool = False) -> dict:
        correctors = self.non_orthogonal_correctors
        return {
            "non_orthogonal_correctors": int(imported) if correctors is None else correctors,
            "pressure_relaxation": self.pressure_relaxation,
            "velocity_relaxation": self.velocity_relaxation,
            "turbulence_relaxation": self.turbulence_relaxation,
        }


@dataclass(frozen=True)
class TransientPlan:
    time_step_s: float
    steps: int

    def __post_init__(self):
        if type(self.steps) is not int or self.steps < 1:
            raise ValueError("transient steps must be a positive integer")
        if (type(self.time_step_s) not in (int, float) or not isfinite(self.time_step_s)
                or self.time_step_s <= 0 or not isfinite(self.duration_s)):
            raise ValueError("the transient time step and total duration must be positive and finite")

    @property
    def duration_s(self) -> float:
        return self.time_step_s * self.steps


@dataclass(frozen=True)
class Domain:
    upstream_h: float = 5
    downstream_h: float = 15
    lateral_h: float = 5
    above_roof_h: float = 5


@dataclass(frozen=True)
class Job:
    building: Building
    wind: Wind
    solver: Solver
    domain: Domain = Domain()

    def reference_fluid_properties(self) -> dict:
        viscosity = self.solver.kinematic_viscosity_m2_s
        return {
            "air_density_kg_m3": self.wind.air_density_kg_m3,
            "kinematic_viscosity_m2_s": viscosity,
            "reference_reynolds_number": self.wind.reference_speed_m_s * self.building.height_m / viscosity,
            "reynolds_reference_speed_m_s": self.wind.reference_speed_m_s,
            "reynolds_reference_length_m": self.building.height_m,
        }

    @classmethod
    def read(cls, path: Path) -> "Job":
        with path.open("rb") as stream:
            return cls.from_mapping(tomllib.load(stream))

    @classmethod
    def read_case(cls, directory: Path) -> "Job":
        with (directory / "inputs.json").open(encoding="utf-8") as stream:
            return cls.from_mapping(json.load(stream))

    @classmethod
    def from_mapping(cls, data: object) -> "Job":
        if not isinstance(data, dict):
            raise ValueError("case inputs must contain building and wind tables")
        extra = data.keys() - {"building", "wind", "solver", "domain"}
        if extra:
            raise ValueError(f"unknown input section(s): {', '.join(sorted(extra))}")
        building = read_section(Building, data.get("building"), "building")
        wind = read_section(Wind, data.get("wind"), "wind")
        solver = read_section(Solver, data.get("solver", {}), "solver")
        if not 0 <= wind.from_deg < 360:
            raise ValueError("wind.from_deg must be in [0, 360)")
        if solver.turbulence_model == "kOmegaSST" and solver.equilibrium_abl_diffusion:
            raise ValueError("equilibrium_abl_diffusion applies to the kEpsilon model")
        domain = read_section(Domain, data.get("domain", {}), "domain")
        return cls(building, wind, solver, domain)


def read_section(model, values, name):
    if not isinstance(values, dict):
        raise ValueError(f"[{name}] must be a table")
    try:
        section = model(**values)
    except TypeError as error:
        raise ValueError(f"[{name}]: {error}") from error

    for key, value in vars(section).items():
        if model is Wind and key in {"inlet_velocity_profile", "inlet_tke_profile"}:
            continue
        optional = ((model is Solver and (key.endswith("_first_cell_m") or key == "non_orthogonal_correctors"))
                    or (model is Wind and key == "ground_roughness_length_m"))
        if optional and value is None:
            continue
        if model is Solver and key == "turbulence_model":
            valid, expected = value in RANS_MODELS, "kEpsilon or kOmegaSST"
        elif model is Solver and key == "turbulence_advection":
            valid, expected = value in STL_TURBULENCE_ADVECTION, "limitedLinear or upwind"
        elif model is Solver and key == "equilibrium_abl_diffusion":
            valid, expected = type(value) is bool, "a boolean"
        elif model is Solver and key == "non_orthogonal_correctors":
            valid, expected = type(value) is int and value >= 0, "a nonnegative integer"
        elif model is Solver and key.endswith("_relaxation"):
            valid, expected = type(value) in (int, float) and 0 < value <= 1, "in (0, 1]"
        elif model is Solver and key in {"cells_per_height", "iterations", "ranks"}:
            valid = type(value) is int and value > 0
            expected = "a positive integer"
        else:
            valid = type(value) in (int, float) and isfinite(value)
            if key != "from_deg":
                valid = valid and value > 0
            expected = "a finite number" if key == "from_deg" else "a positive finite number"
        if not valid:
            raise ValueError(f"{name}.{key} must be {expected}")
    if model is Wind and section.inlet_velocity_profile is not None:
        field = "wind.inlet_velocity_profile"
        table = read_height_table(section.inlet_velocity_profile, field)
        section = replace(section, inlet_velocity_profile=table)
        if interpolate(table, section.reference_height_m) <= 0:
            raise ValueError(f"{field} speed must be positive at wind.reference_height_m")
        scale = section.velocity_profile_scale
        if scale <= 0 or not isfinite(scale * max(speed for _, speed in table)):
            raise ValueError(f"{field} cannot be scaled to wind.reference_speed_m_s")
    if model is Wind and section.inlet_tke_profile is not None:
        field = "wind.inlet_tke_profile"
        table = read_height_table(section.inlet_tke_profile, field)
        if any(energy <= 0 for _, energy in table):
            raise ValueError(f"{field} requires strictly positive turbulent kinetic energy")
        section = replace(section, inlet_tke_profile=table)
    return section
