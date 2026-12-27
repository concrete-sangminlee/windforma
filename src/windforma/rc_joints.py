"""Shear, hoops, hooks and column-to-beam strength of the concrete beam-column joints of a frame, by KDS 14 20 and KDS 41 17 00."""

import csv
from io import StringIO
from math import pi

from . import column_sections, joint_moments, rc_beams, rc_columns, rc_sections
from .member_forces import TIE_RELATIVE, first_largest


KEY = "joint_design"
CHECK = "joint_design_strength"
ERROR = "joint_design_strength_relative"
FILE = "joint-design.csv"
STRENGTH_LIMIT = 1e-6
AXES = rc_columns.AXES
BUILDING_CODE = "KDS 41 17 00"
OVERSTRENGTH = 1.25
MIDSPAN_SHARE = 0.25
CONFINED_SHARE = 0.75
SHEAR_MULTIPLES = {"four_faces": 1.7, "three_or_two_opposite_faces": 1.25, "other": 1.0}
BARS_MM = {name: size[0] for name, size in rc_sections.BARS.items()}
BEND_RADIUS = ((25.4, 3.0), (34.9, 4.0))
SPECIAL_HOOK_FACTOR = 1.0 / 5.4
STRONGER, SPECIAL_AXIAL_SHARE = 6.0 / 5.0, 0.1
HOOK_FACTOR, HOOK_DIAMETERS, HOOK_LEAST_MM = 0.24, 8.0, 150.0
COMPRESSION_FACTOR, COMPRESSION_SHARE, COMPRESSION_LEAST_MM = 0.25, 0.043, 200.0
COLUMN_BAR_ALLOWANCE_MM = 20.0
THROUGH_DEPTHS = {"ordinary_yield": 20.0, "higher_yield": 25.0}
AXIAL_STEPS = 33
BISECTIONS = 120
NEAR_ROOF_SHARES = {1: 0.0, 2: 0.5}
THIN_COVER_MM = 70.0
HOOK_TIE_DIAMETERS = 3.0
NO_BEAM_STEEL, SWAYS_TOO_FAR, NO_COLUMN_HEIGHT = "no_beam_steel", "sways_too_far", "no_column_height"
PLACED_DEPTH = "effective_depth_mm"


def concrete_force_per_mm(section: dict, materials: dict) -> float:
    concrete = materials["concrete_strength_mpa"]
    return rc_sections.stress_block(concrete)["eta"] * 0.85 * concrete * section["width_mm"]


def bar_force_moment(steel: float, section: dict, materials: dict, stress: float) -> tuple:
    force = steel * stress
    compressed = force / concrete_force_per_mm(section, materials)
    return force, force * (section["effective_depth_mm"] - compressed / 2.0) / 1000.0


def block_depth(force: float, section: dict, materials: dict) -> float:
    concrete = materials["concrete_strength_mpa"]
    block = rc_sections.stress_block(concrete)
    low, high = 0.0, section["effective_depth_mm"] / block["beta_1"]
    while rc_sections.block_force_per_mm(section["width_mm"], concrete, block) * high < force:
        high *= 2.0
    for _ in range(BISECTIONS):
        middle = (low + high) / 2.0
        if rc_sections.block_force_per_mm(section["width_mm"], concrete, block) * middle > force:
            high = middle
        else:
            low = middle
    return block["beta_1"] * (low + high) / 2.0


def by_face(section: dict) -> dict:
    return section if rc_beams.TOP in section else dict.fromkeys(rc_beams.FACES, section)


def shear_from_equilibrium(pulls: list, section: dict, materials: dict, height_mm: float, share: float) -> float:
    sections, loads = by_face(section), []
    for (force, face), sense in zip(pulls, (1.0, -1.0)):
        half, effective = sections[face]["depth_mm"] / 2.0, sections[face]["effective_depth_mm"]
        up = 1.0 if face == rc_beams.TOP else -1.0
        loads.append((up * (effective - half), sense * force, up > 0))
        loads.append((-up * (half - block_depth(force, sections[face], materials) / 2.0), -sense * force, up < 0))
    support = share * sum(level * force for level, force, _ in loads) / height_mm
    return abs(sum(force for _, force, upper in loads if upper) - support)


