"""Required reinforcement of the rectangular concrete columns of a frame under its load combinations, by KDS 14 20."""

import csv
from io import StringIO
from math import isfinite, pi, tan

from . import column_sections, load_combinations, member_forces, rc_beams, rc_sections
from .load_combinations import ALTERNATE, ARRANGED, DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, SEISMIC, SNOW, WIND
from .member_forces import COLUMN_FORCES, first_largest


KEY = "column_design"
CHECK = "column_design_strength"
ERROR = "column_design_strength_relative"
FILE = "column-design.csv"
STRENGTH_LIMIT = 1e-6
AXES = ("x", "y")
ENDS = ("bottom", "top")
AXIAL = COLUMN_FORCES.index("axial_n")
MOMENTS = [[COLUMN_FORCES.index(f"moment_{bent}_{end}_nm") for bent in ("y", "x")] for end in ENDS]
SHEARS = [COLUMN_FORCES.index(f"shear_{axis}_n") for axis in AXES]
MINIMUM, STRENGTH, AXIAL_LIMIT, TIES, NONE = "minimum", "strength", "axial_limit", "minimum", "none"
CANDIDATES = 4
SLENDER_LIMIT = 22.0
SPECIAL_STEEL_RATIO = 0.06
SWAY_LIMIT = 0.05
RADIUS_SHARE = 0.3
CRACKED_COLUMN, CRACKED_BEAM = 0.7, 0.35
BASE_RESTRAINT = 1.0
SECOND_ORDER_LIMIT = 1.4
STIFFNESS_SHARE = 0.4
BUCKLING_SHARE = 0.75
LEAST_ECCENTRICITY_M = (0.015, 0.03)
UNSTABLE = 1e6
SWAY_PATTERN = "story_mass_times_height"
LENGTH_FACTOR_STEPS = 80
NEEDS_MATERIALS = ("A column design uses the materials of the beam design: give the concrete strength, the yield strengths and the "
                   "distance to the bar centre as well")
COMPRESSION_SHEAR, TENSION_SHEAR = 14.0, 3.5
TIE_SPACING = {"bar_diameters": 16.0, "tie_diameters": 48.0, "width_share": 0.5, "never_below_mm": 200.0}
HOOP_SPACING = {"bar_diameters": 8.0, "tie_diameters": 24.0, "width_share": 0.5, "limit_mm": 300.0}
HOOP_ZONE = {"clear_length_share": 1.0 / 6.0, "least_mm": 450.0}


def effective_length_factor(bottom: float, top: float) -> float:
    if bottom + top <= 0:
        return 1.0
    low, high = 1e-9, pi - 1e-9
    for _ in range(LENGTH_FACTOR_STEPS):
        middle = (low + high) / 2
        if bottom * top * middle**2 - 36.0 - 6.0 * (bottom + top) * middle / tan(middle) > 0:
            high = middle
        else:
            low = middle
    return max(pi / ((low + high) / 2), 1.0)


def inertias(model: dict) -> dict:
    width, depth = model["column_width_x_m"], model["column_depth_y_m"]
    return {"x": depth * width**3 / 12, "y": width * depth**3 / 12,
            "beam": model["beam_width_m"] * model["beam_depth_m"]**3 / 12}


def sway_factors(frame) -> list:
    values, levels = inertias(frame.model), len(frame.zs)
    lines = {"x": frame.xs, "y": frame.ys}

    def restraint(level, place, axis):
        if level == 0:
            return BASE_RESTRAINT
        columns = sum(CRACKED_COLUMN * values[axis] / frame.heights[k] for k in (level - 1, level) if k < levels)
        line = lines[axis]
        spans = [line[k + 1] - line[k] for k in (place - 1, place) if 0 <= k < len(line) - 1]
        return columns / sum(CRACKED_BEAM * values["beam"] / span for span in spans)

    found = {}
    rows = []
    for _, level, i, j in frame.columns:
        row = []
        for axis, place in zip(AXES, (i, j), strict=True):
            key = (level, axis, place)
            if key not in found:
                found[key] = effective_length_factor(restraint(level - 1, place, axis), restraint(level, place, axis))
            row.append(found[key])
        rows.append(row)
    return rows


