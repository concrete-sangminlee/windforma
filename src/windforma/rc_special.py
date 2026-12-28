"""Beams, columns and joints of concrete special moment frames, from the strength of their placed bars, by KDS 14 20 80, 4.4 to 4.6."""

from math import pi

from . import column_sections, rc_beams, rc_columns, rc_joints, rc_sections
from .member_forces import TIE_RELATIVE
from .rc_beams import BOTTOM, ENDS, TOP
from .rc_columns import AXES


KEY = "special_frame"
SYSTEM = rc_beams.SPECIAL
OVERSTRENGTH = rc_joints.OVERSTRENGTH
LEAST_STEEL_MPA, MOST_STEEL_RATIO = 1.4, 0.025
LEAST_CONCRETE_MPA = 21.0
SPAN_DEPTHS, WIDTH_SHARE, LEAST_WIDTH_MM, OVERHANG_DEPTHS = 4.0, 0.3, 250.0, 0.75
LEAST_COLUMN_MM, COLUMN_SHARE = 300.0, 0.4
AXIAL_SHARE, LOW_AXIAL_SHARE = 0.1, 0.05
CORE_FACTORS = (0.3, 0.09)
SPACING_X = {"base_mm": 100.0, "width_mm": 350.0, "most_mm": 150.0, "least_mm": 100.0}
HOOP_WIDTH_SHARE, HOOP_BAR_DIAMETERS, BETWEEN_LIMIT_MM = 0.25, 6.0, 150.0
LEG_DISTANCE_MM = 350.0
AXIAL_STEPS = 65


def least_steel_mm2(section: dict, materials: dict) -> float:
    return LEAST_STEEL_MPA * section["width_mm"] * section["effective_depth_mm"] / materials["rebar_yield_mpa"]


def beam_moment_nm(face: dict, section: dict, materials: dict) -> float:
    deep = {**section, "effective_depth_mm": face["effective_depth_mm"]}
    strong = {**materials, "rebar_yield_mpa": OVERSTRENGTH * materials["rebar_yield_mpa"]}
    return rc_joints.face_strength(face["steel_mm2"], deep, strong) / rc_sections.PHI_TENSION / 1000.0


def sway_shear_n(faces: dict, section: dict, materials: dict, clear_m: float) -> float:
    moment = {(end, face): beam_moment_nm(faces[end][face], section, materials) for end in ENDS for face in (TOP, BOTTOM)}
    return max(moment["start", TOP] + moment["end", BOTTOM], moment["start", BOTTOM] + moment["end", TOP]) / clear_m


def gravity_shears(intensities: dict, combos: list, spans, column_m, zone_m: float) -> dict:
    import numpy as np

    from . import load_combinations

    clear = spans - column_m
    result = {}
    for name, inside in (("ends", 0.0), ("middle", zone_m)):
        most = np.zeros((len(spans), len(ENDS)))
        for _, terms in combos:
            if load_combinations.SEISMIC not in terms:
                continue
            load = sum(terms[case] * intensities[case] for case in (load_combinations.DEAD, load_combinations.LIVE, load_combinations.ROOF_LIVE, load_combinations.SNOW)
                       if case in terms)
            step = spans / load.shape[1]
            edges = np.arange(load.shape[1] + 1)[None] * step[:, None] - column_m[:, None] / 2.0
            low, high = np.clip(edges[:, :-1], 0.0, clear[:, None]), np.clip(edges[:, 1:], 0.0, clear[:, None])
            pieces, centre = load * (high - low), (high + low) / 2.0
            reaction = np.stack([(pieces * (clear[:, None] - centre)).sum(axis=1), (pieces * centre).sum(axis=1)], axis=1) / clear[:, None]
            place = np.minimum(inside, clear / 2.0)[:, None]
            near = np.stack([(load * np.clip(np.minimum(high, place) - low, 0.0, None)).sum(axis=1),
                             (load * np.clip(high - np.maximum(low, clear[:, None] - place), 0.0, None)).sum(axis=1)], axis=1)
            most = np.maximum(most, reaction - near)
        result[name] = most
    return result


