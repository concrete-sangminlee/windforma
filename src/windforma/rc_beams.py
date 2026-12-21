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


def envelope(cases: dict, seismic, combos: list) -> dict:
    import numpy as np

    rows = [load_combinations.extremes(cases, seismic, terms) for _, terms in combos]
    highs, lows = np.array([row[0] for row in rows]), np.array([row[1] for row in rows])
    return {"names": [name for name, _ in combos], "high": highs.max(axis=0), "high_by": first_largest_along(highs),
            "low": lows.min(axis=0), "low_by": first_largest_along(-lows)}


def demands(table: dict, beam: int) -> dict:
    names, flexure, shear = table["names"], {}, {}
    for offset, location in enumerate(LOCATIONS):
        column = 2 + offset
        sagging, hogging = float(table["high"][beam, column]), float(-table["low"][beam, column])
        flexure[location] = {
            BOTTOM: (max(sagging, 0.0), names[table["high_by"][beam, column]] if sagging > 0 else None),
            TOP: (max(hogging, 0.0), names[table["low_by"][beam, column]] if hogging > 0 else None),
        }
    for column, end in enumerate(ENDS):
        up, down = float(table["high"][beam, column]), float(-table["low"][beam, column])
        by = table["high_by"] if up >= down - member_forces.TIE_RELATIVE * abs(down) else table["low_by"]
        shear[end] = (max(up, down, 0.0), names[by[beam, column]])
    return {"flexure": flexure, "shear": shear}


def sized(moments: dict, targets: dict, rule, section: dict, materials: dict):
    width, effective = section["width_mm"], section["effective_depth_mm"]
    concrete, rebar = materials["concrete_strength_mpa"], materials["rebar_yield_mpa"]
    faces, adequate, worst = {}, True, 0.0
    for location in LOCATIONS:
        faces[location] = {}
        for face in FACES:
            moment, combination = moments[location][face]
            target = targets[location][face]
            result = rc_sections.flexural_steel(target * 1000.0, width, effective, concrete, rebar)
            steel = result["steel_mm2"]
            if result["adequate"] and steel:
                strength = rc_sections.strength_of_steel_nmm(steel, width, effective, concrete, rebar)
                worst = max(worst, abs(strength / (target * 1000.0) - 1.0))
            adequate = adequate and result["adequate"]
            faces[location][face] = {
                "moment_nm": moment, "combination": combination, "design_moment_nm": target,
                "governed_by": rule(moment, target), "steel_mm2": steel,
                "steel_ratio": None if steel is None else steel / (width * effective),
                "net_tensile_strain": result["net_tensile_strain"], "reduction_factor": result["reduction_factor"],
                "adequate": result["adequate"],
            }
    return faces, adequate, worst


def flexure(moments: dict, section: dict, materials: dict, cracking: float):
    floor = ZERO_RELATIVE * cracking
    needed = {location: {face: moments[location][face][0] > floor for face in FACES} for location in LOCATIONS}
    by_cracking = {location: {face: max(moments[location][face][0], rc_sections.CRACKING_MULTIPLE * cracking)
                              if needed[location][face] else 0.0 for face in FACES} for location in LOCATIONS}
    by_third = {location: {face: rc_sections.ONE_THIRD_MORE * moments[location][face][0] if needed[location][face] else 0.0
                           for face in FACES} for location in LOCATIONS}

    def cracking_rule(moment, target):
        return NONE if target == 0 else STRENGTH if target == moment else CRACKING

    def third_rule(moment, target):
        return NONE if target == 0 else ONE_THIRD

    lighter = any(needed[location][face] for location in LOCATIONS for face in FACES) and all(
        by_third[location][face] <= by_cracking[location][face] for location in LOCATIONS for face in FACES)
    faces, adequate, worst = sized(moments, by_third if lighter else by_cracking, third_rule if lighter else cracking_rule,
                                   section, materials)
    return faces, ONE_THIRD if lighter else CRACKING, adequate, worst


def shear(forces: dict, section: dict, materials: dict) -> dict:
    result = {}
    for end in ENDS:
        force, combination = forces[end]
        row = rc_sections.shear_steel(force, section["width_mm"], section["effective_depth_mm"],
                                      materials["concrete_strength_mpa"], materials["stirrup_yield_mpa"])
        result[end] = {"shear_n": force, "combination": combination, **row}
    return result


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


def design(beams: list, model: dict, materials, cases: dict, totals: dict, combos: list, seismic=None) -> dict:
    import numpy as np

    materials = rc_sections.read_materials(materials, model["beam_depth_m"] * 1000.0)
    section = section_values(model, materials)
    values = material_values(section, materials)
    directions = [beam["direction"] for beam in beams]
    nothing = np.zeros(len(beams))
    prepared = {case: components(array, totals.get(case, nothing), directions) for case, array in cases.items()}
    table = envelope(prepared, None if seismic is None else seismic_components(seismic), combos)
    rows, worst = [], 0.0
    for index in range(len(beams)):
        demand = demands(table, index)
        faces, rule, bending, error = flexure(demand["flexure"], section, materials, values["cracking_moment_nm"])
        ends = shear(demand["shear"], section, materials)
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
    }


def design_csv(beams: list, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "check", "location", "face", "demand",
                     "demand_unit", "combination", "design_demand", "governed_by", "required", "required_unit", "steel_ratio",
                     "net_tensile_strain", "reduction_factor", "stirrup_spacing_limit_mm", "adequate", "deep_beam"))

    def shown(value):
        return "" if value is None else value

    for beam, row in zip(beams, block["beams"], strict=True):
        place = member_forces.member_place("beams", beam)
        deep = "yes" if row["deep"] else "no"
        for location in LOCATIONS:
            for face in FACES:
                entry = row["flexure"][location][face]
                writer.writerow((*place, "flexure", location, face, entry["moment_nm"], "N·m", shown(entry["combination"]),
                                 entry["design_moment_nm"], entry["governed_by"], shown(entry["steel_mm2"]), "mm²",
                                 shown(entry["steel_ratio"]), shown(entry["net_tensile_strain"]),
                                 shown(entry["reduction_factor"]), "", "yes" if entry["adequate"] else "no", deep))
        for end in ENDS:
            entry = row["shear"][end]
            writer.writerow((*place, "shear", end, "", entry["shear_n"], "N", entry["combination"], entry["shear_n"],
                             entry["governed_by"], entry["stirrups_mm2_per_m"], "mm²/m", "", "", rc_sections.PHI_SHEAR,
                             shown(entry["spacing_limit_mm"]), "yes" if entry["adequate"] else "no", deep))
    return buffer.getvalue()
