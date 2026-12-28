"""Bars placed in the rectangular concrete beams and columns of a frame, by KDS 14 20 50, KDS 14 20 52 and KDS 14 20 20."""

import csv
from io import StringIO
from math import ceil, floor

from . import column_sections, joint_moments, rc_beams, rc_columns, rc_joints, rc_sections, rc_special
from .member_forces import TIE_RELATIVE, first_largest, member_place
from .rc_beams import BOTTOM, ENDS, FACES, LOCATIONS, TOP
from .rc_columns import AXES
from .rc_sections import BARS


KEY = "bar_layout"
CHECK = "bar_layout_strength"
ERROR = "bar_layout_strength_relative"
BEAM_FILE, COLUMN_FILE = "beam-bars.csv", "column-bars.csv"
STRENGTH_LIMIT = 1e-6
DETAIL_CODE, ANCHORAGE_CODE = "KDS 14 20 50", "KDS 14 20 52"
INPUTS = ("beam_bar", "column_bar", "tie_bar")
MAIN_SIZES = ("D16", "D19", "D22", "D25", "D29", "D32", "D35")
TIE_SIZES = ("D10", "D13", "D16")
COVER_MM, COVER_REDUCTION_MM, COVER_REDUCTION_FROM_MPA = 40.0, 10.0, 40.0
AGGREGATE_MM, AGGREGATE_SHARE = 25.0, 0.75
BEAM_CLEAR_MM, LAYER_CLEAR_MM = 25.0, 25.0
COLUMN_CLEAR_MM, COLUMN_CLEAR_DIAMETERS = 40.0, 1.5
CRACK_FACTOR, CRACK_STRESS_SHARE = 280.0, 2.0 / 3.0
CRACK_SPACING = (375.0, 2.5, 300.0)
LEAST_BARS, LAYERS, LEGS = 2, 2, 2
CONTINUOUS_TOP_SHARE, CONTINUOUS_BOTTOM_SHARE = 1.0 / 6.0, 0.25
SPACING_STEP_MM, LEAST_SPACING_MM = 25.0, 100.0
LARGE_BAR_MM, LARGE_BAR_TIE = 34.9, "D13"
SUPPORT_CLEAR_MM = 150.0
WEAK_COLUMN_LEGS = 3
DEVELOPMENT = {"factor": 0.9, "top_factor": 1.3, "top_depth_mm": 300.0, "small_bar_mm": 19.1, "small_factor": 0.8,
               "confinement_limit": 2.5, "least_mm": 300.0, "class_b": 1.3, "basic_factor": 0.6, "other_factor": 1.5,
               "wide_spacing_diameters": 2.0}
SKIN_DEPTH_MM = 900.0
ZONES, COLUMN_ZONES = ("ends", "middle"), ("ends", "middle", "joint")
COMPRESSION_LAP = {"root_factor": 1.4, "root_less": 52.0, "ordinary_factor": 0.072, "higher_factor": 0.13, "higher_less": 24.0,
                   "least_mm": 300.0, "weak_concrete_mpa": 21.0, "weak_concrete_factor": 4.0 / 3.0}
HIGH_YIELD_MPA = 550.0
BISECTIONS = 120
SECANT_STEPS = 200
ROUNDS = 400
CUT_ROUNDS = 60
STRENGTH, CORNERS, CRACK = "strength", "two_corner_bars", "crack_spacing"
CONTINUOUS, QUARTER, RUN_ON = "continuous_top_bars", "quarter_of_midspan", "midspan_bars_run_on"
THROUGH, DEPTH = "bars_through_the_joint", "second_layer_depth"
SPAN_MOMENT, NOT_CUT = "moment_beside_midspan", "no_place_to_end"
DOES_NOT_FIT, TOO_FAR_APART, TOO_MUCH_STEEL, TOO_WEAK = "does_not_fit", "too_far_apart", "too_much_steel", "too_weak"
SMALLEST_IN_ONE_LAYER, FEWEST_SECOND_LAYERS, ENTERED = "smallest_in_one_layer", "fewest_second_layers", "entered"
SMALLEST_THAT_COVERS, LARGEST_THAT_FITS = "smallest_that_covers_the_required_steel", "largest_that_fits"
SPACING_STRENGTH, SPACING_LIMIT, SPACING_MAIN, SPACING_TIE = "strength", "spacing_limit", "main_bar_diameters", "tie_diameters"
SPACING_CORE, SPACING_LEGS, LEAST_STEEL = "confinement", "leg_distance", "least_steel"
SPACING_WIDTH, SPACING_NOMINAL, SPACING_WEAK, SPACING_AREA = "member_width", "nominal", "weaker_than_beams", "least_area"


def read_inputs(values, materials, column_bars) -> dict:
    choices = read_choices(values)
    if materials is None and any(choices.values()):
        raise ValueError("Bar sizes belong to a beam design: give the concrete strength, the yield strengths and the distance to "
                         "the bar centre as well")
    if column_bars is None and choices["column_bar"]:
        raise ValueError("The size of the column bars belongs to a column design: give the main bars along each column face as well")
    return choices


def read_choices(values) -> dict:
    if values is None:
        return dict.fromkeys(INPUTS)
    if not isinstance(values, dict) or set(values) - set(INPUTS):
        raise ValueError("The bar sizes are those of the beam bars, the column bars and the stirrups and ties")
    result = dict.fromkeys(INPUTS)
    for key, allowed in zip(INPUTS, (MAIN_SIZES, MAIN_SIZES, TIE_SIZES), strict=True):
        value = values.get(key)
        if value is None:
            continue
        if value not in allowed:
            raise ValueError(f"Choose the size of the {key.replace('_', ' ')}s from: {', '.join(allowed)}")
        result[key] = value
    return result


def least_cover_mm(concrete: float) -> float:
    return COVER_MM - (COVER_REDUCTION_MM if concrete >= COVER_REDUCTION_FROM_MPA else 0.0)


def bend_radius_mm(diameter: float) -> float:
    return next(multiple for largest, multiple in rc_joints.BEND_RADIUS if diameter <= largest) * diameter


def edge_mm(centre: float, diameter: float, tie: float) -> float:
    return centre - diameter / 2.0 + max(diameter / 2.0, bend_radius_mm(tie))


def clear_least_mm(diameter: float, column: bool) -> float:
    least = max(COLUMN_CLEAR_MM, COLUMN_CLEAR_DIAMETERS * diameter) if column else max(BEAM_CLEAR_MM, diameter)
    return max(least, AGGREGATE_MM / AGGREGATE_SHARE)


def crack_spacing_mm(surface: float, rebar: float) -> float:
    ratio = CRACK_FACTOR / (CRACK_STRESS_SHARE * rebar)
    return min(CRACK_SPACING[0] * ratio - CRACK_SPACING[1] * surface, CRACK_SPACING[2] * ratio)


def pulls(layers: list, axis: float, block: dict, rebar: float) -> list:
    strain = block["ultimate_strain"] / axis
    return [(depth, area * min(max(strain * (depth - axis) * rc_sections.STEEL_MODULUS_MPA, 0.0), rebar)) for depth, area in layers]