def confined_faces(model: dict, directions: dict) -> dict:
    widths = {"x": model["column_depth_y_m"], "y": model["column_width_x_m"]}
    covered = {axis: count if model["beam_width_m"] >= CONFINED_SHARE * widths[axis] * (1 - TIE_RELATIVE) else 0
               for axis, count in directions.items()}
    total = sum(covered.values())
    key = "four_faces" if total == 4 else "three_or_two_opposite_faces" if total == 3 or 2 in covered.values() else "other"
    return {"faces": total, "multiple": SHEAR_MULTIPLES[key]}


def joint_section(model: dict, axis: str) -> dict:
    sizes = {"x": model["column_width_x_m"] * 1000.0, "y": model["column_depth_y_m"] * 1000.0}
    depth, width = sizes[axis], sizes[AXES[1 - AXES.index(axis)]]
    return {"depth_mm": depth, "width_mm": min(model["beam_width_m"] * 1000.0 + depth, width), "column_width_mm": width}


def hook_lengths(diameter: float, materials: dict, rules=None) -> tuple:
    root, rebar = rc_sections.shear_root_mpa(materials["concrete_strength_mpa"]), materials["rebar_yield_mpa"]
    hook = max((SPECIAL_HOOK_FACTOR if rules == rc_beams.SPECIAL else HOOK_FACTOR) * diameter * rebar / root, HOOK_DIAMETERS * diameter, HOOK_LEAST_MM)
    straight = max(COMPRESSION_FACTOR * diameter * rebar / root, COMPRESSION_SHARE * diameter * rebar, COMPRESSION_LEAST_MM)
    bend = next(multiple for largest, multiple in BEND_RADIUS if diameter <= largest) * diameter
    return hook, straight + bend + diameter


def hooks(shape: dict, beam_width: float, materials: dict, rules) -> dict:
    depth, width = shape["depth_mm"], shape["column_width_mm"]
    space = depth - materials["bar_centre_mm"] - COLUMN_BAR_ALLOWANCE_MM
    fits, needed = None, None
    for name, diameter in BARS_MM.items():
        hook, straight = hook_lengths(diameter, materials, rules)
        length = max(hook, straight) if rules else hook
        if length > space:
            break
        fits, needed = name, length
    cover = materials["bar_centre_mm"] - (BARS_MM[fits] / 2.0 if fits else 0.0)
    thin = cover < THIN_COVER_MM and (width - beam_width) / 2.0 + cover < THIN_COVER_MM
    ordinary = materials["rebar_yield_mpa"] <= rc_sections.ORDINARY_YIELD_MPA
    ratio = THROUGH_DEPTHS["ordinary_yield" if ordinary else "higher_yield"]
    through = [name for name, diameter in BARS_MM.items() if diameter * ratio <= depth]
    return {"available_mm": space, "largest_bar": fits, "length_mm": needed, "through_bar": through[-1] if through else None,
            "through_depths": ratio, "roof_ties_mm": HOOK_TIE_DIAMETERS * BARS_MM[fits] if fits and thin else None}


def least_column_strength(section, low, high, steel):
    import numpy as np

    first, last = (np.repeat(np.asarray(values, dtype=float)[:, None], 2, axis=1) for values in (low, high))
    steps = np.linspace(0.0, 1.0, AXIAL_STEPS)[:, None, None]
    toward, area = np.array([0.0, pi / 2])[None, None, :], np.asarray(steel, dtype=float)[None, :, None]
    for _ in range(2):
        forces, directions, steels = np.broadcast_arrays(first + steps * (last - first), toward, area)
        strength, angle, axis = section.moment_strength(forces, directions, steels)
        pick = strength.argmin(axis=0)[None]
        before, after = np.maximum(pick - 1, 0), np.minimum(pick + 1, AXIAL_STEPS - 1)
        first, last = (np.take_along_axis(forces, place, axis=0)[0] for place in (before, after))
    least, force, angle, axis = (np.take_along_axis(values, pick, axis=0)[0] for values in (strength, forces, angle, axis))
    scale, worst = section.gross * section.concrete, 0.0
    for place in np.ndindex(least.shape):
        parts = column_sections.polygon_strength(section, float(angle[place]), float(axis[place]), float(steel[place[0]]))
        worst = max(worst, abs(parts[0] - force[place]) / scale,
                    abs(parts[1 + place[1]] - least[place]) / (scale * max(section.width, section.depth)))
    return least / 1000.0, float(worst)