def beam_shear(faces: dict, gravity: dict, section: dict, materials: dict, clear_m: float, effective: float) -> dict:
    sway = sway_shear_n(faces, section, materials, clear_m)
    concrete = rc_sections.concrete_shear_n(section["width_mm"], effective, materials["concrete_strength_mpa"])
    limit = rc_sections.shear_steel_limit_n(section["width_mm"], effective, materials["concrete_strength_mpa"])
    least = rc_sections.minimum_stirrups_mm2_per_mm(section["width_mm"], materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"])
    result = {"sway_shear_n": sway}
    for zone, steady in gravity.items():
        total = sway + max(steady)
        carried = 0.0 if zone == "ends" and sway >= total / 2.0 else concrete
        steel = max(total / rc_sections.PHI_SHEAR - carried, 0.0)
        result[zone] = {"shear_n": total, "concrete_n": carried, "steel_n": steel, "carries_shear": steel <= limit,
                        "mm2_per_m": max(steel / (materials["stirrup_yield_mpa"] * effective), least) * 1000.0}
    return result


def legs(outer_bars: int, reach_mm: float, diameter: float) -> int:
    from .rc_bars import LEGS, supported_inner_bars

    if outer_bars < 3:
        return LEGS
    return LEGS + supported_inner_bars(reach_mm / (outer_bars - 1) - diameter, outer_bars)


def column_moments(columns: list, section, steel, axial) -> tuple:
    import numpy as np

    strong = column_sections.Section(section.width, section.depth, section.bar_centre, section.bars, section.concrete,
                                     OVERSTRENGTH * section.rebar, nominal=True)
    low, high = (np.asarray(values, dtype=float)[None, :, None] for values in axial)
    steps = np.linspace(0.0, 1.0, AXIAL_STEPS)[:, None, None]
    toward, area = np.array([0.0, pi / 2])[None, None, :], np.asarray(steel, dtype=float)[None, :, None]
    pull = -strong.rebar * area
    force = np.clip(low + steps * (high - low), pull * (1 - 1e-6), None)
    force, toward, area = np.broadcast_arrays(force, toward, area)
    strength, angle, axis = strong.moment_strength(force, toward, area)
    pick = strength.argmax(axis=0)[None]
    most, force, angle, axis = (np.take_along_axis(values, pick, axis=0)[0] for values in (strength, force, angle, axis))
    scale, worst = section.gross * section.concrete, 0.0
    for place in np.ndindex(most.shape):
        parts = column_sections.polygon_strength(strong, float(angle[place]), float(axis[place]), float(area[0][place]))
        worst = max(worst, abs(parts[0] - force[place]) / scale,
                    abs(parts[1 + place[1]] - most[place]) / (scale * max(section.width, section.depth)))
    return most / 1000.0, float(worst)


def joint_moments(columns: list, beams: list, rows: list, block: dict) -> list:
    from .joint_moments import joints

    below, met = joints(columns, beams)["below"], [{axis: [] for axis in AXES} for _ in columns]
    for index, beam in enumerate(beams):
        for end, name in enumerate(ENDS):
            faces = rows[index]["faces"][name] if rows[index] else None
            met[int(below[index, end])][beam["direction"]].append(None if faces is None else {
                face: beam_moment_nm(faces[face], block["section"], block["inputs"]) for face in (TOP, BOTTOM)})
    result = []
    for entry in met:
        row = {}
        for axis, ends in entry.items():
            if None in ends:
                row[axis] = None
            elif len(ends) == 2:
                row[axis] = max(ends[0][TOP] + ends[1][BOTTOM], ends[0][BOTTOM] + ends[1][TOP])
            else:
                row[axis] = max(max(values.values()) for values in ends)
        result.append(row)
    return result


def column_shears(columns: list, most, beam_sums: list, clear: list, design: dict) -> list:
    found = {(column["story"], column["x_m"], column["y_m"]): index for index, column in enumerate(columns)}
    stories, rows = list(dict.fromkeys(column["story"] for column in columns)), []
    for index, column in enumerate(columns):
        level, row = stories.index(column["story"]), {}
        under = found[stories[level - 1], column["x_m"], column["y_m"]] if level else None
        for k, axis in enumerate(AXES):
            own = float(most[index][k])
            top = own if beam_sums[index][axis] is None else min(own, beam_sums[index][axis])
            bottom = own if under is None or beam_sums[under][axis] is None else min(own, beam_sums[under][axis])
            capacity = (top + bottom) / clear[level]
            analysed = design["columns"][index]["shear"][axis]["shear_n"]
            row[axis] = {"moment_nm": own, "capacity_shear_n": capacity, "shear_n": max(capacity, analysed)}
        rows.append(row)
    return rows


def core(size: float, cover: float, tie: float) -> tuple:
    return size - 2.0 * cover - tie, size - 2.0 * cover


def confinement_mm2_per_m(section, cover: float, tie: float, axis: str, materials: dict) -> float:
    sizes = {"x": section.width, "y": section.depth}
    across = core(sizes[AXES[1 - AXES.index(axis)]], cover, tie)[0]
    inner = core(section.width, cover, tie)[1] * core(section.depth, cover, tie)[1]
    ratio = materials["concrete_strength_mpa"] / materials["stirrup_yield_mpa"]
    return max(CORE_FACTORS[0] * (section.gross / inner - 1.0), CORE_FACTORS[1]) * across * ratio * 1000.0


def leg_layout(clear: float, diameter: float, bars: int) -> tuple:
    from .rc_bars import supported_inner_bars

    pitch, inner = clear + diameter, supported_inner_bars(clear, bars)
    apart = pitch if inner >= bars - 2 else 2.0 * pitch
    if apart > LEG_DISTANCE_MM:
        inner, apart = bars - 2, pitch
    return inner, apart


def spacing_x_mm(apart: float) -> float:
    rules = SPACING_X
    return min(max(rules["base_mm"] + (rules["width_mm"] - apart) / 3.0, rules["least_mm"]), rules["most_mm"])


def column_ties(shears: dict, low: float, geometry: dict, section, materials: dict, rules: dict, bars: int, depths: dict) -> dict:
    from . import rc_bars

    concrete, tie = materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"]
    diameter, band, area = geometry["diameter_mm"], geometry["tie_diameter_mm"], rc_bars.BARS[geometry["tie"]][1]
    sizes = {"x": section.width, "y": section.depth}
    held = {axis: leg_layout(geometry["clear_spacing_mm"][other], diameter, bars) for axis, other in zip(AXES, reversed(AXES), strict=True)}
    legs_of = {axis: rc_bars.LEGS + held[axis][0] for axis in AXES}
    apart = max(held[axis][1] for axis in AXES)
    root, stress = rc_sections.shear_root_mpa(concrete), low / section.gross
    factor = max(1.0 + stress / (rc_columns.COMPRESSION_SHEAR if stress >= 0 else rc_columns.TENSION_SHEAR), 0.0)
    ends, between, fine, needs = [], [], True, {}
    for axis in AXES:
        width = sizes[AXES[1 - AXES.index(axis)]]
        concrete_n = factor * root * width * depths[axis] / 6.0
        carried = {"ends": 0.0 if low <= LOW_AXIAL_SHARE * section.gross * concrete else concrete_n, "middle": concrete_n}
        needs[axis] = {"confinement_mm2_per_m": confinement_mm2_per_m(section, geometry["cover_mm"], band, axis, materials)}
        for zone, limits in (("ends", ends), ("middle", between)):
            steel = max(shears[axis]["shear_n"] / rc_sections.PHI_SHEAR - carried[zone], 0.0)
            fine = fine and steel <= rc_sections.shear_steel_limit_n(width, depths[axis], concrete)
            required = max(steel / (tie * depths[axis]), rc_sections.minimum_stirrups_mm2_per_mm(width, concrete, tie)) * 1000.0
            needs[axis][f"shear_{zone}_mm2_per_m"] = required
            limits.append((rc_bars.SPACING_STRENGTH, legs_of[axis] * area * 1000.0 / required))
            limits.append((rc_bars.SPACING_LIMIT, min(depths[axis] / 2.0, rc_sections.SPACING_LIMIT_MM)))
        ends.append((rc_bars.SPACING_CORE, legs_of[axis] * area * 1000.0 / needs[axis]["confinement_mm2_per_m"]))
    between += [(rc_bars.SPACING_MAIN, HOOP_BAR_DIAMETERS * diameter), (rc_bars.SPACING_LIMIT, BETWEEN_LIMIT_MM),
                (rc_bars.SPACING_TIE, rules["spacing_tie_diameters"] * band),
                (rc_bars.SPACING_WIDTH, max(rules["spacing_limit_mm"], rules["never_below_mm"]))]
    ends += between[-4:] + [(rc_bars.SPACING_WIDTH, HOOP_WIDTH_SHARE * min(section.width, section.depth)),
                            (rc_bars.SPACING_LEGS, spacing_x_mm(apart))]
    zone = rc_bars.spaced(ends)
    return {"legs": legs_of, "ends": zone, "middle": rc_bars.spaced(between), "joint": dict(zone), "leg_distance_mm": apart,
            "carries_shear": fine, "legs_close": apart <= LEG_DISTANCE_MM * (1 + TIE_RELATIVE), "needs": needs}


def limits(model: dict, block: dict, beams: list, section) -> list:
    beam, materials = block["section"], block["inputs"]
    width, depth, effective = beam["width_mm"], beam["depth_mm"], beam["effective_depth_mm"]
    clear = min(rc_beams.clear_span_m(entry, model) for entry in beams) * 1000.0
    sides = [model["column_depth_y_m"] * 1000.0 if entry["direction"] == "x" else model["column_width_x_m"] * 1000.0 for entry in beams]
    small, large = sorted((section.width, section.depth))
    rows = [("concrete_strength_mpa", "4.1.4 (1)", materials["concrete_strength_mpa"], LEAST_CONCRETE_MPA, True),
            ("clear_span_by_depth", "4.4.1 (2)", clear / effective, SPAN_DEPTHS, True),
            ("beam_width_by_depth", "4.4.1 (2)", width / depth, WIDTH_SHARE, True),
            ("beam_width_mm", "4.4.1 (2)", width, LEAST_WIDTH_MM, True),
            ("beam_width_by_column", "4.4.1 (2)", width, min(sides) + 2.0 * OVERHANG_DEPTHS * depth, False),
            ("column_width_mm", "4.5.1 (2)", small, LEAST_COLUMN_MM, True),
            ("column_width_by_depth", "4.5.1 (2)", small / large, COLUMN_SHARE, True)]
    return [{"name": name, "clause": clause, "value": value, "limit": limit, "at_least": least,
             "adequate": bool(value >= limit * (1 - TIE_RELATIVE) if least else value <= limit * (1 + TIE_RELATIVE))}
            for name, clause, value, limit, least in rows]
