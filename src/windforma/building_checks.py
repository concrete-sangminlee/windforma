"""Refuse a building that cannot be meant as entered: wrong units, floors lighter than their own frame, a stiffness of another material."""

from . import rc_sections


CONCRETE_KG_M3, CONCRETE_DENSITY_CLAUSE = 2300.0, "KDS 14 20 10, 4.3.3 (1)"
WEIGHT_TOLERANCE = 0.02
LEAST_SLAB_M, LEAST_SLAB_CLAUSE = 0.09, "KDS 14 20 30, 4.2.2"
HEAVY_FLOOR_KG_M2 = 3000.0
BAY_M = ("Bay width along", 1.0, 40.0, "m")
STEEL_MODULUS_PA = (180e9, 230e9)
STIFFEST_CONCRETE_PA, USUAL_CONCRETE_PA = 45e9, (22e9, 33e9)
MODULUS_HIGH, MODULUS_BAND = 1.5, (0.9, 1.1)
MODULUS, FLOOR_WEIGHT = "concrete_modulus", "floor_weight"
BOUNDS = {
    "story_heights_m": ("Story height", 1.5, 30.0, "m"),
    "column_width_x_m": ("Column width along X", 0.1, 5.0, "m"),
    "column_depth_y_m": ("Column depth along Y", 0.1, 5.0, "m"),
    "beam_width_m": ("Beam width", 0.05, 5.0, "m"),
    "beam_depth_m": ("Beam depth", 0.1, 5.0, "m"),
    "youngs_modulus_pa": ("Young's modulus", 1e9, 400e9, "Pa"),
}
FLOOR_KG_M2 = (30.0, 10000.0)
SLIPS = {"m": ((1000.0, "millimetres"), (100.0, "centimetres")), "Pa": ((1000.0, "MPa typed as GPa"),)}


def shown(value: float, unit: str) -> str:
    return f"{value / 1e9:g} GPa" if unit == "Pa" else f"{value:g} {unit}"


def bounded(name: str, value: float, low: float, high: float, unit: str) -> None:
    if low <= value <= high:
        return
    hint = ""
    for factor, meant in SLIPS[unit]:
        if low <= value / factor <= high:
            hint = f" Did you enter {meant}? That would be {shown(value / factor, unit)}."
            break
    raise ValueError(f"{name} {shown(value, unit)} is outside {shown(low, unit)} to {shown(high, unit)}.{hint}")


def check_sizes(model: dict) -> None:
    for key, (name, low, high, unit) in BOUNDS.items():
        values = model.get(key)
        for value in values if isinstance(values, list) else [] if values is None else [values]:
            bounded(name, value, low, high, unit)
    for axis, size, label in (("x", "column_width_x_m", "width along X"), ("y", "column_depth_y_m", "depth along Y")):
        lines = model[f"column_lines_{axis}_m"]
        bays, (name, low, high, unit) = [second - first for first, second in zip(lines, lines[1:])], BAY_M
        for bay in bays:
            bounded(f"{name} {axis.upper()}", bay, low, high, unit)
        bay = min(bays)
        if model[size] >= bay:
            raise ValueError(f"The columns are {model[size]:g} m in {label}, but the narrowest bay there is only {bay:g} m wide")


def plan_area_m2(model: dict) -> float:
    return ((model["column_lines_x_m"][-1] - model["column_lines_x_m"][0]) * (model["column_lines_y_m"][-1] - model["column_lines_y_m"][0]))


def check_floor_masses(model: dict, masses: dict) -> None:
    area, (low, high) = plan_area_m2(model), FLOOR_KG_M2
    for name, mass in masses.items():
        if not low <= mass / area <= high:
            raise ValueError(f"Floor {name} would weigh {mass * 9.80665 / 1000 / area:,.4g} kN/m² over its {area:,.4g} m². A real floor weighs about 3 to 20 kN/m²: "
                             "check the mass, in tonnes in the form and in kilograms in a model file")