def beam_steel(rows: list, ends: list) -> dict:
    result = {}
    for face in rc_beams.FACES:
        areas = []
        for index, end in ends:
            flexure = rows[index]["flexure"]
            areas.append(flexure[rc_beams.ENDS[end]][face]["steel_mm2"])
            if face == rc_beams.BOTTOM:
                middle = flexure["midspan"][face]["steel_mm2"]
                areas.append(None if middle is None else MIDSPAN_SHARE * middle)
        result[face] = None if None in areas else float(max(areas))
    return result


def beam_sections(rows: list, ends: list, section: dict) -> dict:
    result = {}
    for face in rc_beams.FACES:
        entries = [rows[index]["flexure"][rc_beams.ENDS[end]][face] for index, end in ends]
        depths = [entry[PLACED_DEPTH] for entry in entries if entry.get(PLACED_DEPTH) is not None]
        result[face] = {**section, "effective_depth_mm": min(depths)} if depths else section
    return result


def senses(beams: int) -> list:
    return [(rc_beams.TOP, rc_beams.BOTTOM)] if beams == 2 else [(rc_beams.TOP,), (rc_beams.BOTTOM,)]


def shear_check(steel: dict, count: int, height_m: float, share: float, section: dict, materials: dict, stress: float) -> tuple:
    best, worst, sections = None, 0.0, by_face(section)
    for faces in senses(count):
        parts = [bar_force_moment(steel[face], sections[face], materials, stress) for face in faces]
        force, moment = (sum(values) for values in zip(*parts, strict=True))
        carried = share * moment / height_m
        shear = force - carried
        if force:
            pulls = [(part[0], face) for part, face in zip(parts, faces, strict=True)]
            worst = max(worst, abs(shear_from_equilibrium(pulls, section, materials, height_m * 1000.0, share) - shear) / force)
        if best is None or shear > best["shear_n"]:
            best = {"bar_force_n": force, "beam_moment_nm": moment, "column_shear_n": carried, "shear_n": shear}
    return best, worst


def face_strength(steel: float, section: dict, materials: dict, pressed=None) -> float:
    force, per_mm = steel * materials["rebar_yield_mpa"], concrete_force_per_mm(section, materials)
    effective, cover = section["effective_depth_mm"], materials["bar_centre_mm"]
    if pressed is None:
        pressed = max(force - per_mm * cover, 0.0)
    block = force - pressed
    return rc_sections.PHI_TENSION * (block * (effective - block / per_mm / 2.0) + pressed * (effective - cover))


def searched_strength(steel: float, section: dict, materials: dict) -> float:
    low, high = 0.0, steel * materials["rebar_yield_mpa"]
    for _ in range(BISECTIONS):
        left, right = low + (high - low) / 3.0, high - (high - low) / 3.0
        if face_strength(steel, section, materials, left) < face_strength(steel, section, materials, right):
            low = left
        else:
            high = right
    return face_strength(steel, section, materials, (low + high) / 2.0)


def beam_strengths(steel: dict, count: int, section: dict, materials: dict) -> tuple:
    sections = by_face(section)
    values = {face: face_strength(area, sections[face], materials) for face, area in steel.items()}
    worst = max((abs(searched_strength(area, sections[face], materials) / values[face] - 1.0) for face, area in steel.items() if area),
                default=0.0)
    return max(sum(values[face] for face in faces) for faces in senses(count)) / 1000.0, worst


def largest_of(rows: list, places: list, value, smallest: bool = False):
    found = [(index, axis, value(rows[index][axis])) for index in places for axis in AXES]
    found = [row for row in found if row[2] is not None]
    if not found:
        return None
    index, axis, number = found[int(first_largest([-row[2] if smallest else row[2] for row in found])[0])]
    return {"value": number, "member": index, "direction": axis}


