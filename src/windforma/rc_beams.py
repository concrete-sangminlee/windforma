"""Required reinforcement of the rectangular concrete beams of a frame under its load combinations, by KDS 14 20."""

import csv
from io import StringIO

from . import load_combinations, member_forces, rc_sections
from .member_forces import first_largest, first_largest_along


KEY = "beam_design"
CHECK = "beam_design_strength"
ERROR = "beam_design_strength_relative"
FILE = "beam-design.csv"
ROUND_TRIP_LIMIT = 1e-9
COMPONENTS = ("shear_start_n", "shear_end_n", "moment_start_nm", "moment_end_nm", "moment_mid_nm")
LOCATIONS = ("start", "end", "midspan")
ENDS = ("start", "end")
BOTTOM, TOP = "bottom", "top"
FACES = (BOTTOM, TOP)
SAGGING = {"x": (1.0, -1.0, -1.0), "y": (-1.0, 1.0, 1.0)}
CRACKING, ONE_THIRD, STRENGTH, NONE = "cracking_moment", "one_third_more", "strength", "none"
ZERO_RELATIVE = 1e-9
DEEP_SPAN_DEPTHS = 4.0
SECTIONS = "column_centre_lines_and_midspan"
SHAPE = "rectangular_singly_reinforced_without_the_slab"
RULES_KEY = "frame_rules"
JOINTS_KEY = "joint_moments"
INTERMEDIATE, SPECIAL = "intermediate_moment_frame", "special_moment_frame"
SEISMIC_CODE = "KDS 14 20 80"
SHEAR_MULTIPLE = 2.0
BOTTOM_SHARE = 1.0 / 3.0
ANYWHERE_SHARE = 1.0 / 5.0
STRENGTH_SHARES = {INTERMEDIATE: (BOTTOM_SHARE, ANYWHERE_SHARE), SPECIAL: (1.0 / 2.0, 1.0 / 4.0)}
CLAUSES = {INTERMEDIATE: ("4.3.3 (3)", "4.3.4 (1)", "4.3.4 (2)", "4.3.4 (3)"), SPECIAL: ("4.4.4", "4.4.2 (2)", "4.4.3 (2)", "4.4.3 (4)")}
SHEAR_MULTIPLES = {INTERMEDIATE: SHEAR_MULTIPLE, SPECIAL: 1.0}
THIRD_OF_TOP, FIFTH_OF_LARGEST = "one_third_of_top_strength", "one_fifth_of_largest_end_strength"
HALF_OF_TOP, QUARTER_OF_LARGEST = "half_of_top_strength", "one_quarter_of_largest_end_strength"
FLOOR_NAMES = {INTERMEDIATE: (THIRD_OF_TOP, FIFTH_OF_LARGEST), SPECIAL: (HALF_OF_TOP, QUARTER_OF_LARGEST)}
HOOP_ZONE_DEPTHS = 2.0
HOOP_DEPTH_SHARE = 0.25
HOOP_LIMIT_MM = 300.0
FIRST_HOOP_MM = 50.0
HOOP_BAR_DIAMETERS, HOOP_TIE_DIAMETERS = 8.0, 24.0


def components(values, totals, directions):
    import numpy as np

    values = np.asarray(values, dtype=float)
    result = np.empty((len(values), len(COMPONENTS)))
    result[:, 0] = np.asarray(totals, dtype=float) - values[:, 0]
    result[:, 1] = values[:, 0]
    result[:, 2:] = values[:, 1:] * np.array([SAGGING[direction] for direction in directions])
    return result


def seismic_components(values):
    import numpy as np

    values = np.abs(np.asarray(values, dtype=float))
    return np.column_stack((values[:, 0], values[:, 0], values[:, 1:]))


def with_raise(cases: dict, seismic, terms: dict, extra, directions: list) -> tuple:
    if extra is None:
        return cases, seismic
    if load_combinations.SEISMIC in terms:
        return cases, seismic + seismic_components(extra)
    return {**cases, load_combinations.WIND: cases[load_combinations.WIND] + components(extra, [0.0] * len(extra), directions)}, seismic