def layered_strength(layers: list, width: float, concrete: float, rebar: float) -> dict:
    block, limits = rc_sections.stress_block(concrete), rc_sections.strain_limits(rebar)
    per_mm = rc_sections.block_force_per_mm(width, concrete, block)
    deepest = max(depth for depth, _ in layers)
    low, high = 0.0, deepest
    for _ in range(BISECTIONS):
        middle = (low + high) / 2.0
        if per_mm * middle > sum(force for _, force in pulls(layers, middle, block, rebar)):
            high = middle
        else:
            low = middle
    axis = (low + high) / 2.0
    strain = block["ultimate_strain"] * (deepest - axis) / axis
    factor = rc_sections.reduction_factor(strain, limits)
    nominal = sum(force * (depth - block["beta_1"] * axis / 2.0) for depth, force in pulls(layers, axis, block, rebar))
    return {"nominal_nmm": nominal, "strength_nmm": factor * nominal, "net_tensile_strain": strain, "reduction_factor": factor,
            "neutral_axis_mm": axis}


def checked_strength(layers: list, width: float, concrete: float, rebar: float) -> float:
    block, limits = rc_sections.stress_block(concrete), rc_sections.strain_limits(rebar)
    stress = block["eta"] * 0.85 * concrete * width
    deepest = max(depth for depth, _ in layers)

    def spare(axis):
        return stress * block["beta_1"] * axis - sum(force for _, force in pulls(layers, axis, block, rebar))

    low, high = deepest * 1e-9, deepest
    below, above = spare(low), spare(high)
    for _ in range(SECANT_STEPS):
        trial = high - above * (high - low) / (above - below)
        value = spare(trial)
        if value > 0:
            high, above, below = trial, value, below / 2.0
        else:
            low, below, above = trial, value, above / 2.0
        if high - low <= 1e-13 * deepest:
            break
    axis = (low + high) / 2.0
    forces = pulls(layers, axis, block, rebar)
    total = sum(force for _, force in forces)
    centroid = sum(depth * force for depth, force in forces) / total
    factor = rc_sections.reduction_factor(block["ultimate_strain"] * (deepest - axis) / axis, limits)
    return factor * stress * block["beta_1"] * axis * (centroid - block["beta_1"] * axis / 2.0)


def development(diameter: float, materials: dict, confinement_mm: float, top: bool, clear_mm: float, cover_mm: float,
                tied: bool) -> dict:
    root = rc_sections.shear_root_mpa(materials["concrete_strength_mpa"])
    rules = DEVELOPMENT
    factor = (rules["top_factor"] if top else 1.0) * (rules["small_factor"] if diameter <= rules["small_bar_mm"] else 1.0)
    basic = diameter * materials["rebar_yield_mpa"] / root * factor
    general = rules["factor"] * basic / min(confinement_mm / diameter, rules["confinement_limit"])
    good = cover_mm >= diameter and (clear_mm >= rules["wide_spacing_diameters"] * diameter or (clear_mm >= diameter and tied))
    table = rules["basic_factor"] * basic * (1.0 if good else rules["other_factor"])
    length = min(general, table)
    return {"development_mm": max(length, rules["least_mm"]), "lap_mm": max(rules["class_b"] * length, rules["least_mm"]),
            "method": "general" if general <= table else "table"}


def compression_lap_mm(diameter: float, materials: dict) -> float:
    concrete, rebar, rules = materials["concrete_strength_mpa"], materials["rebar_yield_mpa"], COMPRESSION_LAP
    by_root = (rules["root_factor"] * rebar / rc_sections.shear_root_mpa(concrete) - rules["root_less"]) * diameter
    plain = (rules["ordinary_factor"] * rebar if rebar <= rc_sections.ORDINARY_YIELD_MPA else
             rules["higher_factor"] * rebar - rules["higher_less"]) * diameter
    length = min(by_root, plain) * (rules["weak_concrete_factor"] if concrete < rules["weak_concrete_mpa"] else 1.0)
    return max(length, rules["least_mm"])


def beam_geometry(section: dict, materials: dict, main: str, stirrup: str) -> dict:
    (diameter, area), tie, centre = BARS[main], BARS[stirrup][0], materials["bar_centre_mm"]
    edge = edge_mm(centre, diameter, tie)
    reach, clear = section["width_mm"] - 2.0 * edge, clear_least_mm(diameter, False)
    per_layer = int(floor(reach / (diameter + clear) + TIE_RELATIVE)) + 1 if reach >= 0 else 0
    crack = crack_spacing_mm(centre - diameter / 2.0, materials["rebar_yield_mpa"])
    cover, least = centre - diameter / 2.0 - tie, least_cover_mm(materials["concrete_strength_mpa"])
    return {"bar": main, "diameter_mm": diameter, "area_mm2": area, "stirrup": stirrup, "stirrup_diameter_mm": tie,
            "cover_mm": cover, "least_cover_mm": least, "cover_adequate": cover >= least * (1 - TIE_RELATIVE),
            "edge_mm": edge, "reach_mm": reach, "least_clear_mm": clear, "bars_per_layer": per_layer,
            "layer_pitch_mm": diameter + LAYER_CLEAR_MM, "crack_spacing_limit_mm": crack,
            "crack_bars": int(ceil(reach / crack - TIE_RELATIVE)) + 1 if crack > 0 and reach > 0 else None}


def placed(count: int, geometry: dict, section: dict, materials: dict) -> dict:
    per_layer, area = geometry["bars_per_layer"], geometry["area_mm2"]
    layers = [min(count, per_layer)] + ([count - per_layer] if count > per_layer else [])
    depths = [section["depth_mm"] - materials["bar_centre_mm"] - step * geometry["layer_pitch_mm"] for step in range(len(layers))]
    steel = [(depth, bars * area) for depth, bars in zip(depths, layers, strict=True)]
    concrete, rebar = materials["concrete_strength_mpa"], materials["rebar_yield_mpa"]
    found = layered_strength(steel, section["width_mm"], concrete, rebar)
    again = checked_strength(steel, section["width_mm"], concrete, rebar)
    pitch = geometry["reach_mm"] / (layers[0] - 1) if layers[0] > 1 else None
    return {**found, "layers": layers, "steel_mm2": count * area,
            "effective_depth_mm": sum(depth * bars for depth, bars in zip(depths, layers, strict=True)) / count,
            "centre_spacing_mm": pitch, "clear_spacing_mm": None if pitch is None else pitch - geometry["diameter_mm"],
            "fits": 1 < count <= LAYERS * per_layer and layers[-1] <= per_layer, "error": abs(again / found["strength_nmm"] - 1.0)}


def joint_groups(columns: list, beams: list) -> list:
    below, groups = joint_moments.joints(columns, beams)["below"], {}
    for index, beam in enumerate(beams):
        for end, name in enumerate(ENDS):
            groups.setdefault((int(below[index, end]), beam["direction"]), []).append((index, name))
    return [members for members in groups.values() if len(members) == 2]


def strength_floors(nominal: dict, rules) -> dict:
    at_column, everywhere = (rules["bottom_share_at_joint"], rules["share_anywhere"]) if rules else (0.0, 0.0)
    anywhere = everywhere * max(nominal.values())
    floors = {(location, face): anywhere for location in LOCATIONS for face in FACES}
    for end in ENDS if rules else ():
        floors[end, BOTTOM] = max(anywhere, at_column * nominal[end, TOP])
    return floors


