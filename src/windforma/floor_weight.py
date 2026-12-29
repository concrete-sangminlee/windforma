"""Work out how much every floor of a building weighs from what it is made of."""

from math import isfinite

from .frame_analysis import LINES


KEY = "floor_build_up"
GRAVITY_M_S2 = 9.80665
CONCRETE_KN_M3, STEEL_KN_M3 = 24.0, 77.0
MATERIALS = {"concrete": CONCRETE_KN_M3, "steel": STEEL_KN_M3}
INPUTS = ("slab_mm", "finishes_kn_m2", "roof_finishes_kn_m2", "partitions_kn_m2", "facade_kn_m2")
FRAME = "frame"
LEAST_PARTITIONS_KN_M2, PARTITIONS_CLAUSE = 0.5, "KDS 41 17 00, 7.2.1"
MOST_SLAB_MM, MOST_LAYER_KN_M2 = 1000.0, 20.0
TYPICAL = {"slab_mm": 150.0, "finishes_kn_m2": 1.5, "roof_finishes_kn_m2": 1.5, "partitions_kn_m2": 1.0, "facade_kn_m2": 1.0}


def read_build_up(values) -> dict:
    if not isinstance(values, dict) or set(values) - {FRAME} != set(INPUTS):
        raise ValueError("The weight of a floor needs the slab thickness, the finishes of the floors and of the roof, the partition walls and the "
                         "outer walls")
    if values.get(FRAME, "concrete") not in MATERIALS:
        raise ValueError("The frame is of concrete or of steel")
    if any(type(values[key]) not in (int, float) or not isfinite(values[key]) or values[key] < 0 for key in INPUTS):
        raise ValueError("The slab thickness and the layers of a floor must be finite numbers of zero or more")
    if values["slab_mm"] > MOST_SLAB_MM:
        raise ValueError(f"A slab of {values['slab_mm']:g} mm is thicker than {MOST_SLAB_MM:g} mm: enter it in millimetres")
    if max(values[key] for key in INPUTS[1:]) > MOST_LAYER_KN_M2:
        raise ValueError(f"A layer above {MOST_LAYER_KN_M2:g} kN/m² is not part of an ordinary floor: enter it in kN/m²")
    if 0 < values["partitions_kn_m2"] < LEAST_PARTITIONS_KN_M2:
        raise ValueError(f"Partition walls count with at least {LEAST_PARTITIONS_KN_M2:g} kN/m² ({PARTITIONS_CLAUSE}): enter that much or more, or 0 for a "
                         "floor without them")
    return {FRAME: values.get(FRAME, "concrete"), **{key: float(values[key]) for key in INPUTS}}


def breakdown(model: dict, build_up: dict) -> list:
    build_up = read_build_up(build_up)
    xs, ys = (model[key] for key in LINES)
    heights, count = model["story_heights_m"], len(model["story_heights_m"])
    plan = xs[-1] - xs[0], ys[-1] - ys[0]
    column_x, column_y, width, depth = (model[key] for key in ("column_width_x_m", "column_depth_y_m", "beam_width_m", "beam_depth_m"))
    slab, unit = build_up["slab_mm"] / 1000.0, MATERIALS[build_up[FRAME]]
    covered = (plan[0] + column_x) * (plan[1] + column_y)
    lengths = len(ys) * (plan[0] - (len(xs) - 1) * column_x) + len(xs) * (plan[1] - (len(ys) - 1) * column_y)
    posts = len(xs) * len(ys) * column_x * column_y
    around = 2 * (plan[0] + column_x + plan[1] + column_y)
    rows = []
    for level, height in enumerate(heights, 1):
        above = heights[level] if level < count else 0.0
        roof = level == count
        rows.append({
            "slab_kn": CONCRETE_KN_M3 * slab * covered,
            "beams_kn": unit * width * max(depth - slab, 0.0) * lengths,
            "columns_kn": unit * posts * (max(height - slab, 0.0) + (max(above - slab, 0.0) if above else 0.0)) / 2,
            "finishes_kn": build_up["roof_finishes_kn_m2" if roof else "finishes_kn_m2"] * covered,
            "partitions_kn": 0.0 if roof else build_up["partitions_kn_m2"] * covered,
            "facade_kn": build_up["facade_kn_m2"] * around * (height + above) / 2,
        })
    return rows


def masses_kg(model: dict, build_up: dict) -> list:
    return [1000.0 * sum(row.values()) / GRAVITY_M_S2 for row in breakdown(model, build_up)]
