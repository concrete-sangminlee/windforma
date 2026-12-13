"""Scale ground motion records to a two-parameter design response spectrum."""

from math import ceil, isfinite, log10

from .site_spectrum import SITE_KEY, from_site


TARGET_DAMPING = 0.05
POINTS_PER_DECADE = 100
MINIMUM_POINTS = 25
PERIOD_LIMITS_S = (0.02, 10.0)
DEFAULT_PERIOD_FACTORS = (0.2, 1.5)
DEFAULT_REQUIRED_RATIO = 1.0
RATIO_LIMITS = (0.5, 2.0)
FACTOR_LIMITS = (0.05, 20.0)
TARGET_KEYS = ("sds_g", "sd1_g", "long_period_s", "lower_period_factor", "upper_period_factor", "required_ratio")


def number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def read_target(values: dict) -> dict:
    values, site = from_site(values)
    if not isinstance(values, dict) or set(values) != set(TARGET_KEYS) or not all(number(values[key]) for key in TARGET_KEYS):
        raise ValueError("Give the design spectrum as finite numbers: " + ", ".join(TARGET_KEYS))
    target = {key: float(values[key]) for key in TARGET_KEYS}
    if site is not None:
        target[SITE_KEY] = site
    if target["sds_g"] <= 0 or target["sd1_g"] <= 0:
        raise ValueError("The design spectral accelerations SDS and SD1 must be greater than zero, in g")
    corner = target["sd1_g"] / target["sds_g"]
    if target["long_period_s"] < corner:
        raise ValueError(f"The long-period transition TL must be at least SD1/SDS = {corner:.3g} s")
    if not 0 < target["lower_period_factor"] < target["upper_period_factor"]:
        raise ValueError("The scaling range needs a lower period factor below its upper period factor, both greater than zero")
    if not RATIO_LIMITS[0] <= target["required_ratio"] <= RATIO_LIMITS[1]:
        raise ValueError(f"The required ratio of record to design spectrum must lie between {RATIO_LIMITS[0]:g} and {RATIO_LIMITS[1]:g}")
    return target


def design_spectrum(periods, sds_g: float, sd1_g: float, long_period_s: float):
    import numpy as np

    periods = np.asarray(periods, dtype=float)
    corner = sd1_g / sds_g
    start = 0.2 * corner
    rising = sds_g * (0.4 + 0.6 * periods / start)
    beyond = np.maximum(periods, start)
    return np.where(periods < start, rising,
                    np.where(periods <= corner, sds_g,
                             np.where(periods <= long_period_s, sd1_g / beyond, sd1_g * long_period_s / beyond**2)))


def scaling_range(target: dict, fundamental_periods: dict) -> tuple[float, float]:
    lower = float(f"{target['lower_period_factor'] * min(fundamental_periods.values()):.6g}")
    upper = float(f"{target['upper_period_factor'] * max(fundamental_periods.values()):.6g}")
    if lower < PERIOD_LIMITS_S[0] or upper > PERIOD_LIMITS_S[1]:
        raise ValueError(f"The scaling range of {lower:g} s to {upper:g} s must lie within "
                         f"{PERIOD_LIMITS_S[0]:g} s to {PERIOD_LIMITS_S[1]:g} s")
    return lower, upper


def scaling_periods(lower_s: float, upper_s: float):
    import numpy as np

    count = max(MINIMUM_POINTS, ceil(POINTS_PER_DECADE * log10(upper_s / lower_s)) + 1)
    periods = [float(f"{period:.6g}") for period in np.geomspace(lower_s, upper_s, count)]
    periods[0], periods[-1] = lower_s, upper_s
    return np.array(periods)


def combined_spectrum(spectra: dict):
    import numpy as np

    stacked = np.array(list(spectra.values()))
    return stacked[0] if len(stacked) == 1 else np.sqrt(np.sum(stacked**2, axis=0))


def scale_factor(spectra: dict, target_g, required_ratio: float, gravity: float) -> tuple[float, int]:
    import numpy as np

    combined = combined_spectrum(spectra)
    if np.any(combined <= 0):
        raise ValueError("The record has no response at one of the scaling periods, so it cannot be scaled")
    demand = required_ratio * np.asarray(target_g) * gravity / combined
    index = int(np.argmax(demand))
    factor = float(demand[index])
    if not FACTOR_LIMITS[0] <= factor <= FACTOR_LIMITS[1]:
        raise ValueError(f"The record would need a scale factor of {factor:.3g}, outside {FACTOR_LIMITS[0]:g} to "
                         f"{FACTOR_LIMITS[1]:g}. Check the units of the record and the design spectrum, or choose another record.")
    return factor, index
