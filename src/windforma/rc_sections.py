"""Strength rules of KDS 14 20 for rectangular reinforced concrete sections of normal-weight concrete."""

from math import isfinite, sqrt


CODE = "KDS 14 20"
FLEXURE_CODE = "KDS 14 20 20"
SHEAR_CODE = "KDS 14 20 22"
INPUTS = ("concrete_strength_mpa", "rebar_yield_mpa", "stirrup_yield_mpa", "bar_centre_mm")
STEEL_MODULUS_MPA = 200_000.0
BLOCK_STRENGTH_MPA = (40.0, 50.0, 60.0, 70.0, 80.0, 90.0)
BLOCK_STRAIN = (0.0033, 0.0032, 0.0031, 0.0030, 0.0029, 0.0028)
BLOCK_ETA = (1.00, 0.97, 0.95, 0.91, 0.87, 0.84)
BLOCK_BETA = (0.80, 0.80, 0.76, 0.74, 0.72, 0.70)
CONCRETE_RANGE_MPA = (18.0, 90.0)
REBAR_LIMIT_MPA = 600.0
STIRRUP_LIMIT_MPA = 500.0
ORDINARY_YIELD_MPA = 400.0
TENSION_STRAIN = 0.005
TENSION_YIELD_MULTIPLE = 2.5
FLEXURAL_STRAIN = 0.004
FLEXURAL_YIELD_MULTIPLE = 2.0
PHI_TENSION = 0.85
PHI_COMPRESSION = 0.65
PHI_SHEAR = 0.75
RUPTURE_FACTOR = 0.63
CRACKING_MULTIPLE = 1.2
ONE_THIRD_MORE = 4.0 / 3.0
ROOT_LIMIT_MPA = 8.4
MINIMUM_STIRRUP_ROOT = 0.0625
MINIMUM_STIRRUP_MPA = 0.35
SPACING_LIMIT_MM = 600.0
MEAN_STRENGTH_STEPS = ((40.0, 4.0), (60.0, 6.0))
MODULUS_FACTOR_MPA = 8500.0
MODULUS_CLAUSE = "KDS 14 20 10, Eq. (4.3-2)"
TRANSITION_STEPS = 64
BISECTIONS = 60
BARS = {"D10": (9.53, 71.33), "D13": (12.7, 126.7), "D16": (15.9, 198.6), "D19": (19.1, 286.5), "D22": (22.2, 387.1),
        "D25": (25.4, 506.7), "D29": (28.6, 642.4), "D32": (31.8, 794.2), "D35": (34.9, 956.6)}


def read_materials(values, depth_mm: float) -> dict:
    if not isinstance(values, dict) or set(values) != set(INPUTS):
        raise ValueError("A beam design needs the concrete strength, the yield strengths of the main bars and of the "
                         "stirrups, and the distance from the concrete face to the centre of the main bars")
    numbers = [values[key] for key in INPUTS]
    if any(type(value) not in (int, float) or not isfinite(value) for value in numbers):
        raise ValueError("The concrete strength, the two yield strengths and the bar distance must be finite numbers")
    concrete, rebar, stirrup, centre = (float(value) for value in numbers)
    low, high = CONCRETE_RANGE_MPA
    if not low <= concrete <= high:
        raise ValueError(f"The concrete strength must be between {low:g} and {high:g} MPa: KDS 14 20 01 calls concrete "
                         f"structural from {low:g} MPa and KDS 14 20 20 gives its stress block up to {high:g} MPa")
    if not 0 < rebar <= REBAR_LIMIT_MPA:
        raise ValueError(f"The yield strength of the main bars must be above 0 and at most {REBAR_LIMIT_MPA:g} MPa "
                         "(KDS 14 20 10, 4.2.4)")
    if not 0 < stirrup <= STIRRUP_LIMIT_MPA:
        raise ValueError(f"The yield strength of the stirrups must be above 0 and at most {STIRRUP_LIMIT_MPA:g} MPa "
                         "(KDS 14 20 22, 4.3.1)")
    if not 0 < centre < depth_mm / 2:
        raise ValueError(f"The distance from the face to the bar centre must be above 0 and below half the beam depth, "
                         f"{depth_mm / 2:g} mm")
    return dict(zip(INPUTS, (concrete, rebar, stirrup, centre), strict=True))