def sway_flexibility(ops, frame, concrete: float) -> list:
    import numpy as np

    from .frame_analysis import section_properties

    stories = [{"id": name, "node_xyz_m": (0.0, 0.0, height)} for name, height in zip(frame.ids, frame.zs, strict=True)]
    masses = dict(zip(frame.ids, frame.masses, strict=True))
    model = {**frame.model, "youngs_modulus_pa": rc_sections.elastic_modulus_mpa(concrete) * 1e6, "mass_kg_by_story": masses}
    cracked = type(frame)(model, stories)
    cracked.sections = section_properties(model)
    for kind, share in (("column", CRACKED_COLUMN), ("beam", CRACKED_BEAM)):
        cracked.sections[kind] = {key: value * share if key.startswith("inertia") else value
                                  for key, value in cracked.sections[kind].items()}
    pushes = np.array(frame.masses) * np.array(frame.zs)
    pushes = pushes / pushes.sum()
    shear = np.cumsum(pushes[::-1])[::-1]
    result = np.zeros((len(frame.zs), len(AXES)))
    try:
        for column, _ in enumerate(AXES):
            ops.wipe()
            cracked.build(ops)
            ops.timeSeries("Linear", 1)
            ops.pattern("Plain", 1, 1)
            for tag, push in zip(cracked.masters, pushes, strict=True):
                force = [0.0] * 6
                force[column] = float(push)
                ops.load(tag, *force)
            ops.integrator("LoadControl", 1.0)
            ops.analysis("Static")
            if ops.analyze(1) != 0:
                raise ValueError("OpenSees could not solve the cracked frame under its sway loads")
            moved = np.array([ops.nodeDisp(tag, column + 1) for tag in cracked.masters])
            result[:, column] = np.diff(moved, prepend=0.0) / shear / np.array(frame.heights)
    finally:
        ops.wipe()
    return result.tolist()


def stability(ops, frame, concrete: float) -> dict:
    return state_of(frame, sway_flexibility(ops, frame, concrete))


def state_of(frame, flexibility: list) -> dict:
    return {"flexibility": flexibility, "length_factors": sway_factors(frame),
            "stories": [level - 1 for _, level, _, _ in frame.columns], "heights_m": list(frame.heights)}


def with_full_axial(values, full):
    result = values.copy()
    result[:, AXIAL] = full[:, AXIAL]
    return result


def live_sums(cases: dict, terms: dict, size) -> list:
    known = [case for case in (LIVE, ROOF_LIVE, SNOW) if case in terms and cases[case].any()]

    def sums(values):
        added = [(size, False)]
        for value, partial in values:
            added = [(part + extra, seen or marked) for part, seen in added for extra, marked in ((size, False), (value, partial))]
        return added

    result = [value for value, _ in sums([(terms[case] * cases[case], False) for case in known])]
    names = dict.fromkeys(name.split(ARRANGED)[1] for name in cases if ARRANGED in name)
    for name in names:
        if ALTERNATE not in name:
            continue
        for full_axial in (False, True):
            values = []
            for case in known:
                placed = cases.get(f"{case}{ARRANGED}{name}")
                value = cases[case] if placed is None else with_full_axial(placed, cases[case]) if full_axial else placed
                values.append((terms[case] * value, placed is not None))
            result += [value for value, partial in sums(values) if partial]
    return result


def cases_of(cases: dict, combos: list, lateral_sets, multiple: float = 1.0) -> dict:
    import numpy as np

    names, steady, sustained, lateral, signs, directions = [], [], [], [], [], []
    size = np.zeros_like(cases[DEAD])
    dead = [cases[key] for key in (DEAD, DEAD_STAGED) if key in cases]
    for name, terms in combos:
        added = live_sums(cases, terms, size)
        if SEISMIC in terms:
            pushes = [(terms[SEISMIC] * multiple * values, label, sign) for label, values in lateral_sets for sign in (1.0, -1.0)]
        elif WIND in terms:
            pushes = [(terms[WIND] * cases[WIND], None, 0.0), (size, None, 0.0)]
        else:
            pushes = [(size, None, 0.0)]
        for weight in dead:
            for extra in added:
                for push, label, sign in pushes:
                    names.append(name)
                    steady.append(terms[DEAD] * weight + extra)
                    sustained.append(terms[DEAD] * weight)
                    lateral.append(push)
                    signs.append(sign)
                    directions.append(label)
    return {"names": names, "directions": directions, "steady": np.array(steady), "sustained": np.array(sustained),
            "lateral": np.array(lateral), "sign": np.array(signs)}