def envelope(cases: dict, seismic, combos: list, extra: dict, directions: list) -> dict:
    import numpy as np

    rows = [load_combinations.extremes(*with_raise(cases, seismic, terms, extra.get(name), directions), terms)
            for name, terms in combos]
    before = [load_combinations.extremes(cases, seismic, terms) for _, terms in combos]
    highs, lows = np.array([row[0] for row in rows]), np.array([row[1] for row in rows])
    return {"names": [name for name, _ in combos], "high": highs.max(axis=0), "high_by": first_largest_along(highs),
            "low": lows.min(axis=0), "low_by": first_largest_along(-lows),
            "high_raise": highs - np.array([row[0] for row in before]), "low_raise": np.array([row[1] for row in before]) - lows}


def demands(table: dict, shears: dict, beam: int) -> dict:
    names, flexure, shear = table["names"], {}, {}
    for offset, location in enumerate(LOCATIONS):
        column = 2 + offset
        sagging, hogging = float(table["high"][beam, column]), float(-table["low"][beam, column])
        flexure[location] = {}
        for face, moment, side in ((BOTTOM, sagging, "high"), (TOP, hogging, "low")):
            by = int(table[f"{side}_by"][beam, column])
            flexure[location][face] = (moment, names[by], float(table[f"{side}_raise"][by, beam, column])) if moment > 0 else (
                0.0, None, 0.0)
    for column, end in enumerate(ENDS):
        up, down = float(shears["high"][beam, column]), float(-shears["low"][beam, column])
        side = "high" if up >= down - member_forces.TIE_RELATIVE * abs(down) else "low"
        by = int(shears[f"{side}_by"][beam, column])
        shear[end] = (max(up, down, 0.0), names[by], float(shears[f"{side}_raise"][by, beam, column]))
    return {"flexure": flexure, "shear": shear}


def sized(moments: dict, targets: dict, rules: dict, section: dict, materials: dict):
    width, effective = section["width_mm"], section["effective_depth_mm"]
    concrete, rebar = materials["concrete_strength_mpa"], materials["rebar_yield_mpa"]
    faces, adequate, worst = {}, True, 0.0
    for location in LOCATIONS:
        faces[location] = {}
        for face in FACES:
            moment, combination, raised = moments[location][face]
            target = targets[location][face]
            result = rc_sections.flexural_steel(target * 1000.0, width, effective, concrete, rebar)
            steel = result["steel_mm2"]
            if result["adequate"] and steel:
                strength = rc_sections.strength_of_steel_nmm(steel, width, effective, concrete, rebar)
                worst = max(worst, abs(strength / (target * 1000.0) - 1.0))
            adequate = adequate and result["adequate"]
            faces[location][face] = {
                "moment_nm": moment, "sway_raise_nm": raised, "combination": combination, "design_moment_nm": target,
                "governed_by": rules[location][face], "steel_mm2": steel,
                "steel_ratio": None if steel is None else steel / (width * effective),
                "net_tensile_strain": result["net_tensile_strain"], "reduction_factor": result["reduction_factor"],
                "adequate": result["adequate"],
            }
    return faces, adequate, worst


def nominal_strength(target: float, section: dict, materials: dict) -> float:
    if not target:
        return 0.0
    result = rc_sections.flexural_steel(target * 1000.0, section["width_mm"], section["effective_depth_mm"],
                                        materials["concrete_strength_mpa"], materials["rebar_yield_mpa"])
    return target / (result["reduction_factor"] if result["adequate"] else rc_sections.PHI_TENSION)


def strength_floors(targets: dict, rules: dict, section: dict, materials: dict, system: str = INTERMEDIATE):
    nominal = {end: {face: nominal_strength(targets[end][face], section, materials) for face in FACES} for end in ENDS}
    at_column, everywhere = STRENGTH_SHARES[system]
    anywhere = everywhere * max(nominal[end][face] for end in ENDS for face in FACES)
    raised, named = {}, {}
    for location in LOCATIONS:
        raised[location], named[location] = {}, {}
        for face in FACES:
            share, rule = anywhere, FLOOR_NAMES[system][1]
            if location in ENDS and face == BOTTOM and at_column * nominal[location][TOP] > share:
                share, rule = at_column * nominal[location][TOP], FLOOR_NAMES[system][0]
            floor, target = rc_sections.PHI_TENSION * share, targets[location][face]
            above = floor > target * (1.0 + member_forces.TIE_RELATIVE)
            raised[location][face] = floor if above else target
            named[location][face] = rule if above else rules[location][face]
    return raised, named