def interpolate(strength: float, values) -> float:
    if strength <= BLOCK_STRENGTH_MPA[0]:
        return values[0]
    for (low, first), (high, second) in zip(zip(BLOCK_STRENGTH_MPA, values), zip(BLOCK_STRENGTH_MPA[1:], values[1:])):
        if strength <= high:
            return first + (second - first) * (strength - low) / (high - low)
    return values[-1]


def stress_block(strength: float) -> dict:
    return {"ultimate_strain": interpolate(strength, BLOCK_STRAIN), "eta": interpolate(strength, BLOCK_ETA),
            "beta_1": interpolate(strength, BLOCK_BETA)}


def strain_limits(rebar: float) -> dict:
    yielding = rebar / STEEL_MODULUS_MPA
    ordinary = rebar <= ORDINARY_YIELD_MPA
    return {"yield": yielding, "compression_controlled": yielding,
            "tension_controlled": TENSION_STRAIN if ordinary else TENSION_YIELD_MULTIPLE * yielding,
            "flexural_minimum": FLEXURAL_STRAIN if ordinary else FLEXURAL_YIELD_MULTIPLE * yielding}


def reduction_factor(strain: float, limits: dict) -> float:
    low, high = limits["compression_controlled"], limits["tension_controlled"]
    if strain >= high:
        return PHI_TENSION
    if strain <= low:
        return PHI_COMPRESSION
    return PHI_COMPRESSION + (PHI_TENSION - PHI_COMPRESSION) * (strain - low) / (high - low)


def elastic_modulus_mpa(strength: float) -> float:
    (low, small), (high, large) = MEAN_STRENGTH_STEPS
    share = min(max((strength - low) / (high - low), 0.0), 1.0)
    return MODULUS_FACTOR_MPA * (strength + small + (large - small) * share) ** (1.0 / 3.0)


def rupture_modulus_mpa(strength: float) -> float:
    return RUPTURE_FACTOR * sqrt(strength)


def cracking_moment_nmm(width: float, depth: float, strength: float) -> float:
    return rupture_modulus_mpa(strength) * width * depth**2 / 6.0


def block_force_per_mm(width: float, strength: float, block: dict) -> float:
    return block["eta"] * 0.85 * strength * width * block["beta_1"]


def strength_at(axis: float, width: float, effective: float, strength: float, block: dict, limits: dict):
    strain = block["ultimate_strain"] * (effective - axis) / axis
    force = block_force_per_mm(width, strength, block) * axis
    factor = reduction_factor(strain, limits)
    return factor * force * (effective - block["beta_1"] * axis / 2.0), force, strain, factor


def axis_limits(effective: float, block: dict, limits: dict):
    ultimate = block["ultimate_strain"]
    return (effective * ultimate / (ultimate + limits["tension_controlled"]),
            effective * ultimate / (ultimate + limits["flexural_minimum"]))


def transition_axes(effective: float, block: dict, limits: dict) -> list:
    controlled, deepest = axis_limits(effective, block, limits)
    return [controlled + (deepest - controlled) * step / TRANSITION_STEPS for step in range(TRANSITION_STEPS + 1)]


def flexural_capacity_nmm(width: float, effective: float, strength: float, rebar: float) -> float:
    block, limits = stress_block(strength), strain_limits(rebar)
    return max(strength_at(axis, width, effective, strength, block, limits)[0]
               for axis in transition_axes(effective, block, limits))