def combined_with(steady, lateral, sign):
    import numpy as np

    sign = sign.reshape(-1, *(1,) * (steady.ndim - 1))
    return np.where(sign == 0, np.abs(steady + lateral), np.abs(steady) + np.abs(lateral))


def compression(table: dict):
    import numpy as np

    sign = table["sign"][:, None]
    pushed = table["lateral"][:, :, AXIAL]
    return -(table["steady"][:, :, AXIAL] + np.where(sign == 0, pushed, sign * np.abs(pushed)))


def axial_range(cases: dict, combos: list, lateral_sets) -> tuple:
    pressed = compression(cases_of(cases, [(name, terms) for name, terms in combos if SEISMIC in terms], lateral_sets))
    return pressed.min(axis=0), pressed.max(axis=0)


def sway_state(table: dict, frame_state: dict, model: dict) -> dict:
    import numpy as np

    stories = np.array(frame_state["stories"])
    widths = np.array([model["column_width_x_m"], model["column_depth_y_m"]])
    clear = np.array(frame_state["heights_m"])[stories] - model["beam_depth_m"]
    weight = np.zeros((len(table["steady"]), len(frame_state["heights_m"])))
    np.add.at(weight.T, stories, -table["steady"][:, :, AXIAL].T)
    index = np.maximum(weight[:, :, None], 0.0) * np.array(frame_state["flexibility"])[None]
    index = index[:, stories]
    sway = index > SWAY_LIMIT
    factor = np.where(sway, np.array(frame_state["length_factors"])[None], 1.0)
    ratio = factor * clear[None, :, None] / (RADIUS_SHARE * widths)
    slender = ratio > SLENDER_LIMIT * (1 + member_forces.TIE_RELATIVE)
    swayed = np.where(slender & sway, 1.0 / np.maximum(1.0 - index, 1.0 / UNSTABLE), 1.0)
    return {"index": index, "sway": sway, "length_factor": factor, "ratio": ratio, "slender": slender, "sway_factor": swayed,
            "clear": clear, "widths": widths}


def magnified(table: dict, axial, frame_state: dict, model: dict, concrete: float) -> dict:
    import numpy as np

    state = sway_state(table, frame_state, model)
    index, slender, swayed, clear, widths = (state.pop(key) for key in ("index", "slender", "sway_factor", "clear", "widths"))
    values = inertias(model)
    steady = np.stack([table["steady"][:, :, pick] for pick in MOMENTS], axis=2)
    lateral = np.stack([table["lateral"][:, :, pick] for pick in MOMENTS], axis=2)
    first = combined_with(steady, lateral, table["sign"])
    pressed = np.maximum(axial, 0.0)
    lasting = np.clip(-table["sustained"][:, :, AXIAL] / np.maximum(pressed, 1e-9), 0.0, 1.0)
    rigidity = STIFFNESS_SHARE * rc_sections.elastic_modulus_mpa(concrete) * 1e6 * np.array([values["x"], values["y"]])
    buckling = pi**2 * rigidity / (1.0 + lasting[:, :, None]) / clear[None, :, None]**2
    curved = 1.0 / np.maximum(1.0 - pressed[:, :, None] / (BUCKLING_SHARE * buckling), 1.0 / UNSTABLE)
    curved = np.where(slender, np.maximum(curved, 1.0), 1.0)
    ends = combined_with(steady, swayed[:, :, None] * lateral, table["sign"])
    largest = np.where(slender[:, :, None], ends.max(axis=2, keepdims=True), ends)
    least = pressed[:, :, None] * (LEAST_ECCENTRICITY_M[0] + LEAST_ECCENTRICITY_M[1] * widths)
    raised = np.where(slender[:, :, None], np.maximum(largest, least[:, :, None]), largest)
    design = [curved[:, :, None] * largest]
    if slender.any():
        design = [curved[:, :, None] * np.stack((raised[..., 0], largest[..., 1]), axis=-1),
                  curved[:, :, None] * np.stack((largest[..., 0], raised[..., 1]), axis=-1)]
    return {"first": first, "design": np.stack(design), "index": index, **state, "slender": slender,
            "sway_factor": swayed, "curvature_factor": curved, "magnification": swayed * curved,
            "stable": ((swayed * curved <= SECOND_ORDER_LIMIT * (1 + member_forces.TIE_RELATIVE)) & (index < 1.0)).all(axis=-1)}