def hoop_rules(model: dict, materials: dict, rules) -> dict:
    least = min(model["column_width_x_m"], model["column_depth_y_m"]) * 1000.0
    concrete, tie = materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"]
    spacing = rc_columns.HOOP_SPACING if rules else rc_columns.TIE_SPACING
    block = {"code": rc_sections.SHEAR_CODE, "clause": "4.10 (2)", "spacing_code": "KDS 41 20 00", "spacing_clause": "4.3.2 (1)",
             "mm2_per_m": {axis: rc_sections.minimum_stirrups_mm2_per_mm(joint_section(model, axis)["column_width_mm"], concrete, tie)
                           * 1000.0 for axis in AXES},
             "spacing_limit_mm": rc_columns.hoop_limit_mm(least) if rules else
             max(spacing["width_share"] * least, spacing["never_below_mm"]),
             "spacing_bar_diameters": spacing["bar_diameters"], "spacing_tie_diameters": spacing["tie_diameters"],
             "never_below_mm": None if rules else spacing["never_below_mm"]}
    if rules:
        block["weak_column_rule"] = {"code": BUILDING_CODE, "clause": "9.5.1 (2)", "spacing_limit_mm": least / 2.0}
    return block


def story_rows(columns: list, rows: list) -> list:
    result = []
    for story in dict.fromkeys(column["story"] for column in columns):
        places = [index for index, column in enumerate(columns) if column["story"] == story]
        entry = {"id": story, "utilization": largest_of(rows, places, lambda part: part["utilization"]),
                 "spare_steel_mm2": largest_of(rows, places, lambda part: part["spare_steel_mm2"], smallest=True),
                 "inadequate": sum(1 for index in places if not rows[index]["adequate"] and rows[index]["not_checked"] is None),
                 "not_checked": sum(1 for index in places if rows[index]["not_checked"])}
        if "strength_ratio" in rows[places[0]][AXES[0]]:
            entry["strength_ratio"] = largest_of(rows, places, lambda part: part["strength_ratio"], smallest=True)
            entry["weaker_columns"] = sum(1 for index in places
                                          if any(rows[index][axis]["columns_stronger"] is False for axis in AXES))
        result.append(entry)
    return result


def column_strengths(columns: list, model: dict, materials: dict, column_block: dict, axial) -> tuple:
    import numpy as np

    section = column_sections.Section(model["column_width_x_m"] * 1000.0, model["column_depth_y_m"] * 1000.0,
                                      materials["bar_centre_mm"], column_block["inputs"]["bars_per_face"],
                                      materials["concrete_strength_mpa"], materials["rebar_yield_mpa"])
    low, high = (np.asarray(values, dtype=float) for values in axial)
    steel = np.array([row["flexure"]["steel_mm2"] or 0.0 for row in column_block["columns"]])
    known = np.array([row["flexure"]["adequate"] and row["stable"] for row in column_block["columns"]])
    known &= (high <= section.axial_limit(steel) * (1 + TIE_RELATIVE)) & (
        low >= -rc_sections.PHI_TENSION * section.rebar * steel * (1 + TIE_RELATIVE))
    least, worst = np.full((len(columns), len(AXES)), np.nan), 0.0
    if known.any():
        least[known], worst = least_column_strength(section, low[known], high[known], steel[known])
    return [[None if np.isnan(value) else float(value) for value in row] for row in least], worst


def strength_asked(rules, axial: list, model: dict, materials: dict) -> float:
    gross = model["column_width_x_m"] * model["column_depth_y_m"] * 1e6
    pressed = max(float(value) for value in axial) > SPECIAL_AXIAL_SHARE * gross * materials["concrete_strength_mpa"]
    return STRONGER if rules == rc_beams.SPECIAL and pressed else 1.0