def flexural_steel(moment: float, width: float, effective: float, strength: float, rebar: float) -> dict:
    block, limits = stress_block(strength), strain_limits(rebar)
    if moment <= 0:
        return {"adequate": True, "steel_mm2": 0.0, "neutral_axis_mm": None, "net_tensile_strain": None,
                "reduction_factor": None}
    per_mm = block_force_per_mm(width, strength, block)
    controlled, _ = axis_limits(effective, block, limits)
    inside = effective**2 - 2.0 * block["beta_1"] * moment / (PHI_TENSION * per_mm)
    axis = (effective - sqrt(inside)) / block["beta_1"] if inside >= 0 else None
    if axis is None or axis > controlled:
        axis = transition_axis(moment, width, effective, strength, block, limits)
    if axis is None:
        return {"adequate": False, "steel_mm2": None, "neutral_axis_mm": None, "net_tensile_strain": None,
                "reduction_factor": None}
    _, force, strain, factor = strength_at(axis, width, effective, strength, block, limits)
    return {"adequate": True, "steel_mm2": force / rebar, "neutral_axis_mm": axis, "net_tensile_strain": strain,
            "reduction_factor": factor}


def transition_axis(moment: float, width: float, effective: float, strength: float, block: dict, limits: dict):
    axes = transition_axes(effective, block, limits)
    values = [strength_at(axis, width, effective, strength, block, limits)[0] for axis in axes]
    if values[0] >= moment:
        return axes[0]
    for (low, below), (high, above) in zip(zip(axes, values), zip(axes[1:], values[1:])):
        if below < moment <= above:
            for _ in range(BISECTIONS):
                middle = (low + high) / 2.0
                if strength_at(middle, width, effective, strength, block, limits)[0] >= moment:
                    high = middle
                else:
                    low = middle
            return high
    return None


def strength_of_steel_nmm(steel: float, width: float, effective: float, strength: float, rebar: float) -> float:
    block, limits = stress_block(strength), strain_limits(rebar)
    low, high = 0.0, effective
    for _ in range(BISECTIONS * 2):
        middle = (low + high) / 2.0
        strain = block["ultimate_strain"] * (effective - middle) / middle
        stress = min(strain * STEEL_MODULUS_MPA, rebar)
        if block_force_per_mm(width, strength, block) * middle > steel * stress:
            high = middle
        else:
            low = middle
    axis = (low + high) / 2.0
    strain = block["ultimate_strain"] * (effective - axis) / axis
    tension = steel * min(strain * STEEL_MODULUS_MPA, rebar)
    return reduction_factor(strain, limits) * tension * (effective - block["beta_1"] * axis / 2.0)


def shear_root_mpa(strength: float) -> float:
    return min(sqrt(strength), ROOT_LIMIT_MPA)


def concrete_shear_n(width: float, effective: float, strength: float) -> float:
    return shear_root_mpa(strength) * width * effective / 6.0


def shear_steel_limit_n(width: float, effective: float, strength: float) -> float:
    return 0.2 * (1.0 - strength / 250.0) * strength * width * effective


def minimum_stirrups_mm2_per_mm(width: float, strength: float, stirrup: float) -> float:
    return max(MINIMUM_STIRRUP_ROOT * sqrt(strength), MINIMUM_STIRRUP_MPA) * width / stirrup


def shear_steel(shear: float, width: float, effective: float, strength: float, stirrup: float) -> dict:
    concrete = concrete_shear_n(width, effective, strength)
    minimum = minimum_stirrups_mm2_per_mm(width, strength, stirrup)
    if shear <= 0.5 * PHI_SHEAR * concrete:
        return {"adequate": True, "steel_n": 0.0, "stirrups_mm2_per_m": 0.0, "governed_by": "none", "spacing_limit_mm": None}
    steel = max(shear / PHI_SHEAR - concrete, 0.0)
    needed = steel / (stirrup * effective)
    spacing = min(effective / 2.0, SPACING_LIMIT_MM)
    if steel > shear_root_mpa(strength) / 3.0 * width * effective:
        spacing /= 2.0
    return {"adequate": steel <= shear_steel_limit_n(width, effective, strength), "steel_n": steel,
            "stirrups_mm2_per_m": max(needed, minimum) * 1000.0,
            "governed_by": "strength" if needed > minimum else "minimum", "spacing_limit_mm": spacing}