def flexure_rows(section, table: dict, axial, moments: dict) -> tuple:
    import numpy as np

    design = moments["design"] * 1000.0
    variants, count, columns, ends = design.shape[:4]
    pressed = np.broadcast_to(axial[None, :, :, None], design.shape[:4])
    size, direction = np.hypot(design[..., 0], design[..., 1]), np.arctan2(design[..., 1], design[..., 0])
    rank = section.quick_rank(pressed.ravel(), size.ravel(), direction.ravel()).reshape(design.shape[:4])
    ranked = rank.transpose(2, 0, 1, 3).reshape(columns, -1)
    choice = []
    for row in ranked:
        left = row.copy()
        picked = []
        for _ in range(min(CANDIDATES, len(row))):
            best = int(first_largest(left)[0])
            picked.append(best)
            left[best] = -np.inf
            left[left >= row[best] - member_forces.TIE_RELATIVE * abs(row[best])] = -np.inf
            if not np.isfinite(left).any():
                break
        choice.append(picked)
    owners = np.array([column for column, picked in enumerate(choice) for _ in picked])
    variant, case, end = np.unravel_index(np.array([entry for picked in choice for entry in picked]), (variants, count, ends))
    force, moment = pressed[variant, case, owners, end], size[variant, case, owners, end]
    toward = direction[variant, case, owners, end]
    found = section.required_steel(force, moment, toward)
    steel = found["steel"]
    strength, angle, axis = section.moment_strength(force, toward, steel)
    floor = column_sections.MOMENT_FLOOR_RELATIVE * section.gross * max(section.width, section.depth)
    used = np.maximum(np.where(moment <= floor, 0.0, moment / np.maximum(strength, floor)), force / section.axial_limit(steel))
    score = np.where(found["adequate"], np.where(found["minimum"], used - 2.0, steel / section.gross), 2.0 + used)
    rows, worst, start = [], 0.0, 0
    for column, picked in enumerate(choice):
        pick = start + int(first_largest(score[start:start + len(picked)])[0])
        start += len(picked)
        where = (variant[pick], case[pick], column, end[pick])
        adequate = bool(found["adequate"][pick])
        entry = {"location": ENDS[where[3]], "combination": table["names"][where[1]], "earthquake": table["directions"][where[1]],
                 "axial_n": float(force[pick]),
                 **{f"moment_along_{axis_name}_nm": float(moments["first"][where[1], column, where[3], k])
                    for k, axis_name in enumerate(AXES)},
                 **{f"design_moment_along_{axis_name}_nm": float(design[where][k]) / 1000.0 for k, axis_name in enumerate(AXES)},
                 "governed_by": (MINIMUM if found["minimum"][pick] else AXIAL_LIMIT if found["axial"][pick] else STRENGTH)
                 if adequate else None,
                 "steel_mm2": float(steel[pick]) if adequate else None,
                 "steel_ratio": float(steel[pick]) / section.gross if adequate else None,
                 "utilization": float(used[pick]) if adequate else None, "neutral_axis_mm": None, "neutral_axis_angle_deg": None,
                 "net_tensile_strain": None, "reduction_factor": None, "adequate": adequate}
        if adequate and moment[pick] > floor:
            state = section.state(angle[pick], axis[pick])
            entry.update({"neutral_axis_mm": float(axis[pick]), "neutral_axis_angle_deg": float(angle[pick]) * 180.0 / pi,
                          "net_tensile_strain": float(state[3]), "reduction_factor": float(state[2])})
            level, across, along = column_sections.polygon_strength(section, float(angle[pick]), float(axis[pick]), float(steel[pick]))
            scale = section.gross * section.concrete
            reach = float(strength[pick]) / float(moment[pick])
            worst = max(worst, abs(level - float(force[pick])) / scale, *(
                abs(value - float(asked) * reach) / (scale * max(section.width, section.depth))
                for value, asked in zip((across, along), design[where], strict=True)))
            if entry["governed_by"] == STRENGTH:
                worst = max(worst, abs(reach - 1.0))
        rows.append((entry, where[1]))
    return rows, worst