def flexure(moments: dict, section: dict, materials: dict, cracking: float, floors=None):
    floor = ZERO_RELATIVE * cracking
    needed = {location: {face: moments[location][face][0] > floor for face in FACES} for location in LOCATIONS}
    by_cracking = {location: {face: max(moments[location][face][0], rc_sections.CRACKING_MULTIPLE * cracking)
                              if needed[location][face] else 0.0 for face in FACES} for location in LOCATIONS}
    by_third = {location: {face: rc_sections.ONE_THIRD_MORE * moments[location][face][0] if needed[location][face] else 0.0
                           for face in FACES} for location in LOCATIONS}
    lighter = any(needed[location][face] for location in LOCATIONS for face in FACES) and all(
        by_third[location][face] <= by_cracking[location][face] for location in LOCATIONS for face in FACES)
    targets = by_third if lighter else by_cracking

    def rule(location, face):
        target = targets[location][face]
        if target == 0:
            return NONE
        if lighter:
            return ONE_THIRD
        return STRENGTH if target == moments[location][face][0] else CRACKING

    rules = {location: {face: rule(location, face) for face in FACES} for location in LOCATIONS}
    if floors:
        targets, rules = strength_floors(targets, rules, section, materials, floors)
    faces, adequate, worst = sized(moments, targets, rules, section, materials)
    return faces, ONE_THIRD if lighter else CRACKING, adequate, worst


def hoop_spacing_mm(section: dict) -> float:
    return min(HOOP_DEPTH_SHARE * section["effective_depth_mm"], HOOP_LIMIT_MM)