def frame_masses_kg(model: dict, heights: list, density: float = CONCRETE_KG_M3, slab: float = 0.0) -> list:
    xs, ys = model["column_lines_x_m"], model["column_lines_y_m"]
    column_x, column_y = model["column_width_x_m"], model["column_depth_y_m"]
    width, depth = model["beam_width_m"], model["beam_depth_m"]
    along = len(ys) * sum(max(second - first - max(column_x, width), 0.0) for first, second in zip(xs, xs[1:]))
    across = len(xs) * sum(max(second - first - max(column_y, width), 0.0) for first, second in zip(ys, ys[1:]))
    beams, columns = width * max(depth - slab, 0.0) * (along + across), len(xs) * len(ys) * column_x * column_y
    above = [*heights[1:], 0.0]
    return [density * (beams + columns * (own + upper) / 2) for own, upper in zip(heights, above, strict=True)]


def check_floor_weights(model: dict, heights: list, permanent: list, names: list) -> dict:
    own = frame_masses_kg(model, heights)
    for name, mass, least in zip(names, permanent, own, strict=True):
        if mass < least * (1 - WEIGHT_TOLERANCE):
            raise ValueError(f"Floor {name} has a mass of {mass / 1000:,.1f} t, but its own concrete beams and columns already weigh {least / 1000:,.1f} t. "
                             "Enter the mass of the whole floor in tonnes: slab, beams, columns, finishes and walls")
    area = plan_area_m2(model)
    slab, under = CONCRETE_KG_M3 * LEAST_SLAB_M * area, frame_masses_kg(model, heights, slab=LEAST_SLAB_M)
    return {"frame_mass_kg": own, "least_slab_mass_kg": slab,
            "too_light": [name for name, mass, least in zip(names, permanent, under, strict=True) if mass < least + slab],
            "too_heavy": [name for name, mass in zip(names, permanent, strict=True) if mass > HEAVY_FLOOR_KG_M2 * area]}


def check_modulus(young: float, concrete_mpa: float | None) -> dict:
    if concrete_mpa is None:
        if young > STIFFEST_CONCRETE_PA:
            raise ValueError(f"Young's modulus {young / 1e9:g} GPa is far above that of concrete, 25 to 39 GPa. Enter the modulus of the concrete, or choose "
                             "a steel system")
        return {"young_pa": young, "code_pa": None, "ratio": None, "met": USUAL_CONCRETE_PA[0] <= young <= USUAL_CONCRETE_PA[1]}
    code = rc_sections.elastic_modulus_mpa(concrete_mpa) * 1e6
    if young > MODULUS_HIGH * code:
        raise ValueError(f"Young's modulus {young / 1e9:g} GPa is far above the {code / 1e9:.1f} GPa of concrete with f_ck {concrete_mpa:g} MPa "
                         f"({rc_sections.MODULUS_CLAUSE})")
    return {"young_pa": young, "code_pa": code, "ratio": young / code, "met": MODULUS_BAND[0] <= young / code <= MODULUS_BAND[1]}


def check_steel_modulus(young: float) -> None:
    low, high = STEEL_MODULUS_PA
    if not low <= young <= high:
        raise ValueError(f"Young's modulus {young / 1e9:g} GPa is not that of steel, about 205 GPa. Correct it, or choose a concrete system")


def check_concrete_building(model: dict, heights: list, permanent: list, names: list, concrete_mpa: float | None = None) -> dict:
    return {FLOOR_WEIGHT: check_floor_weights(model, heights, permanent, names),
            MODULUS: check_modulus(model["youngs_modulus_pa"], concrete_mpa)}


def conditions(found: dict) -> list:
    return [{"key": key, **row} if key == MODULUS else
            {"key": key, "met": not row["too_light"] and not row["too_heavy"], "stories": row["too_light"], "heavy": row["too_heavy"]}
            for key, row in found.items()]