def arrange(block: dict, groups: list, geometry: dict, rules, span=None, more=None) -> tuple:
    section, materials, area = block["section"], block["inputs"], geometry["area_mm2"]
    cap, table = LAYERS * geometry["bars_per_layer"], {}
    limits = rc_sections.strain_limits(materials["rebar_yield_mpa"])
    known = [index for index, row in enumerate(block["beams"])
             if all(row["flexure"][location][face]["steel_mm2"] is not None for location in LOCATIONS for face in FACES)]
    counts, reasons = {}, {}
    special = rules is not None and rules["system"] == rc_beams.SPECIAL
    cracking = rc_sections.cracking_moment_nmm(section["width_mm"], section["depth_mm"], materials["concrete_strength_mpa"])

    def at(count):
        if count not in table:
            table[count] = placed(count, geometry, section, materials)
        return table[count]

    def lift(key, value, reason):
        if value > counts[key]:
            counts[key], reasons[key] = value, reason
            return True
        return False

    def needed(steel):
        return int(ceil(steel / area - TIE_RELATIVE))

    for index in known:
        flexure = block["beams"][index]["flexure"]
        for location in LOCATIONS:
            for face in FACES:
                key, entry = (index, location, face), flexure[location][face]
                counts[key], reasons[key] = LEAST_BARS, CORNERS
                lift(key, needed(entry["steel_mm2"]), STRENGTH)
                if entry["design_moment_nm"] > 0 and geometry["crack_bars"]:
                    lift(key, geometry["crack_bars"], CRACK)
                if special:
                    lift(key, needed(rc_special.least_steel_mm2(section, materials)), LEAST_STEEL)
                    while counts[key] < cap and at(counts[key])["strength_nmm"] < rc_sections.CRACKING_MULTIPLE * cracking:
                        lift(key, counts[key] + 1, LEAST_STEEL)
        lift((index, "midspan", TOP), needed(CONTINUOUS_TOP_SHARE * max(flexure[end][TOP]["steel_mm2"] for end in ENDS)), CONTINUOUS)
        if span is not None:
            largest = float(span["demand_nm"][BOTTOM][index].max()) * 1000.0
            while counts[index, "midspan", BOTTOM] < cap and at(counts[index, "midspan", BOTTOM])["strength_nmm"] < largest * (
                    1 - TIE_RELATIVE):
                lift((index, "midspan", BOTTOM), counts[index, "midspan", BOTTOM] + 1, SPAN_MOMENT)
        for (location, face), count in (more or {}).get(index, {}).items():
            lift((index, location, face), count, NOT_CUT)
        for end in ENDS:
            lift((index, end, BOTTOM), needed(CONTINUOUS_BOTTOM_SHARE * flexure["midspan"][BOTTOM]["steel_mm2"]), QUARTER)
    if cap >= LEAST_BARS:
        for _ in range(ROUNDS):
            moved = False
            for index in known:
                for end in ENDS:
                    moved |= lift((index, end, TOP), counts[index, "midspan", TOP], RUN_ON)
            for members in groups:
                if all(index in counts for index in ((beam, end, TOP) for beam, end in members)):
                    for face in FACES:
                        most = max(counts[beam, end, face] for beam, end in members)
                        for beam, end in members:
                            moved |= lift((beam, end, face), most, THROUGH)
            for key in counts:
                moment = block["beams"][key[0]]["flexure"][key[1]][key[2]]["design_moment_nm"] * 1000.0
                while counts[key] < cap and at(counts[key])["strength_nmm"] < moment * (1 - TIE_RELATIVE):
                    moved = lift(key, counts[key] + 1, DEPTH)
            for index in known if rules else ():
                floors = strength_floors({(end, face): at(counts[index, end, face])["nominal_nmm"] for end in ENDS for face in FACES},
                                         rules)
                for (location, face), floor_nmm in floors.items():
                    key = (index, location, face)
                    names = rc_beams.FLOOR_NAMES[rules["system"]]
                    reason = names[0] if location in ENDS and face == BOTTOM and floor_nmm > floors["midspan", BOTTOM] else names[1]
                    while counts[key] < cap and at(counts[key])["nominal_nmm"] < floor_nmm * (1 - TIE_RELATIVE):
                        moved = lift(key, counts[key] + 1, reason)
            if not moved:
                break
    rows, worst = [], 0.0
    for index, row in enumerate(block["beams"]):
        if index not in known:
            rows.append(None)
            continue
        faces, floors = {}, strength_floors({(end, face): at(counts[index, end, face])["nominal_nmm"] for end in ENDS for face in FACES},
                                            rules)
        for location in LOCATIONS:
            faces[location] = {}
            for face in FACES:
                key, entry = (index, location, face), row["flexure"][location][face]
                found, moment = at(counts[key]), entry["design_moment_nm"]
                strength = found["strength_nmm"] / 1000.0
                pulled = moment > 0
                worst = max(worst, found["error"])
                spaced = not pulled or (found["centre_spacing_mm"] is not None
                                        and found["centre_spacing_mm"] <= geometry["crack_spacing_limit_mm"] * (1 + TIE_RELATIVE))
                fails = [name for name, passed in (
                    (DOES_NOT_FIT, found["fits"]), (TOO_FAR_APART, spaced),
                    (TOO_MUCH_STEEL, (not pulled or found["net_tensile_strain"] >= limits["flexural_minimum"] * (1 - TIE_RELATIVE)) and not (
                        special and found["steel_mm2"] > rc_special.MOST_STEEL_RATIO * section["width_mm"] * found["effective_depth_mm"])),
                    (TOO_WEAK, strength >= moment * (1 - TIE_RELATIVE))) if not passed]
                if TOO_WEAK not in fails and found["nominal_nmm"] < floors[location, face] * (1 - TIE_RELATIVE):
                    fails.append(TOO_WEAK)
                faces[location][face] = {
                    "bars": counts[key], "layers": found["layers"], "steel_mm2": found["steel_mm2"],
                    "effective_depth_mm": found["effective_depth_mm"], "strength_nm": strength,
                    "utilization": moment / strength if pulled else 0.0, "net_tensile_strain": found["net_tensile_strain"],
                    "governed_by": reasons[key], "adequate": not fails, **({"fails": fails} if fails else {})}
        rows.append({"faces": faces})
    return rows, worst


def spaced(limits: list) -> dict:
    name, limit = min(limits, key=lambda item: item[1])
    return {"spacing_mm": floor(limit / SPACING_STEP_MM + TIE_RELATIVE) * SPACING_STEP_MM, "limit_mm": limit, "governed_by": name}


def wide_enough(zones: dict, names=ZONES) -> bool:
    return all(zones[name]["spacing_mm"] >= LEAST_SPACING_MM for name in names)


