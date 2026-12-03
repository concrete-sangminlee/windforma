"""Evaluate the neutral logarithmic atmospheric boundary layer at the inlet."""

from math import isfinite, log1p

from .config import RANS_C_MU, VON_KARMAN, Wind
from .inlet_table import interpolate


KEPSILON_C1 = 1.44
KEPSILON_C2 = 1.92


def equilibrium_sigma_epsilon() -> float:
    return VON_KARMAN**2 / (RANS_C_MU**0.5 * (KEPSILON_C2 - KEPSILON_C1))


def inlet_speed(wind: Wind, height: float) -> float:
    if wind.inlet_velocity_profile is not None:
        return wind.velocity_profile_scale * interpolate(wind.inlet_velocity_profile, height)
    return wind.friction_velocity / VON_KARMAN * log1p(height / wind.roughness_length_m)


def inlet_omega(wind: Wind, height: float) -> float:
    return wind.friction_velocity / (VON_KARMAN * RANS_C_MU**0.5 * (height + wind.roughness_length_m))


def inlet_sample(wind: Wind, height: float) -> dict:
    if not isfinite(height) or height < 0:
        raise ValueError("inlet profile heights must be finite and nonnegative")
    u_star = wind.friction_velocity
    roughness = wind.roughness_length_m
    speed = inlet_speed(wind, height)
    k = u_star**2 / RANS_C_MU**0.5
    if wind.inlet_tke_profile is not None:
        k = interpolate(wind.inlet_tke_profile, height)
    dx, dy = wind.direction
    return {
        "height_m": height,
        "mean_speed_m_s": speed,
        "velocity_xyz_m_s": (speed * dx, speed * dy, 0.0),
        "k_m2_s2": k,
        "epsilon_m2_s3": u_star**3 / (VON_KARMAN * (height + roughness)),
    }


def inlet_profile(wind: Wind, heights: list[float]) -> dict:
    result = {
        "model": "tabulated_velocity" if wind.inlet_velocity_profile is not None else "neutral_logarithmic",
        "reference_speed_m_s": wind.reference_speed_m_s,
        "reference_height_m": wind.reference_height_m,
        "roughness_length_m": wind.roughness_length_m,
        "ground_roughness_length_m": wind.effective_ground_roughness_length_m,
        "wind_from_deg": wind.from_deg,
        "friction_velocity_m_s": wind.friction_velocity,
        "samples": [inlet_sample(wind, height) for height in heights],
    }
    if wind.inlet_velocity_profile is not None:
        result["velocity_profile_height_range_m"] = [wind.inlet_velocity_profile[0][0], wind.inlet_velocity_profile[-1][0]]
        result["velocity_profile_scale"] = wind.velocity_profile_scale
    if wind.inlet_tke_profile is not None:
        result["turbulent_kinetic_energy_model"] = "tabulated"
        result["tke_profile_height_range_m"] = [wind.inlet_tke_profile[0][0], wind.inlet_tke_profile[-1][0]]
        result["dissipation_model"] = "neutral_logarithmic_equilibrium"
    return result