def effective_depth(size: float, bar_centre: float, bars: int) -> float:
    layers = [bar_centre + (size - 2 * bar_centre) * step / (bars - 1) for step in range(bars)]
    counts = [bars if step in (0, bars - 1) else 2 for step in range(bars)]
    far = [(place, count) for place, count in zip(layers, counts, strict=True) if place > size / 2 * (1 + 1e-12)]
    return sum(place * count for place, count in far) / sum(count for _, count in far)


def shear_rows(section, table: dict, axial, materials: dict, multiples) -> list:
    import numpy as np

    concrete, tie = materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"]
    sizes = (section.width, section.depth)
    root = rc_sections.shear_root_mpa(concrete)
    rows = [{} for _ in range(axial.shape[1])]
    for k, axis in enumerate(AXES):
        width, effective = sizes[1 - k], effective_depth(sizes[k], section.bar_centre, section.bars)
        forces = combined_with(table["steady"][:, :, SHEARS[k]], table["lateral"][:, :, SHEARS[k]], table["sign"])
        stress = axial / section.gross
        carried = np.maximum(1.0 + stress / np.where(stress >= 0, COMPRESSION_SHEAR, TENSION_SHEAR), 0.0) * root * width * effective / 6.0
        steel = np.maximum(forces / rc_sections.PHI_SHEAR - carried, 0.0)
        least = rc_sections.minimum_stirrups_mm2_per_mm(width, concrete, tie)
        needed = steel / (tie * effective)
        asked = forces > 0.5 * rc_sections.PHI_SHEAR * carried
        ties = np.where(asked, np.maximum(needed, least), 0.0)
        margin = forces / rc_sections.PHI_SHEAR - carried
        for column, row in enumerate(rows):
            top = ties[:, column].max()
            places = np.flatnonzero(ties[:, column] >= top * (1 - member_forces.TIE_RELATIVE))
            case = int(places[int(first_largest(margin[places, column])[0])])
            entry = {"shear_n": float(forces[case, column]), "axial_n": float(axial[case, column]),
                     "combination": table["names"][case], "earthquake": table["directions"][case],
                     "concrete_n": float(carried[case, column]), "steel_n": float(steel[case, column]),
                     "ties_mm2_per_m": float(top) * 1000.0,
                     "governed_by": NONE if top == 0 else STRENGTH if needed[case, column] > least else TIES,
                     "spacing_limit_mm": None,
                     "adequate": bool(steel[case, column] <= rc_sections.shear_steel_limit_n(width, effective, concrete))}
            if top:
                spacing = min(effective / 2.0, rc_sections.SPACING_LIMIT_MM)
                entry["spacing_limit_mm"] = spacing / 2.0 if steel[case, column] > root / 3.0 * width * effective else spacing
            if multiples is not None:
                entry["seismic_multiple"] = multiples[table["names"][case]]
            row[axis] = entry
    return rows


def hoop_limit_mm(least_width_mm: float) -> float:
    return min(HOOP_SPACING["width_share"] * least_width_mm, HOOP_SPACING["limit_mm"])