def beam_stirrups(row: dict, faces: dict, block: dict, geometry: dict, special=None) -> dict:
    section, materials, rules = block["section"], block["inputs"], block.get(rc_beams.RULES_KEY)
    diameter, tie = geometry["diameter_mm"], geometry["stirrup_diameter_mm"]
    effective = {end: min(faces[end][face]["effective_depth_mm"] for face in FACES) for end in ENDS}
    found = [rc_sections.shear_steel(row["shear"][end]["shear_n"], section["width_mm"], effective[end],
                                     materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"]) for end in ENDS]
    required, least = max(part["stirrups_mm2_per_m"] for part in found), min(effective.values())
    half = min(least / 2.0, rc_sections.SPACING_LIMIT_MM)
    limits = [part["spacing_limit_mm"] for part in found if part["spacing_limit_mm"] is not None]
    if special is not None:
        return special_stirrups(faces, block, geometry, special, found, least)
    middle = [(SPACING_LIMIT, min([*limits, half]))] if limits or rules else [(SPACING_NOMINAL, half)]
    if required > 0:
        middle.insert(0, (SPACING_STRENGTH, LEGS * BARS[geometry["stirrup"]][1] * 1000.0 / required))
    middle += [(SPACING_MAIN, rc_columns.TIE_SPACING["bar_diameters"] * diameter),
               (SPACING_TIE, rc_columns.TIE_SPACING["tie_diameters"] * tie), (SPACING_WIDTH, min(section["width_mm"], section["depth_mm"]))]
    ends = middle
    if rules:
        ends = middle + [(SPACING_LIMIT, rc_beams.hoop_spacing_mm({"effective_depth_mm": least})),
                         (SPACING_MAIN, rules["hoop_spacing_bar_diameters"] * diameter),
                         (SPACING_TIE, rules["hoop_spacing_hoop_diameters"] * tie)]
    return {"required_mm2_per_m": required, "carries_shear": all(part["adequate"] for part in found), "ends": spaced(ends),
            "middle": spaced(middle)}


def special_stirrups(faces: dict, block: dict, geometry: dict, special: dict, found: list, least: float) -> dict:
    section, materials, rules = block["section"], block["inputs"], block[rc_beams.RULES_KEY]
    capacity = rc_special.beam_shear(faces, special["gravity_shear_n"], section, materials, special["clear_m"], least)
    outer = max(faces[end][face]["layers"][0] for end in ENDS for face in FACES)
    legs, zones = rc_special.legs(outer, geometry["reach_mm"], geometry["diameter_mm"]), {}
    analysed = max(part["stirrups_mm2_per_m"] for part in found)
    for zone in ZONES:
        required = max(capacity[zone]["mm2_per_m"], analysed)
        limits = [(SPACING_STRENGTH, legs * BARS[geometry["stirrup"]][1] * 1000.0 / required),
                  (SPACING_LIMIT, min(least / 2.0, rc_sections.SPACING_LIMIT_MM)),
                  (SPACING_MAIN, rc_columns.TIE_SPACING["bar_diameters"] * geometry["diameter_mm"])]
        if zone == "ends":
            limits += [(SPACING_LIMIT, rc_beams.hoop_spacing_mm({"effective_depth_mm": least})),
                       (SPACING_MAIN, rules["hoop_spacing_bar_diameters"] * geometry["diameter_mm"]),
                       (SPACING_TIE, rules["hoop_spacing_hoop_diameters"] * geometry["stirrup_diameter_mm"])]
        zones[zone] = spaced(limits)
    return {"required_mm2_per_m": max(capacity["ends"]["mm2_per_m"], analysed),
            "required_middle_mm2_per_m": max(capacity["middle"]["mm2_per_m"], analysed), "legs": legs, "capacity": capacity,
            "carries_shear": all(part["adequate"] for part in found) and all(capacity[zone]["carries_shear"] for zone in ZONES), **zones}


def stirrups_adequate(stirrups: dict) -> bool:
    return stirrups["carries_shear"] and wide_enough(stirrups)


def beam_score(rows: list) -> tuple:
    faces = [face for row in rows if row is not None for sides in row["faces"].values() for face in sides.values()]
    return (sum(1 for face in faces if not face["adequate"]), sum(1 for face in faces if len(face["layers"]) > 1))


def hook_limit_mm(joint_block: dict):
    bars = [joint_block["hooks"][axis]["largest_bar"] for axis in AXES]
    if joint_block["system"] == rc_beams.SPECIAL:
        bars += [joint_block["hooks"][axis]["through_bar"] for axis in AXES]
    return None if None in bars else min(BARS[name][0] for name in bars)


def with_stirrups(rows: list, block: dict, geometry: dict, span=None) -> list:
    system = block[rc_beams.RULES_KEY]["system"] if rc_beams.RULES_KEY in block else None
    if system == rc_beams.SPECIAL and span is None:
        raise ValueError("The bars of a special moment frame need the loads along its beams")
    for index, (row, design) in enumerate(zip(rows, block["beams"], strict=True)):
        if row is not None:
            special = {"clear_m": float(span["clear_mm"][index]) / 1000.0,
                       "gravity_shear_n": {zone: values[index].tolist() for zone, values in span["gravity_shear_n"].items()}
                       } if system == rc_beams.SPECIAL else None
            row["stirrups"] = beam_stirrups(design, row["faces"], block, geometry, special)
    return rows


def cut_rows(best: dict, block: dict, groups: list, rules, span: dict) -> dict:
    from . import rc_cutoffs

    geometry, known, more, rows = best["geometry"], {}, {}, best["rows"]
    if geometry["bars_per_layer"] < LEAST_BARS:
        return best
    for _ in range(CUT_ROUNDS):
        anchorage, moved = beam_anchorage(geometry, block, rows), False
        for index, row in enumerate(rows):
            if row is None:
                continue
            beam = rc_cutoffs.Beam(span, index, block, geometry, row["stirrups"], known)
            row["cutoffs"] = rc_cutoffs.cut(beam, row["faces"], anchorage)
            for place, count in rc_cutoffs.lifts(beam, row["faces"], row["cutoffs"], anchorage).items():
                if count <= LAYERS * geometry["bars_per_layer"] and count > more.get(index, {}).get(place, 0):
                    more.setdefault(index, {})[place], moved = count, True
        if not moved:
            break
        rows, worst = arrange(block, groups, geometry, rules, span, more)
        best = {**best, "rows": with_stirrups(rows, block, geometry, span), "worst": worst, "score": beam_score(rows)}
    return best


def beam_layout(beams: list, columns: list, block: dict, joint_block: dict, choices: dict, span=None) -> tuple:
    section, materials, rules = block["section"], block["inputs"], block.get(rc_beams.RULES_KEY)
    groups, hook = joint_groups(columns, beams), hook_limit_mm(joint_block)
    best = None
    for stirrup in ([choices["tie_bar"]] if choices["tie_bar"] else TIE_SIZES):
        found = None
        for main in ([choices["beam_bar"]] if choices["beam_bar"] else MAIN_SIZES):
            geometry = beam_geometry(section, materials, main, stirrup)
            hooked = hook is not None and geometry["diameter_mm"] <= hook
            if not choices["beam_bar"] and not (geometry["cover_adequate"] and hooked):
                continue
            rows, worst = arrange(block, groups, geometry, rules, span)
            score = beam_score(rows)
            if found is None or score < found["score"]:
                found = {"geometry": geometry, "rows": rows, "worst": worst, "score": score, "hook_fits": hooked}
        if found is None:
            geometry = beam_geometry(section, materials, MAIN_SIZES[0], stirrup)
            rows, worst = arrange(block, groups, geometry, rules, span)
            found = {"geometry": geometry, "rows": rows, "worst": worst, "score": beam_score(rows),
                     "hook_fits": hook is not None and geometry["diameter_mm"] <= hook}
        with_stirrups(found["rows"], block, found["geometry"], span)
        if span is not None:
            found = cut_rows(found, block, groups, rules, span)
        found["stirrups_adequate"] = all(wide_enough(row["stirrups"]) for row in found["rows"] if row is not None)
        best = found
        if found["stirrups_adequate"]:
            break
    chosen = ENTERED if choices["beam_bar"] else SMALLEST_IN_ONE_LAYER if best["score"] == (0, 0) else FEWEST_SECOND_LAYERS
    return best, chosen


def beam_anchorage(geometry: dict, block: dict, rows: list) -> dict:
    section, materials, rules = block["section"], block["inputs"], block.get(rc_beams.RULES_KEY)
    diameter, centre = geometry["diameter_mm"], materials["bar_centre_mm"]
    known = [row for row in rows if row is not None]
    most = max((face["layers"][0] for row in known for sides in row["faces"].values() for face in sides.values()), default=LEAST_BARS)
    pitch = max(geometry["reach_mm"], 0.0) / max(most - 1, 1)
    confinement = min(centre, geometry["edge_mm"], max(pitch, diameter) / 2.0)
    top = section["depth_mm"] - centre - diameter / 2.0 > DEVELOPMENT["top_depth_mm"]
    area = BARS[geometry["stirrup"]][1] * 1000.0
    tied = all(area * row["stirrups"].get("legs", LEGS) / row["stirrups"][zone]["spacing_mm"] >= block["values"]["minimum_stirrups_mm2_per_m"] * (1 - TIE_RELATIVE)
               for row in known for zone in ZONES if row["stirrups"][zone]["spacing_mm"])
    hook, straight = rc_joints.hook_lengths(diameter, materials, rules["system"] if rules else None)
    lengths = {name: development(diameter, materials, confinement, above, pitch - diameter, centre - diameter / 2.0, tied)
               for name, above in (("top", top), ("bottom", False))}
    return {"confinement_mm": confinement, "least_clear_spacing_mm": pitch - diameter, "top_bars_cast_above_300_mm": top, **lengths,
            "hook_mm": max(hook, straight) if rules else hook,
            "conditions_above_550_mpa_not_checked": materials["rebar_yield_mpa"] > HIGH_YIELD_MPA}


def beam_part(beams: list, columns: list, block: dict, joint_block: dict, choices: dict, span=None) -> tuple:
    from . import rc_cutoffs, rc_marks

    best, chosen = beam_layout(beams, columns, block, joint_block, choices, span)
    geometry, rows = best["geometry"], best["rows"]
    section, rules, anchorage = block["section"], block.get(rc_beams.RULES_KEY), beam_anchorage(geometry, block, rows)
    whole = span is not None and geometry["bars_per_layer"] >= LEAST_BARS
    summary = rc_cutoffs.finish(span, block, geometry, rows, anchorage, {}) if whole else None
    for row in rows:
        if row is not None:
            row["adequate"] = (all(face["adequate"] for sides in row["faces"].values() for face in sides.values())
                               and stirrups_adequate(row["stirrups"]) and (not whole or row["cutoffs"]["adequate"]))
    stories = []
    for story in dict.fromkeys(beam["level"] for beam in beams):
        places = [index for index, beam in enumerate(beams) if beam["level"] == story and rows[index] is not None]
        entry = {"id": story, "not_arranged": sum(1 for index, beam in enumerate(beams) if beam["level"] == story and rows[index] is None),
                 "inadequate": sum(1 for index in places if not rows[index]["adequate"]),
                 "two_layers": sum(1 for index in places if any(len(face["layers"]) > 1 for sides in rows[index]["faces"].values()
                                                                for face in sides.values()))}
        for name, locations, face in (("top_at_columns", ENDS, TOP), ("top_at_midspan", ("midspan",), TOP),
                                      ("bottom_at_midspan", ("midspan",), BOTTOM), ("bottom_at_columns", ENDS, BOTTOM)):
            found = [(rows[index]["faces"][location][face], index, location) for index in places for location in locations]
            entry[name] = None
            if found:
                pick = found[int(first_largest([[item[0]["bars"] + item[0]["utilization"] / 10.0 for item in found]])[1])]
                entry[name] = {"bars": pick[0]["bars"], "layers": pick[0]["layers"], "utilization": pick[0]["utilization"],
                               "member": pick[1], "location": pick[2]}
        for zone in ZONES:
            found = [(rows[index]["stirrups"][zone]["spacing_mm"], index) for index in places]
            entry[f"stirrups_{zone}"] = None
            if found:
                spacing, index = min(found)
                entry[f"stirrups_{zone}"] = {"spacing_mm": spacing, "member": index,
                                             "governed_by": rows[index]["stirrups"][zone]["governed_by"]}
        if whole:
            entry["top_lengths_mm"] = rc_cutoffs.longest_of(rows, places, TOP)
            entry["bottom_lengths_mm"] = rc_cutoffs.longest_of(rows, places, BOTTOM)
            entry["short_bottom_bars"] = sum(1 for index in places if rc_cutoffs.starts_inside(rows[index]["cutoffs"]))
        stories.append(entry)
    known = [row for row in rows if row is not None]
    part = {
        "bar": geometry["bar"], "chosen_by": chosen, "stirrup": geometry["stirrup"], "legs": LEGS,
        "geometry": {key: geometry[key] for key in ("diameter_mm", "area_mm2", "stirrup_diameter_mm", "cover_mm", "least_cover_mm",
                                                    "edge_mm", "reach_mm", "least_clear_mm", "bars_per_layer", "layer_pitch_mm",
                                                    "crack_spacing_limit_mm", "crack_bars")},
        "cover_adequate": geometry["cover_adequate"], "hook_fits": best["hook_fits"],
        "hoop_zone_mm": rules["hoop_zone_length_mm"] if rules else None, "skin_bars_needed": section["depth_mm"] > SKIN_DEPTH_MM,
        "anchorage": anchorage, **({"cutoffs": summary, rc_marks.KEY: rc_marks.beam_marks(
            span, block, geometry, rows, anchorage, joint_groups(columns, beams))} if whole else {}),
        "counts": {"beams": len(rows), "not_arranged": len(rows) - len(known),
                   "two_layers": sum(1 for row in known if any(len(face["layers"]) > 1 for sides in row["faces"].values()
                                                               for face in sides.values())),
                   "do_not_fit": sum(1 for row in known if any(DOES_NOT_FIT in face.get("fails", ()) for sides in row["faces"].values()
                                                               for face in sides.values())),
                   "flexure_inadequate": sum(1 for row in known if any(not face["adequate"] for sides in row["faces"].values()
                                                                       for face in sides.values())),
                   "stirrups_too_close": sum(1 for row in known if not wide_enough(row["stirrups"])),
                   "shear_inadequate": sum(1 for row in known if not row["stirrups"]["carries_shear"])},
        "beams": rows, "stories": stories,
        "adequate": geometry["cover_adequate"] and best["hook_fits"] and len(known) == len(rows) and all(row["adequate"] for row in known),
    }
    return part, best["worst"]


def placed_beam_block(block: dict, rows: list) -> dict:
    beams = []
    for design, row in zip(block["beams"], rows, strict=True):
        flexure = {location: {face: {**design["flexure"][location][face],
                                     "steel_mm2": None if row is None else row["faces"][location][face]["steel_mm2"],
                                     rc_joints.PLACED_DEPTH: None if row is None else row["faces"][location][face]["effective_depth_mm"]}
                              for face in FACES} for location in LOCATIONS}
        beams.append({**design, "flexure": flexure})
    return {**block, "beams": beams}


def column_geometry(section, main: str, tie: str, bars: int, concrete: float) -> dict:
    (diameter, area), band = BARS[main], BARS[tie][0]
    edge = edge_mm(section.bar_centre, diameter, band)
    clear = {axis: (size - 2.0 * edge) / (bars - 1) - diameter for axis, size in zip(AXES, (section.width, section.depth), strict=True)}
    cover, least, limit = section.bar_centre - diameter / 2.0 - band, least_cover_mm(concrete), clear_least_mm(diameter, True)
    return {"bar": main, "diameter_mm": diameter, "area_mm2": area, "tie": tie, "tie_diameter_mm": band, "cover_mm": cover,
            "least_cover_mm": least, "cover_adequate": cover >= least * (1 - TIE_RELATIVE), "clear_spacing_mm": clear,
            "least_clear_mm": limit, "fits": min(clear.values()) >= limit * (1 - TIE_RELATIVE),
            "laps_fit": min(clear.values()) - diameter >= limit * (1 - TIE_RELATIVE)}


def least_tie(main: str, entered) -> str:
    least = LARGE_BAR_TIE if BARS[main][0] >= LARGE_BAR_MM else TIE_SIZES[0]
    return entered if entered and BARS[entered][0] >= BARS[least][0] else least


def column_choice(section, needed, entered, tie_from: str, tie_entered, concrete: float) -> tuple:
    most, found = section.ratios[1] * section.gross, []
    for main in ([entered] if entered else MAIN_SIZES):
        tie = max(least_tie(main, tie_entered), tie_from, key=lambda name: BARS[name][0])
        geometry = column_geometry(section, main, tie, section.bars, concrete)
        steel = section.count * geometry["area_mm2"]
        covers = needed is not None and steel >= needed * (1 - TIE_RELATIVE)
        found.append((geometry, steel, covers, geometry["fits"] and geometry["cover_adequate"] and steel <= most * (1 + TIE_RELATIVE)))
    for geometry, steel, covers, placeable in found:
        if covers and placeable:
            return geometry, steel, ENTERED if entered else SMALLEST_THAT_COVERS, True
    placeable = [item for item in found if item[3]] or found
    geometry, steel, covers, fits = placeable[-1]
    return geometry, steel, ENTERED if entered else LARGEST_THAT_FITS, False


def supported_inner_bars(clear: float, bars: int) -> int:
    return bars - 2 if clear >= SUPPORT_CLEAR_MM * (1 - TIE_RELATIVE) else (bars - 2) // 2


def column_ties(design: dict, geometry: dict, rules: dict, hoops: dict, bars: int, weaker, depths: dict) -> dict:
    main, band, area = geometry["diameter_mm"], geometry["tie_diameter_mm"], BARS[geometry["tie"]][1]
    legs = {axis: max(LEGS + supported_inner_bars(geometry["clear_spacing_mm"][other], bars), WEAK_COLUMN_LEGS if weaker else 0)
            for axis, other in zip(AXES, reversed(AXES), strict=True)}
    frame, shear = rules.get("frame_rules"), []
    for axis in AXES:
        part = design["shear"][axis]
        if part["ties_mm2_per_m"] > 0:
            shear.append((SPACING_STRENGTH, legs[axis] * area * 1000.0 / part["ties_mm2_per_m"]))
        if part["spacing_limit_mm"] is not None:
            shear.append((SPACING_LIMIT, part["spacing_limit_mm"]))
        elif frame:
            shear.append((SPACING_LIMIT, min(depths[axis] / 2.0, rc_sections.SPACING_LIMIT_MM)))
    if weaker:
        shear.append((SPACING_WEAK, hoops["weak_column_rule"]["spacing_limit_mm"]))
    middle = shear + [(SPACING_MAIN, rules["spacing_bar_diameters"] * main), (SPACING_TIE, rules["spacing_tie_diameters"] * band),
                      (SPACING_WIDTH, max(rules["spacing_limit_mm"], rules["never_below_mm"]))]
    ends = middle
    if frame:
        ends = middle + [(SPACING_MAIN, frame["hoop_spacing_bar_diameters"] * main),
                         (SPACING_TIE, frame["hoop_spacing_tie_diameters"] * band), (SPACING_WIDTH, frame["hoop_spacing_limit_mm"])]
    joint = [(SPACING_AREA, legs[axis] * area * 1000.0 / hoops["mm2_per_m"][axis]) for axis in AXES]
    joint += [(SPACING_MAIN, hoops["spacing_bar_diameters"] * main), (SPACING_TIE, hoops["spacing_tie_diameters"] * band),
              (SPACING_WIDTH, hoops["spacing_limit_mm"])]
    return {"legs": legs, "ends": spaced(ends), "middle": spaced(middle), "joint": spaced(joint)}


def column_use(section, rows: list, steel) -> tuple:
    import numpy as np

    known = [index for index, row in enumerate(rows) if row["flexure"]["adequate"]]
    used, worst = [None] * len(rows), 0.0
    if not known:
        return used, worst
    entries = [rows[index]["flexure"] for index in known]
    force = np.array([entry["axial_n"] for entry in entries])
    design = np.array([[entry[f"design_moment_along_{axis}_nm"] for axis in AXES] for entry in entries]) * 1000.0
    moment, toward, area = np.hypot(design[:, 0], design[:, 1]), np.arctan2(design[:, 1], design[:, 0]), np.array(steel)[known]
    strength, angle, axis = section.moment_strength(force, toward, area)
    floor_nmm = column_sections.MOMENT_FLOOR_RELATIVE * section.gross * max(section.width, section.depth)
    share = np.maximum(force / section.axial_limit(area), -force / (rc_sections.PHI_TENSION * section.rebar * area))
    bent = (share <= 1.0 + TIE_RELATIVE) & (moment > floor_nmm)
    share = np.where(bent, np.maximum(share, moment / np.maximum(strength, floor_nmm)), share)
    scale = section.gross * section.concrete
    for place, index in enumerate(known):
        used[index] = float(share[place])
        if bent[place]:
            level, across, along = column_sections.polygon_strength(section, float(angle[place]), float(axis[place]), float(area[place]))
            reach = float(strength[place]) / float(moment[place])
            worst = max(worst, abs(level - float(force[place])) / scale, *(
                abs(value - float(asked) * reach) / (scale * max(section.width, section.depth))
                for value, asked in zip((across, along), design[place], strict=True)))
    return used, worst


def column_part(columns: list, model: dict, block: dict, choices: dict, tie_from: dict) -> tuple:
    materials = {key: block["inputs"][key] for key in rc_sections.INPUTS}
    bars, concrete = block["inputs"]["bars_per_face"], materials["concrete_strength_mpa"]
    section = column_sections.Section(model["column_width_x_m"] * 1000.0, model["column_depth_y_m"] * 1000.0,
                                      materials["bar_centre_mm"], bars, concrete, materials["rebar_yield_mpa"],
                                      most_ratio=block["values"]["most_steel_mm2"] / block["section"]["gross_mm2"])
    stories, steel, picked = [], [0.0] * len(columns), {}
    for story in dict.fromkeys(column["story"] for column in columns):
        places = [index for index, column in enumerate(columns) if column["story"] == story]
        needs = [block["columns"][index]["flexure"]["steel_mm2"] for index in places]
        known = [value for value in needs if value is not None]
        geometry, area, chosen, covers = column_choice(section, max(known) if known else None, choices["column_bar"],
                                                       tie_from.get(story, TIE_SIZES[0]), choices["tie_bar"], concrete)
        picked[story] = (geometry, area, chosen, covers, places)
        for index in places:
            steel[index] = area
        stories.append(story)
    used, worst = column_use(section, block["columns"], steel)
    return {"section": section, "materials": materials, "stories": stories, "picked": picked, "steel": steel, "used": used}, worst


def placed_column_block(block: dict, steel: list) -> dict:
    return {**block, "columns": [{**row, "flexure": {**row["flexure"], "steel_mm2": area if row["flexure"]["adequate"] else None}}
                                 for row, area in zip(block["columns"], steel, strict=True)]}


def weaker_columns(columns: list, joints: dict) -> list:
    if "weaker_columns" not in joints["counts"]:
        return [None] * len(columns)
    found = {(column["story"], column["x_m"], column["y_m"]): index for index, column in enumerate(columns)}
    stories = list(dict.fromkeys(column["story"] for column in columns))
    weak = [False] * len(columns)
    for index, (column, row) in enumerate(zip(columns, joints["joints"], strict=True)):
        if any(row[axis]["columns_stronger"] is not True for axis in AXES):
            weak[index] = True
            level = stories.index(column["story"])
            if level + 1 < len(stories):
                weak[found[stories[level + 1], column["x_m"], column["y_m"]]] = True
    return weak


def column_rows(columns: list, block: dict, state: dict, joint_block: dict, weak: list, special=None) -> tuple:
    section, materials, bars = state["section"], state["materials"], block["inputs"]["bars_per_face"]
    most, splice = (ratio * section.gross for ratio in (section.ratios[1], column_sections.SPLICE_RATIO))
    rows, stories, raise_tie = [None] * len(columns), [], {}
    for story in state["stories"]:
        geometry, area, chosen, covers, places = state["picked"][story]
        clear = min(geometry["clear_spacing_mm"].values())
        diameter = geometry["diameter_mm"]
        lengths = development(diameter, materials, min(section.bar_centre, (max(clear, 0.0) + diameter) / 2.0), False, clear,
                              section.bar_centre - diameter / 2.0, True)
        for index in places:
            design = block["columns"][index]
            ties = column_ties(design, geometry, block["ties"], joint_block["hoops"], bars, weak[index],
                               block["section"]["effective_depth_mm"])
            if special is not None:
                ties = rc_special.column_ties(special["shears"][index], float(special["low"][index]), geometry, section, materials,
                                              block["ties"], bars, block["section"]["effective_depth_mm"])
            needed, used = design["flexure"]["steel_mm2"], state["used"][index]
            enough = needed is not None and area >= needed * (1 - TIE_RELATIVE)
            rows[index] = {
                "bar": geometry["bar"], "steel_mm2": area, "utilization": used, "tie": geometry["tie"], "ties": ties,
                "closer_ties": weak[index], **({"capacity": special["shears"][index]} if special else {}),
                "adequate": bool(enough and not (weak[index] and bars < WEAK_COLUMN_LEGS) and wide_enough(ties, COLUMN_ZONES)
                                 and geometry["fits"] and geometry["cover_adequate"]
                                 and ties.get("carries_shear", True) and ties.get("legs_close", True)
                                 and area <= most * (1 + TIE_RELATIVE) and used is not None and used <= 1.0 + TIE_RELATIVE
                                 and design["stable"])}
        if not all(wide_enough(rows[index]["ties"], COLUMN_ZONES) for index in places):
            larger = [name for name in TIE_SIZES if BARS[name][0] > geometry["tie_diameter_mm"]]
            if larger:
                raise_tie[story] = larger[0]
        ranked = [(rows[index]["utilization"], index) for index in places if rows[index]["utilization"] is not None]
        entry = {
            "id": story, "bar": geometry["bar"], "chosen_by": chosen, "bars": section.count, "steel_mm2": area,
            "steel_ratio": area / section.gross, "tie": geometry["tie"], "cover_mm": geometry["cover_mm"],
            "cover_adequate": geometry["cover_adequate"], "clear_spacing_mm": geometry["clear_spacing_mm"],
            "least_clear_mm": geometry["least_clear_mm"], "fits": geometry["fits"], "laps_fit": geometry["laps_fit"],
            "covers_required_steel": covers, "above_splice_ratio": area > splice * (1 + TIE_RELATIVE),
            "utilization": None, "development_mm": lengths["development_mm"], "lap_tension_mm": lengths["lap_mm"],
            "lap_compression_mm": min(compression_lap_mm(geometry["diameter_mm"], materials), lengths["lap_mm"]),
            "closer_ties": sum(1 for index in places if weak[index]),
            "inadequate": sum(1 for index in places if not rows[index]["adequate"])}
        if ranked:
            value, index = max(ranked)
            entry["utilization"] = {"value": value, "member": index}
        for zone in COLUMN_ZONES:
            spacing, index = min((rows[index]["ties"][zone]["spacing_mm"], index) for index in places)
            entry[f"ties_{zone}"] = {"spacing_mm": spacing, "member": index, "governed_by": rows[index]["ties"][zone]["governed_by"],
                                     "legs": rows[index]["ties"]["legs"]}
        stories.append(entry)
    return rows, stories, raise_tie


def design(columns: list, beams: list, model: dict, beam_block: dict, joint_block: dict, heights: list, column_block=None,
           axial=None, shaken=None, choices=None, span=None) -> dict:
    from . import rc_marks

    choices = read_choices(choices)
    materials = beam_block["inputs"]
    beam, worst = beam_part(beams, columns, beam_block, joint_block, choices, span)
    result = {"code": rc_sections.CODE, "detail_code": DETAIL_CODE, "anchorage_code": ANCHORAGE_CODE, "inputs": choices,
              "assumptions": {"aggregate_mm": AGGREGATE_MM, "least_cover_mm": least_cover_mm(materials["concrete_strength_mpa"]),
                              "crack_factor": CRACK_FACTOR, "crack_stress_share": CRACK_STRESS_SHARE,
                              "spacing_step_mm": SPACING_STEP_MM, "least_spacing_mm": LEAST_SPACING_MM, "layers": LAYERS},
              "beams": beam}
    placed_beams = placed_beam_block(beam_block, beam["beams"])
    tie_from, column = {}, None
    system = beam_block[rc_beams.RULES_KEY]["system"] if rc_beams.RULES_KEY in beam_block else None
    for _ in range(len(TIE_SIZES)):
        state, joints, error = None, None, 0.0
        if column_block is not None:
            state, error = column_part(columns, model, column_block, choices, tie_from)
        joints = rc_joints.design(columns, beams, model, placed_beams, heights,
                                  None if state is None else placed_column_block(column_block, state["steel"]), axial, shaken)
        error = max(error, joints["strength_relative"])
        if state is None:
            break
        special = None
        if system == rc_beams.SPECIAL:
            most, wrong = rc_special.column_moments(columns, state["section"], state["steel"], axial)
            error = max(error, wrong)
            special = {"low": axial[0], "shears": rc_special.column_shears(
                columns, most, rc_special.joint_moments(columns, beams, beam["beams"], beam_block),
                [height - model["beam_depth_m"] for height in heights], column_block)}
        rows, stories, raise_tie = column_rows(columns, column_block, state, joint_block, weaker_columns(columns, joints), special)
        section = state["section"]
        needs = [row["flexure"]["steel_mm2"] for row in column_block["columns"]]
        frame = column_block["ties"].get("frame_rules")
        column = {"bars_per_face": column_block["inputs"]["bars_per_face"], "bars": section.count,
                  "hoop_zone_mm": frame["hoop_zone_length_mm"] if frame else None,
                  "counts": {"columns": len(rows), "inadequate": sum(1 for row in rows if not row["adequate"]),
                             "steel_short": sum(1 for row, needed in zip(rows, needs, strict=True)
                                                if needed is None or row["steel_mm2"] < needed * (1 - TIE_RELATIVE)),
                             "closer_ties": sum(1 for row in rows if row["closer_ties"]),
                             "no_crosstie_bar": sum(1 for row in rows if row["closer_ties"]
                                                    and column_block["inputs"]["bars_per_face"] < WEAK_COLUMN_LEGS),
                             "above_splice_ratio": sum(entry["above_splice_ratio"] * (len(rows) // len(stories)) for entry in stories),
                             "ties_too_close": sum(1 for row in rows if not wide_enough(row["ties"], COLUMN_ZONES))},
                  "columns": rows, "stories": stories, "adequate": all(row["adequate"] for row in rows)}
        column[rc_marks.KEY] = rc_marks.column_marks(columns, column, heights, model["beam_depth_m"], system)
        if not raise_tie or choices["tie_bar"] or all(tie_from.get(story) == name for story, name in raise_tie.items()):
            break
        tie_from = {**tie_from, **raise_tie}
    worst = max(worst, error)
    kept = ("top_steel_mm2", "bottom_steel_mm2", "shear_n", "strength_n", "utilization", "adequate", "strength_ratio",
            "columns_stronger")
    result["joints"] = {**{key: joints[key] for key in ("bar_stress_mpa", "adequate", "counts", "stories")},
                        "joints": [{"not_checked": row["not_checked"], "adequate": row["adequate"],
                                    **{axis: {key: row[axis][key] for key in kept if key in row[axis]} for axis in AXES}}
                                   for row in joints["joints"]]}
    if column is not None:
        result["columns"] = column
    result["strength_relative"] = worst
    result["adequate"] = bool(beam["adequate"] and (column is None or column["adequate"]) and joints["adequate"])
    if system == rc_beams.SPECIAL:
        checks = rc_special.limits(model, beam_block, beams, state["section"])
        result[rc_special.KEY] = {"code": rc_beams.SEISMIC_CODE, "limits": checks, "stronger_ratio": rc_joints.STRONGER}
        result["adequate"] = bool(result["adequate"] and all(row["adequate"] for row in checks))
    return result


def layers_text(layers: list) -> str:
    return "+".join(str(count) for count in layers)


def beam_csv(beams: list, design: dict, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    part = block["beams"]
    reach, diameter, area = part["geometry"]["reach_mm"], part["geometry"]["diameter_mm"], BARS[part["stirrup"]][1]
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "item", "location", "face", "bar", "bars", "layers",
                     "placed", "required", "unit", "effective_depth_mm", "design_moment_nm", "design_strength_nm", "utilization",
                     "net_tensile_strain", "clear_spacing_mm", "legs", "spacing_mm", "spacing_limit_mm", "governed_by", "adequate"))
    for beam, row, needed in zip(beams, part["beams"], design["beams"], strict=True):
        place = member_place("beams", beam)
        if row is None:
            writer.writerow((*place, "not_arranged", *[""] * 18, "no"))
            continue
        for location in LOCATIONS:
            for face in FACES:
                entry, asked = row["faces"][location][face], needed["flexure"][location][face]
                writer.writerow((*place, "main_bars", location, face, part["bar"], entry["bars"], layers_text(entry["layers"]),
                                 entry["steel_mm2"], asked["steel_mm2"], "mm²", entry["effective_depth_mm"],
                                 asked["design_moment_nm"], entry["strength_nm"], entry["utilization"], entry["net_tensile_strain"],
                                 reach / (entry["layers"][0] - 1) - diameter if entry["layers"][0] > 1 else "", "", "", "",
                                 entry["governed_by"],
                                 "yes" if entry["adequate"] else "no"))
        for zone in ZONES:
            entry, legs = row["stirrups"][zone], row["stirrups"].get("legs", part["legs"])
            asked = row["stirrups"]["required_mm2_per_m" if zone == "ends" or "legs" not in row["stirrups"] else "required_middle_mm2_per_m"]
            writer.writerow((*place, "stirrups", zone, "", part["stirrup"], "", "",
                             legs * area * 1000.0 / entry["spacing_mm"] if entry["spacing_mm"] else "",
                             asked, "mm²/m", "", "", "", "", "", "", legs, entry["spacing_mm"], entry["limit_mm"], entry["governed_by"],
                             "yes" if entry["spacing_mm"] >= LEAST_SPACING_MM and row["stirrups"]["carries_shear"] else "no"))
    return buffer.getvalue()


def column_csv(columns: list, design: dict, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    part = block["columns"]
    writer.writerow(("story_id", "x_m", "y_m", "bar", "bars", "placed_mm2", "required_mm2", "steel_ratio", "utilization", "tie",
                     "tie_legs_x", "tie_legs_y", "tie_spacing_ends_mm", "ends_governed_by", "end_zone_mm", "tie_spacing_middle_mm",
                     "middle_governed_by", "tie_spacing_joint_mm", "joint_governed_by", "closer_ties", "adequate"))
    answer = {True: "yes", False: "no", None: ""}
    gross = design["section"]["gross_mm2"]
    for column, row, needed in zip(columns, part["columns"], design["columns"], strict=True):
        ties, asked = row["ties"], needed["flexure"]["steel_mm2"]
        writer.writerow((column["story"], column["x_m"], column["y_m"], row["bar"], part["bars"], row["steel_mm2"],
                         "" if asked is None else asked, row["steel_mm2"] / gross,
                         "" if row["utilization"] is None else row["utilization"], row["tie"], ties["legs"]["x"], ties["legs"]["y"],
                         ties["ends"]["spacing_mm"], ties["ends"]["governed_by"],
                         "" if part["hoop_zone_mm"] is None else part["hoop_zone_mm"], ties["middle"]["spacing_mm"],
                         ties["middle"]["governed_by"], ties["joint"]["spacing_mm"], ties["joint"]["governed_by"],
                         answer[row["closer_ties"]], answer[row["adequate"]]))
    return buffer.getvalue()


def add_to(report: dict, block: dict, span=None) -> None:
    from . import rc_cutoffs

    report["errors"][ERROR] = block["strength_relative"]
    report["checks"][CHECK] = block["strength_relative"] <= STRENGTH_LIMIT
    report["verified"] = all(report["checks"].values())
    report["tolerances"] = {**report["tolerances"], ERROR: STRENGTH_LIMIT}
    if span is not None:
        rc_cutoffs.add_to(report, span)
    report[KEY] = block