def shear(forces: dict, section: dict, materials: dict, multiples=None) -> dict:
    result = {}
    for end in ENDS:
        force, combination, raised = forces[end]
        row = rc_sections.shear_steel(force, section["width_mm"], section["effective_depth_mm"],
                                      materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"])
        if multiples is not None:
            hoops = hoop_spacing_mm(section)
            row = {"seismic_multiple": multiples[combination], **row,
                   "spacing_limit_mm": hoops if row["spacing_limit_mm"] is None else min(hoops, row["spacing_limit_mm"])}
        result[end] = {"shear_n": force, "sway_raise_n": raised, "combination": combination, **row}
    return result


def frame_rules(section: dict, values: dict, system: str = INTERMEDIATE) -> dict:
    (at_column, everywhere), clauses = STRENGTH_SHARES[system], CLAUSES[system]
    effective = section["effective_depth_mm"]
    return {
        "code": SEISMIC_CODE, "system": system, "shear_clause": clauses[0], "seismic_shear_multiple": SHEAR_MULTIPLES[system],
        "strength_clause": clauses[1], "bottom_share_at_joint": at_column, "share_anywhere": everywhere,
        "hoop_clause": clauses[2], "hoop_zone_length_mm": HOOP_ZONE_DEPTHS * section["depth_mm"],
        "first_hoop_within_mm": FIRST_HOOP_MM, "hoop_spacing_limit_mm": hoop_spacing_mm(section),
        "hoop_spacing_bar_diameters": HOOP_BAR_DIAMETERS, "hoop_spacing_hoop_diameters": HOOP_TIE_DIAMETERS,
        "stirrup_clause": clauses[3], "stirrup_spacing_limit_mm": min(effective / 2.0, values["stirrup_spacing_limit_mm"]),
    }


def section_values(model: dict, materials: dict) -> dict:
    width, depth = model["beam_width_m"] * 1000.0, model["beam_depth_m"] * 1000.0
    return {"width_mm": width, "depth_mm": depth, "effective_depth_mm": depth - materials["bar_centre_mm"]}


def material_values(section: dict, materials: dict) -> dict:
    width, depth, effective = section["width_mm"], section["depth_mm"], section["effective_depth_mm"]
    concrete, rebar, stirrup = (materials[key] for key in rc_sections.INPUTS[:3])
    block, limits = rc_sections.stress_block(concrete), rc_sections.strain_limits(rebar)
    _, deepest = rc_sections.axis_limits(effective, block, limits)
    return {
        **block, "yield_strain": limits["yield"], "tension_controlled_strain": limits["tension_controlled"],
        "flexural_minimum_strain": limits["flexural_minimum"],
        "elastic_modulus_mpa": rc_sections.elastic_modulus_mpa(concrete),
        "rupture_modulus_mpa": rc_sections.rupture_modulus_mpa(concrete),
        "cracking_moment_nm": rc_sections.cracking_moment_nmm(width, depth, concrete) / 1000.0,
        "flexural_capacity_nm": rc_sections.flexural_capacity_nmm(width, effective, concrete, rebar) / 1000.0,
        "largest_steel_mm2": rc_sections.block_force_per_mm(width, concrete, block) * deepest / rebar,
        "shear_root_mpa": rc_sections.shear_root_mpa(concrete),
        "concrete_shear_n": rc_sections.concrete_shear_n(width, effective, concrete),
        "shear_steel_limit_n": rc_sections.shear_steel_limit_n(width, effective, concrete),
        "minimum_stirrups_mm2_per_m": rc_sections.minimum_stirrups_mm2_per_mm(width, concrete, stirrup) * 1000.0,
        "stirrup_spacing_limit_mm": min(effective / 2.0, rc_sections.SPACING_LIMIT_MM),
    }


def peak(rows: list, places: list, value) -> dict | None:
    found = [(index, location, value(rows[index], location)) for index in places for location in LOCATIONS]
    found = [(index, location, entry) for index, location, entry in found if entry is not None and entry[0] is not None]
    if not found:
        return None
    best = found[int(first_largest([[entry[0] for _, _, entry in found]])[1])]
    return {"value": best[2][0], "member": best[0], "location": best[1], "combination": best[2][1]}


def story_rows(beams: list, rows: list) -> list:
    stories = []
    for beam in beams:
        if beam["level"] not in stories:
            stories.append(beam["level"])

    def face(name):
        return lambda row, location: (row["flexure"][location][name]["steel_mm2"], row["flexure"][location][name]["combination"])

    def stirrups(row, location):
        entry = row["shear"].get(location)
        return None if entry is None else (entry["stirrups_mm2_per_m"], entry["combination"])

    result = []
    for story in stories:
        places = [index for index, beam in enumerate(beams) if beam["level"] == story]
        result.append({"id": story, "top_steel_mm2": peak(rows, places, face(TOP)),
                       "bottom_steel_mm2": peak(rows, places, face(BOTTOM)),
                       "stirrups_mm2_per_m": peak(rows, places, stirrups),
                       "inadequate": sum(1 for index in places if not rows[index]["adequate"]),
                       "deep": sum(1 for index in places if rows[index]["deep"])})
    return result


def clear_span_m(beam: dict, model: dict) -> float:
    along = 0 if beam["direction"] == "x" else 1
    column = model["column_width_x_m"] if along == 0 else model["column_depth_y_m"]
    return beam["end_xy_m"][along] - beam["start_xy_m"][along] - column


def design(beams: list, model: dict, materials, cases: dict, totals: dict, combos: list, seismic=None, rules=None,
           raises=None) -> dict:
    import numpy as np

    if rules not in (None, *STRENGTH_SHARES):
        raise ValueError("The frame rules of a beam design are those of the intermediate or the special moment frame, or none")
    if rules is not None and seismic is None:
        raise ValueError("The rules of a seismic moment frame need the earthquake forces of the beams")
    materials = rc_sections.read_materials(materials, model["beam_depth_m"] * 1000.0)
    section = section_values(model, materials)
    values = material_values(section, materials)
    directions = [beam["direction"] for beam in beams]
    nothing = np.zeros(len(beams))
    prepared = {case: components(array, totals.get(case, nothing), directions) for case, array in cases.items()}
    quake = None if seismic is None else seismic_components(seismic)
    extra = {} if raises is None else raises["extra"]
    table = envelope(prepared, quake, combos, extra, directions)
    shears, multiples = table, None
    if rules is not None:
        shears = envelope(prepared, quake, [(name, {case: factor * SHEAR_MULTIPLES[rules] if case == load_combinations.SEISMIC
                                                    else factor for case, factor in terms.items()}) for name, terms in combos],
                          extra, directions)
        multiples = {name: SHEAR_MULTIPLES[rules] if load_combinations.SEISMIC in terms else 1.0 for name, terms in combos}
    rows, worst = [], 0.0
    for index in range(len(beams)):
        demand = demands(table, shears, index)
        faces, rule, bending, error = flexure(demand["flexure"], section, materials, values["cracking_moment_nm"],
                                              rules)
        ends = shear(demand["shear"], section, materials, multiples)
        worst = max(worst, error)
        clear = clear_span_m(beams[index], model)
        rows.append({"flexure": faces, "minimum_rule": rule, "shear": ends, "clear_span_m": clear,
                     "deep": clear <= DEEP_SPAN_DEPTHS * model["beam_depth_m"],
                     "adequate": bending and all(entry["adequate"] for entry in ends.values())})
    weak_bending = sum(1 for row in rows if not all(entry["adequate"] for faces in row["flexure"].values()
                                                    for entry in faces.values()))
    weak_shear = sum(1 for row in rows if not all(entry["adequate"] for entry in row["shear"].values()))
    return {
        "code": rc_sections.CODE, "flexure": rc_sections.FLEXURE_CODE, "shear": rc_sections.SHEAR_CODE,
        "sections_checked": SECTIONS, "shape": SHAPE, "inputs": materials, "section": section, "values": values,
        "combinations": [name for name, _ in combos], "strength_relative": worst,
        "adequate": all(row["adequate"] for row in rows),
        "counts": {"beams": len(rows), "flexure_inadequate": weak_bending, "shear_inadequate": weak_shear,
                   "deep": sum(1 for row in rows if row["deep"])},
        "beams": rows, "stories": story_rows(beams, rows),
        **({} if rules is None else {RULES_KEY: frame_rules(section, values, rules)}),
        **({} if raises is None else {JOINTS_KEY: raises["block"]}),
    }


def design_csv(beams: list, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    doubled = RULES_KEY in block
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "check", "location", "face", "demand",
                     "sway_raise", "demand_unit", "combination", "design_demand", "governed_by", "required", "required_unit", "steel_ratio",
                     "net_tensile_strain", "reduction_factor", "stirrup_spacing_limit_mm", "adequate", "deep_beam",
                     *(("earthquake_multiple",) if doubled else ())))

    def shown(value):
        return "" if value is None else value

    for beam, row in zip(beams, block["beams"], strict=True):
        place = member_forces.member_place("beams", beam)
        deep = "yes" if row["deep"] else "no"
        for location in LOCATIONS:
            for face in FACES:
                entry = row["flexure"][location][face]
                writer.writerow((*place, "flexure", location, face, entry["moment_nm"], entry["sway_raise_nm"], "N·m",
                                 shown(entry["combination"]),
                                 entry["design_moment_nm"], entry["governed_by"], shown(entry["steel_mm2"]), "mm²",
                                 shown(entry["steel_ratio"]), shown(entry["net_tensile_strain"]),
                                 shown(entry["reduction_factor"]), "", "yes" if entry["adequate"] else "no", deep,
                                 *(("",) if doubled else ())))
        for end in ENDS:
            entry = row["shear"][end]
            writer.writerow((*place, "shear", end, "", entry["shear_n"], entry["sway_raise_n"], "N", entry["combination"],
                             entry["shear_n"], entry["governed_by"], entry["stirrups_mm2_per_m"], "mm²/m", "", "", rc_sections.PHI_SHEAR,
                             shown(entry["spacing_limit_mm"]), "yes" if entry["adequate"] else "no", deep,
                             *((entry["seismic_multiple"],) if doubled else ())))
    return buffer.getvalue()