def special_rules(least: float, zone: float) -> dict:
    from . import rc_special

    return {"code": rc_beams.SEISMIC_CODE, "system": rc_beams.SPECIAL, "shear_clause": "4.5.5", "seismic_shear_multiple": 1.0,
            "hoop_clause": "4.5.4 (2)", "hoop_spacing_limit_mm": rc_special.HOOP_WIDTH_SHARE * least,
            "hoop_spacing_bar_diameters": rc_special.HOOP_BAR_DIAMETERS, "hoop_spacing_tie_diameters": TIE_SPACING["tie_diameters"],
            "hoop_zone_length_mm": zone}


def tie_rules(section, clear_lengths, rules) -> dict:
    least = min(section.width, section.depth)
    block = {"code": "KDS 41 20 00", "clause": "4.3.1", "spacing_bar_diameters": TIE_SPACING["bar_diameters"],
             "spacing_tie_diameters": TIE_SPACING["tie_diameters"], "spacing_limit_mm": TIE_SPACING["width_share"] * least,
             "never_below_mm": TIE_SPACING["never_below_mm"]}
    if rules == rc_beams.SPECIAL:
        block["frame_rules"] = special_rules(least, max(HOOP_ZONE["clear_length_share"] * max(clear_lengths) * 1000.0, section.width,
                                                        section.depth, HOOP_ZONE["least_mm"]))
    elif rules is not None:
        block["frame_rules"] = {
            "code": rc_beams.SEISMIC_CODE, "system": rules, "shear_clause": "4.3.3 (3)", "seismic_shear_multiple": rc_beams.SHEAR_MULTIPLE,
            "hoop_clause": "4.3.5 (2)", "hoop_spacing_limit_mm": hoop_limit_mm(least),
            "hoop_spacing_bar_diameters": HOOP_SPACING["bar_diameters"], "hoop_spacing_tie_diameters": HOOP_SPACING["tie_diameters"],
            "hoop_zone_length_mm": max(HOOP_ZONE["clear_length_share"] * max(clear_lengths) * 1000.0, section.width, section.depth,
                                       HOOP_ZONE["least_mm"])}
    return block


def largest_of(rows: list, places: list, value):
    found = [(index, axis, value(rows[index], axis)) for index in places for axis in AXES]
    found = [row for row in found if row[2] is not None]
    if not found:
        return None
    index, axis, entry = found[int(first_largest([row[2]["value"] for row in found])[0])]
    return {**entry, "member": index, "direction": axis}


def story_rows(columns: list, rows: list, moments: dict, heights: list, beam_depth: float) -> list:
    import numpy as np

    result, stories = [], []
    for column in columns:
        if column["story"] not in stories:
            stories.append(column["story"])
    for level, story in enumerate(stories):
        places = [index for index, column in enumerate(columns) if column["story"] == story]
        sized = [(index, rows[index]["flexure"]) for index in places if rows[index]["flexure"]["adequate"]]
        steel = None
        if sized:
            top = max(entry["steel_mm2"] for _, entry in sized)
            tied = [(index, entry) for index, entry in sized if entry["steel_mm2"] >= top * (1 - member_forces.TIE_RELATIVE)]
            index, entry = tied[int(first_largest([entry["utilization"] for _, entry in tied])[0])]
            steel = {"value": entry["steel_mm2"], "ratio": entry["steel_ratio"], "member": index, "location": entry["location"],
                     "combination": entry["combination"], "governed_by": entry["governed_by"], "utilization": entry["utilization"]}
        ties = largest_of(rows, places, lambda row, axis: {"value": row["shear"][axis]["ties_mm2_per_m"],
                                                           "combination": row["shear"][axis]["combination"],
                                                           "governed_by": row["shear"][axis]["governed_by"]})
        result.append({
            "id": story, "steel_mm2": steel, "ties_mm2_per_m": ties, "clear_length_m": heights[level] - beam_depth,
            "inadequate": sum(1 for index in places if not rows[index]["adequate"]),
            **{name: {axis: float(np.max(moments[key][:, places, k])) for k, axis in enumerate(AXES)}
               for name, key in (("stability_index", "index"), ("slenderness", "ratio"), ("sway_factor", "sway_factor"),
                                 ("curvature_factor", "curvature_factor"), ("magnification", "magnification"))},
            "sway": {axis: bool(moments["sway"][:, places, k].any()) for k, axis in enumerate(AXES)},
            "slender": {axis: bool(moments["slender"][:, places, k].any()) for k, axis in enumerate(AXES)}})
    return result