def design(columns: list, beams: list, model: dict, beam_block: dict, heights: list, column_block=None, axial=None,
           shaken=None) -> dict:
    materials, section, heights = beam_block["inputs"], beam_block["section"], [float(height) for height in heights]
    rules = beam_block[rc_beams.RULES_KEY]["system"] if rc_beams.RULES_KEY in beam_block else None
    stress = (OVERSTRENGTH if rules else 1.0) * materials["rebar_yield_mpa"]
    layout = joint_moments.joints(columns, beams)
    stories, root = layout["stories"], rc_sections.shear_root_mpa(materials["concrete_strength_mpa"])
    meeting = [{axis: [] for axis in AXES} for _ in columns]
    for index, beam in enumerate(beams):
        for end in range(2):
            meeting[int(layout["below"][index, end])][beam["direction"]].append((index, end))
    compared = rules is not None and column_block is not None
    least, worst = column_strengths(columns, model, materials, column_block, axial) if compared else (None, 0.0)
    beyond = {stories.index(name) for name in beam_block.get(rc_beams.JOINTS_KEY, {}).get("beyond_limit", ())}
    found = {(column["story"], column["x_m"], column["y_m"]): index for index, column in enumerate(columns)}
    rows = []
    for index, column in enumerate(columns):
        level = stories.index(column["story"])
        upper = found[(stories[level + 1], column["x_m"], column["y_m"])] if level + 1 < len(stories) else None
        around = heights[level:level + 2]
        faces = confined_faces(model, {axis: len(ends) for axis, ends in meeting[index].items()})
        steels = {axis: beam_steel(beam_block["beams"], meeting[index][axis]) for axis in AXES}
        reason = (NO_COLUMN_HEIGHT if min(around) <= model["beam_depth_m"] else SWAYS_TOO_FAR if beyond & {level, level + 1} else
                  NO_BEAM_STEEL if any(None in steel.values() for steel in steels.values()) else None)
        row = {"roof": upper is None, "height_m": sum(around) / 2.0 if upper is not None else around[0], "not_checked": reason,
               "confined_faces": faces["faces"], "strength_multiple": faces["multiple"]}
        for k, axis in enumerate(AXES):
            shape, count, steel = joint_section(model, axis), len(meeting[index][axis]), steels[axis]
            placed = beam_sections(beam_block["beams"], meeting[index][axis], section)
            strength = rc_sections.PHI_SHEAR * faces["multiple"] * root * shape["width_mm"] * shape["depth_mm"]
            share = 0.0 if upper is None else NEAR_ROOF_SHARES[count] if level + 2 == len(stories) else 1.0
            part = {"beams": count, "top_steel_mm2": steel[rc_beams.TOP], "bottom_steel_mm2": steel[rc_beams.BOTTOM],
                    "bar_force_n": None, "beam_moment_nm": None, "column_shear_share": share, "column_shear_n": None,
                    "shear_n": None, "strength_n": strength, "utilization": None, "spare_steel_mm2": None, "adequate": False}
            if reason is None:
                result, error = shear_check(steel, count, row["height_m"], share, placed, materials, stress)
                worst, used = max(worst, error), result["shear_n"] / strength
                part.update({**result, "utilization": used, "spare_steel_mm2": max(strength - result["shear_n"], 0.0) / stress,
                             "adequate": used <= 1.0 + TIE_RELATIVE})
            if compared:
                held = [least[place][k] for place in (index, upper) if place is not None]
                part.update({"columns_nm": None, "beams_nm": None, "strength_ratio": None, "columns_stronger": None,
                             "spare_beam_steel_mm2": None})
                if reason is None and None not in held:
                    beam_sum, error = beam_strengths(steel, count, placed, materials)
                    worst, column_sum = max(worst, error), sum(held)
                    slope = rc_sections.PHI_TENSION * materials["rebar_yield_mpa"] * section["effective_depth_mm"] / 1000.0
                    asked = strength_asked(rules, [axial[1][place] for place in (index, upper) if place is not None], model, materials)
                    part.update({"columns_nm": column_sum, "beams_nm": beam_sum,
                                 "columns_stronger": bool(column_sum >= asked * beam_sum if asked > 1 else column_sum > beam_sum),
                                 "strength_ratio": column_sum / beam_sum if beam_sum else None,
                                 "spare_beam_steel_mm2": max(column_sum / asked - beam_sum, 0.0) / slope,
                                 **({"asked_ratio": asked} if rules == rc_beams.SPECIAL else {})})
                    if asked > 1 and not part["columns_stronger"]:
                        part["adequate"] = False
            row[axis] = part
        rows.append({**row, "adequate": all(row[axis]["adequate"] for axis in AXES)})
    beam_width = section["width_mm"]
    hooked = {axis: hooks(joint_section(model, axis), beam_width, materials, rules) for axis in AXES}
    skipped = [row["not_checked"] for row in rows]
    counts = {"joints": len(rows), "inadequate": sum(1 for row in rows if not row["adequate"] and row["not_checked"] is None),
              **{key: skipped.count(key) for key in (NO_BEAM_STEEL, SWAYS_TOO_FAR, NO_COLUMN_HEIGHT)}}
    if compared:
        counts["weaker_columns"] = sum(1 for row in rows if any(row[axis]["columns_stronger"] is False for axis in AXES))
        counts["not_compared"] = sum(1 for row in rows if any(row[axis]["columns_stronger"] is None for axis in AXES))
    return {
        "code": rc_sections.CODE, "strength_code": rc_beams.SEISMIC_CODE, "strength_clause": "4.6.3", "system": rules,
        "bar_stress_mpa": stress, "overstrength": OVERSTRENGTH if rules else 1.0, "midspan_share": MIDSPAN_SHARE,
        "inputs": dict(materials), "sections": {axis: joint_section(model, axis) for axis in AXES}, "shear_root_mpa": root,
        "strength_multiples": SHEAR_MULTIPLES, "strength_relative": worst,
        "directions_shaken": None if shaken is None else list(shaken),
        "beam_wider_than_column": {axis: beam_width > joint_section(model, axis)["column_width_mm"] for axis in AXES},
        "adequate": all(row["adequate"] for row in rows) and all(hook["largest_bar"] for hook in hooked.values()),
        "counts": counts, "joints": rows, "stories": story_rows(columns, rows), "hoops": hoop_rules(model, materials, rules),
        "hooks": hooked,
    }