def read_inputs(model: dict, materials, bars):
    if materials is None:
        raise ValueError(NEEDS_MATERIALS)
    bars = column_sections.read_bars(bars)
    if min(model["column_width_x_m"], model["column_depth_y_m"]) * 1000.0 / 2 <= materials["bar_centre_mm"]:
        raise ValueError("The distance from the face to the bar centre must be below half the smaller column width")
    if model["beam_depth_m"] >= min(model.get("story_heights_m", [float("inf")])):
        raise ValueError("The columns have no clear length: the beams are as deep as a story")
    return bars


def design(columns: list, model: dict, materials: dict, bars: int, cases: dict, combos: list, frame_state: dict, lateral_sets=(),
           rules=None) -> dict:
    import numpy as np

    concrete, rebar = materials["concrete_strength_mpa"], materials["rebar_yield_mpa"]
    section = column_sections.Section(model["column_width_x_m"] * 1000.0, model["column_depth_y_m"] * 1000.0,
                                      materials["bar_centre_mm"], bars, concrete, rebar,
                                      most_ratio=SPECIAL_STEEL_RATIO if rules == rc_beams.SPECIAL else column_sections.STEEL_RATIO[1])
    lateral_sets = [(label, np.abs(np.asarray(values, dtype=float))) for label, values in lateral_sets]
    clear = [height - model["beam_depth_m"] for height in frame_state["heights_m"]]
    if min(clear) <= 0:
        raise ValueError("The columns have no clear length: the beams are as deep as a story")
    table = cases_of(cases, combos, lateral_sets)
    axial = compression(table)
    moments = magnified(table, axial, frame_state, model, concrete)
    bending, worst = flexure_rows(section, table, axial, moments)
    sheared, multiples = table, None
    if rules is not None:
        sheared = cases_of(cases, combos, lateral_sets, rc_beams.SHEAR_MULTIPLES[rules])
        multiples = {name: rc_beams.SHEAR_MULTIPLES[rules] if SEISMIC in terms else 1.0 for name, terms in combos}
    shears = shear_rows(section, sheared, compression(sheared), materials, multiples)
    stable = moments["stable"].all(axis=0)
    rows = []
    for column, ((entry, case), shear) in enumerate(zip(bending, shears, strict=True)):
        slenderness = {axis: {"length_factor": float(moments["length_factor"][case, column, k]),
                              "ratio": float(moments["ratio"][case, column, k]), "slender": bool(moments["slender"][case, column, k]),
                              "sway_factor": float(moments["sway_factor"][case, column, k]),
                              "curvature_factor": float(moments["curvature_factor"][case, column, k])}
                       for k, axis in enumerate(AXES)}
        rows.append({"flexure": entry, "slenderness": slenderness, "stable": bool(stable[column]), "shear": shear,
                     "adequate": entry["adequate"] and bool(stable[column]) and all(part["adequate"] for part in shear.values())})
    least, most = (ratio * section.gross for ratio in section.ratios)
    if not isfinite(worst):
        raise ValueError("The strength of a column could not be found")
    return {
        "code": rc_sections.CODE, "flexure": rc_sections.FLEXURE_CODE, "shear": rc_sections.SHEAR_CODE, "inputs": {
            **materials, "bars_per_face": bars},
        "section": {"width_x_mm": section.width, "depth_y_mm": section.depth, "gross_mm2": section.gross, "bars": section.count,
                    "effective_depth_mm": {axis: effective_depth(size, section.bar_centre, bars)
                                           for axis, size in zip(AXES, (section.width, section.depth), strict=True)}},
        "values": {**section.block, "elastic_modulus_mpa": rc_sections.elastic_modulus_mpa(concrete), "least_steel_mm2": least,
                   "most_steel_mm2": most, "splice_steel_mm2": column_sections.SPLICE_RATIO * section.gross,
                   "axial_limit_least_n": section.axial_limit(least), "axial_limit_most_n": section.axial_limit(most)},
        "slenderness": {"limit": SLENDER_LIMIT, "sway_limit": SWAY_LIMIT, "sway_pattern": SWAY_PATTERN,
                        "column_stiffness_share": CRACKED_COLUMN, "beam_stiffness_share": CRACKED_BEAM,
                        "base_restraint": BASE_RESTRAINT, "second_order_limit": SECOND_ORDER_LIMIT},
        "combinations": [name for name, _ in combos], "strength_relative": worst, "adequate": all(row["adequate"] for row in rows),
        "counts": {"columns": len(rows), "flexure_inadequate": sum(1 for row in rows if not row["flexure"]["adequate"]),
                   "shear_inadequate": sum(1 for row in rows if not all(part["adequate"] for part in row["shear"].values())),
                   "unstable": sum(1 for row in rows if not row["stable"]),
                   "slender": int(moments["slender"].any(axis=(0, 2)).sum()),
                   "above_splice_ratio": sum(1 for row in rows if row["flexure"]["adequate"]
                                             and row["flexure"]["steel_ratio"] > column_sections.SPLICE_RATIO)},
        "columns": rows, "stories": story_rows(columns, rows, moments, frame_state["heights_m"], model["beam_depth_m"]),
        "ties": tie_rules(section, clear, rules),
    }


def design_csv(columns: list, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("story_id", "x_m", "y_m", "check", "direction", "location", "combination", "earthquake_direction",
                     "earthquake_multiple", "axial_compression_n", "moment_along_x_nm", "moment_along_y_nm",
                     "design_moment_along_x_nm", "design_moment_along_y_nm", "shear_n", "governed_by", "required", "required_unit",
                     "steel_ratio", "utilization", "net_tensile_strain", "reduction_factor", "effective_length_factor_x",
                     "effective_length_factor_y", "slenderness_x", "slenderness_y", "sway_factor_x", "sway_factor_y",
                     "curvature_factor_x", "curvature_factor_y", "concrete_shear_n", "tie_spacing_limit_mm", "stable", "adequate"))

    def shown(value):
        return "" if value is None else value

    for column, row in zip(columns, block["columns"], strict=True):
        place, entry = (column["story"], column["x_m"], column["y_m"]), row["flexure"]
        slender = [row["slenderness"][axis][key] for key in ("length_factor", "ratio", "sway_factor", "curvature_factor")
                   for axis in AXES]
        writer.writerow((*place, "axial_and_bending", "", entry["location"], entry["combination"], shown(entry["earthquake"]), "",
                         entry["axial_n"], *(entry[f"{kind}_along_{axis}_nm"] for kind in ("moment", "design_moment") for axis in AXES),
                         "", shown(entry["governed_by"]), shown(entry["steel_mm2"]), "mm²", shown(entry["steel_ratio"]),
                         shown(entry["utilization"]), shown(entry["net_tensile_strain"]), shown(entry["reduction_factor"]), *slender,
                         "", "", "yes" if row["stable"] else "no", "yes" if entry["adequate"] else "no"))
        for axis in AXES:
            part = row["shear"][axis]
            writer.writerow((*place, "shear", axis, "", part["combination"], shown(part["earthquake"]),
                             part.get("seismic_multiple", ""), part["axial_n"], "", "", "", "", part["shear_n"], part["governed_by"],
                             part["ties_mm2_per_m"], "mm²/m", "", "", "", rc_sections.PHI_SHEAR, *[""] * 8, part["concrete_n"],
                             shown(part["spacing_limit_mm"]), "", "yes" if part["adequate"] else "no"))
    return buffer.getvalue()


def add_to(report: dict, block: dict) -> None:
    report["errors"][ERROR] = block["strength_relative"]
    report["checks"][CHECK] = block["strength_relative"] <= STRENGTH_LIMIT
    report["verified"] = all(report["checks"].values())
    report["tolerances"] = {**report["tolerances"], ERROR: STRENGTH_LIMIT}
    report[KEY] = block