def design_csv(columns: list, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    compared = "weaker_columns" in block["counts"]
    writer.writerow(("story_id", "x_m", "y_m", "direction", "beams_meeting", "top_steel_mm2", "bottom_steel_mm2", "bar_stress_mpa",
                     "bar_force_n", "beam_moment_nm", "story_height_m", "column_shear_share", "column_shear_n", "joint_shear_n",
                     "confined_faces", "strength_multiple", "joint_width_mm", "joint_depth_mm", "design_strength_n", "utilization",
                     "spare_steel_mm2", "adequate", "not_checked", "hoops_mm2_per_m",
                     *(("column_strength_nm", "beam_strength_nm", "strength_ratio", "columns_stronger", "spare_beam_steel_mm2")
                       if compared else ())))

    def shown(value):
        return "" if value is None else value

    answer = {True: "yes", False: "no", None: ""}
    for column, row in zip(columns, block["joints"], strict=True):
        for axis in AXES:
            part, shape = row[axis], block["sections"][axis]
            writer.writerow((column["story"], column["x_m"], column["y_m"], axis, part["beams"], shown(part["top_steel_mm2"]),
                             shown(part["bottom_steel_mm2"]), block["bar_stress_mpa"], shown(part["bar_force_n"]),
                             shown(part["beam_moment_nm"]), row["height_m"], part["column_shear_share"], shown(part["column_shear_n"]),
                             shown(part["shear_n"]), row["confined_faces"], row["strength_multiple"], shape["width_mm"], shape["depth_mm"],
                             part["strength_n"], shown(part["utilization"]), shown(part["spare_steel_mm2"]),
                             "yes" if part["adequate"] else "no", shown(row["not_checked"]), block["hoops"]["mm2_per_m"][axis],
                             *((shown(part["columns_nm"]), shown(part["beams_nm"]), shown(part["strength_ratio"]),
                                answer[part["columns_stronger"]], shown(part["spare_beam_steel_mm2"])) if compared else ())))
    return buffer.getvalue()


def add_to(report: dict, block: dict) -> None:
    report["errors"][ERROR] = block["strength_relative"]
    report["checks"][CHECK] = block["strength_relative"] <= STRENGTH_LIMIT
    report["verified"] = all(report["checks"].values())
    report["tolerances"] = {**report["tolerances"], ERROR: STRENGTH_LIMIT}
    report[KEY] = block
