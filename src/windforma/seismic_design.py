"""Turn an elastic record suite or response spectrum result into the design values of KDS 41 17 00:2022."""

import csv
from io import StringIO
from math import fsum

from . import building_checks, cracked_sections, joint_moments, load_combinations, member_forces, rc_bars, rc_beams, rc_columns, rc_cutoffs, rc_joints, rc_sections
from .accidental_torsion import KEY as TORSION_KEY, SUITE_DRIFT_KEY
from .member_forces import AMPLIFIED_PART, KEY as MEMBERS_KEY, design_block, suite_design_block
from .time_history import AXES, GRAVITY_M_S2, PERMANENT_KEY


CODE = "KDS 41 17 00:2022"
KEY = "seismic_design"
BUILDING_KEY = "building_checks"
TIME_HISTORY, RESPONSE_SPECTRUM = "linear_time_history", "response_spectrum"
FEWEST_RECORDS = 3
MODAL_MASS_SHARE = 0.9
CLOSE_PERIODS = 0.25
SHEAR_SHARE = 0.85
LEAST_COEFFICIENT = 0.01
LEAST_COEFFICIENT_FACTOR = 0.044
STABILITY_CAP = 0.25
STABILITY_NUMERATOR = 0.5
STABILITY_NEGLIGIBLE = 0.10
CODE_LONG_PERIOD_S = 5.0
CODE_PERIOD_FACTORS = (0.2, 1.5)
RECORDED_LEVEL = {1: 0.9, 2: 1.17}
LEVEL_TOLERANCE = 1e-9
SPECTRUM_DAMPING = 0.05
HEIGHT_TOLERANCE_M = 1e-6
CONCRETE = {"period_coefficient": 0.0466, "period_exponent": 0.9}
STEEL = {"period_coefficient": 0.0724, "period_exponent": 0.8}
SYSTEMS = {
    "rc_special_moment_frame": {"name": "Reinforced concrete special moment frame", "row": "3-h",
                                "response_modification": 8.0, "deflection_amplification": 5.5, **CONCRETE},
    "rc_intermediate_moment_frame": {"name": "Reinforced concrete intermediate moment frame", "row": "3-i",
                                     "response_modification": 5.0, "deflection_amplification": 4.5, **CONCRETE},
    "rc_ordinary_moment_frame": {"name": "Reinforced concrete ordinary moment frame", "row": "3-j",
                                 "response_modification": 3.0, "deflection_amplification": 2.5, "height_limit_m": {"D": 30.0}, **CONCRETE},
    "steel_special_moment_frame": {"name": "Steel special moment frame", "row": "3-a",
                                   "response_modification": 8.0, "deflection_amplification": 5.5, **STEEL},
    "steel_intermediate_moment_frame": {"name": "Steel intermediate moment frame", "row": "3-b",
                                        "response_modification": 4.5, "deflection_amplification": 4.0, **STEEL},
    "steel_ordinary_moment_frame": {"name": "Steel ordinary moment frame", "row": "3-c",
                                    "response_modification": 3.5, "deflection_amplification": 3.0, **STEEL},
}
CONCRETE_SYSTEMS = tuple(key for key in SYSTEMS if key.startswith("rc_"))
CLASSES = {
    "special": {"name": "Special", "importance_factor": 1.5, "allowable_drift_ratio": 0.010},
    "i": {"name": "I", "importance_factor": 1.2, "allowable_drift_ratio": 0.015},
    "ii": {"name": "II", "importance_factor": 1.0, "allowable_drift_ratio": 0.020},
}
PERIOD_LIMITS = ((0.1, 1.7), (0.15, 1.6), (0.2, 1.5), (0.3, 1.4), (0.4, 1.4))
CATEGORY_KEY = "seismic_design_category"
CATEGORY_LIMITS_G = {"short_period": (0.17, 0.33, 0.50), "one_second": (0.07, 0.14, 0.20)}
CATEGORIES = {"special": "ACDD", "i": "ABCD", "ii": "ABCD"}
BEAM_RULES = {"rc_ordinary_moment_frame": None, "rc_intermediate_moment_frame": rc_beams.INTERMEDIATE,
              "rc_special_moment_frame": rc_beams.SPECIAL}
AMPLIFIED_CATEGORIES = ("C", "D")


def read_design(values) -> dict:
    if not isinstance(values, dict) or set(values) != {"system", "seismic_class"}:
        raise ValueError("Design values need the structural system and the seismic class")
    if values["system"] not in SYSTEMS:
        raise ValueError(f"Choose the structural system from: {', '.join(SYSTEMS)}")
    if values["seismic_class"] not in CLASSES:
        raise ValueError(f"Choose the seismic class from: {', '.join(CLASSES)}")
    return {"system": values["system"], "seismic_class": values["seismic_class"]}


def check_building(model: dict, design: dict | None, materials: dict | None, names: list) -> dict | None:
    if design is None:
        return None
    if design["system"] not in CONCRETE_SYSTEMS:
        building_checks.check_steel_modulus(model["youngs_modulus_pa"])
        return None
    return building_checks.check_concrete_building(model, model["story_heights_m"], model.get(PERMANENT_KEY, model["story_mass_kg"]), names,
                                                   None if materials is None else materials["concrete_strength_mpa"])


def beam_rules(system: str):
    if system not in BEAM_RULES:
        raise ValueError("The beam design sizes reinforcement, so it needs a reinforced concrete moment frame. Choose one, "
                         "or leave the beam design out")
    return BEAM_RULES[system]


def beam_inputs(report: dict, model: dict, totals: dict, frame_state: dict) -> dict:
    design, gravity = report[KEY], report[load_combinations.KEY]
    members = design[MEMBERS_KEY]
    seismic, _ = load_combinations.seismic_forces(report, members["force_factor"], members["torsion"] == AMPLIFIED_PART,
                                                  members[CATEGORY_KEY])
    cases = load_combinations.member_values(gravity["cases"], "beams")
    combos = load_combinations.combinations_of(report[load_combinations.KEY])
    columns, lateral = column_forces(report)
    raises = joint_moments.raises(report[MEMBERS_KEY]["columns"], report[MEMBERS_KEY]["beams"], columns, combos, frame_state, model,
                                  lateral)
    return {"cases": cases, "totals": totals, "combos": combos, "seismic": seismic["beams"], "raises": raises}


def beam_design(report: dict, model: dict, materials, totals: dict, frame_state: dict) -> dict:
    inputs = beam_inputs(report, model, totals, frame_state)
    return rc_beams.design(report[MEMBERS_KEY]["beams"], model, materials, inputs["cases"], totals, inputs["combos"], inputs["seismic"],
                           beam_rules(report[KEY]["system"]["key"]), inputs["raises"])


def read_beam_materials(model: dict, design, gravity_loads, materials, column_bars=None) -> dict:
    if design is None or gravity_loads is None:
        raise ValueError("A beam design needs the load combinations: choose the structural system and the seismic class, "
                         "and give the live load")
    if beam_rules(design["system"]) == rc_beams.SPECIAL and column_bars is None:
        raise ValueError("A special moment frame is designed as a whole, with columns stronger than its beams (KDS 14 20 80, 4.5.2): "
                         "give the number of main bars along each column face as well")
    return rc_sections.read_materials(materials, model["beam_depth_m"] * 1000.0)


def add_beam_design(report: dict, model: dict, materials: dict, totals: dict, frame_state: dict) -> None:
    block = beam_design(report, model, materials, totals, frame_state)
    report["errors"][rc_beams.ERROR] = block["strength_relative"]
    report["checks"][rc_beams.CHECK] = block["strength_relative"] <= rc_beams.ROUND_TRIP_LIMIT
    report["verified"] = all(report["checks"].values())
    report["tolerances"] = {**report["tolerances"], rc_beams.ERROR: rc_beams.ROUND_TRIP_LIMIT}
    report[rc_beams.KEY] = block


def column_forces(report: dict) -> tuple:
    members, gravity = report[KEY][MEMBERS_KEY], report[load_combinations.KEY]
    result = member_forces.design_forces(report[MEMBERS_KEY], members["force_factor"], members["torsion"] == AMPLIFIED_PART,
                                         members[CATEGORY_KEY])
    cases = load_combinations.member_values(gravity["cases"], "columns")
    return cases, member_forces.lateral_sets(result, "columns")


def column_design(report: dict, model: dict, materials: dict, bars: int, frame_state: dict) -> dict:
    design = report[KEY]
    cases, lateral = column_forces(report)
    combos = load_combinations.combinations_of(report[load_combinations.KEY])
    return rc_columns.design(report[MEMBERS_KEY]["columns"], model, materials, bars, cases, combos, frame_state,
                             lateral, beam_rules(design["system"]["key"]))


def add_column_design(report: dict, model: dict, materials: dict, bars: int, frame_state: dict) -> None:
    rc_columns.add_to(report, column_design(report, model, materials, bars, frame_state))


def joint_design(report: dict, model: dict, frame_state: dict) -> dict:
    cases, lateral = column_forces(report)
    combos = load_combinations.combinations_of(report[load_combinations.KEY])
    members = report[MEMBERS_KEY]
    return rc_joints.design(members["columns"], members["beams"], model, report[rc_beams.KEY], frame_state["heights_m"],
                            report.get(rc_columns.KEY), rc_columns.axial_range(cases, combos, lateral), report[KEY]["directions"])


def add_joint_design(report: dict, model: dict, frame_state: dict) -> None:
    rc_joints.add_to(report, joint_design(report, model, frame_state))


def bar_layout(report: dict, model: dict, frame_state: dict, choices, frame=None) -> tuple:
    cases, lateral = column_forces(report)
    combos = load_combinations.combinations_of(report[load_combinations.KEY])
    members, span = report[MEMBERS_KEY], None
    if frame is not None:
        loads = report[load_combinations.KEY]["floor_load_n_m2"]
        span = rc_cutoffs.span_state(beam_inputs(report, model, load_combinations.beam_totals(frame, loads), frame_state), frame, loads,
                                     members["beams"], model, report[rc_beams.KEY])
    return rc_bars.design(members["columns"], members["beams"], model, report[rc_beams.KEY], report[rc_joints.KEY],
                          frame_state["heights_m"], report.get(rc_columns.KEY), rc_columns.axial_range(cases, combos, lateral),
                          report[KEY]["directions"], choices, span), span


def add_bar_layout(report: dict, model: dict, frame_state: dict, choices, frame) -> None:
    rc_bars.add_to(report, *bar_layout(report, model, frame_state, choices, frame))


def cutoff_csv(report: dict) -> str:
    return rc_cutoffs.cutoff_csv(report[MEMBERS_KEY]["beams"], report[rc_bars.KEY])


def beam_bar_csv(report: dict) -> str:
    return rc_bars.beam_csv(report[MEMBERS_KEY]["beams"], report[rc_beams.KEY], report[rc_bars.KEY])


def column_bar_csv(report: dict) -> str:
    return rc_bars.column_csv(report[MEMBERS_KEY]["columns"], report[rc_columns.KEY], report[rc_bars.KEY])


def joint_csv(report: dict) -> str:
    return rc_joints.design_csv(report[MEMBERS_KEY]["columns"], report[rc_joints.KEY])


def column_csv(report: dict) -> str:
    return rc_columns.design_csv(report[MEMBERS_KEY]["columns"], report[rc_columns.KEY])


def beam_csv(report: dict) -> str:
    return rc_beams.design_csv(report[MEMBERS_KEY]["beams"], report[rc_beams.KEY])


def require_suite(target, count: int) -> None:
    if target is None:
        raise ValueError("Design values need the design spectrum: enter SDS, SD1 and TL")
    if count < FEWEST_RECORDS:
        raise ValueError(f"Design values need at least {FEWEST_RECORDS} records; this suite has {count}")


def approximate_period(system: dict, height_m: float) -> float:
    return system["period_coefficient"] * height_m ** system["period_exponent"]


def period_limit_coefficient(sd1_g: float) -> float:
    (low, first), *_, (high, last) = PERIOD_LIMITS
    if sd1_g <= low:
        return first
    if sd1_g >= high:
        return last
    for (left, upper), (right, lower) in zip(PERIOD_LIMITS, PERIOD_LIMITS[1:]):
        if sd1_g <= right:
            return upper + (lower - upper) * (sd1_g - left) / (right - left)
    return last


def response_coefficient(sds_g: float, sd1_g: float, long_period_s: float, period_s: float, reduction: float,
                         importance: float) -> tuple[float, str]:
    plateau = sds_g / reduction
    if period_s <= long_period_s:
        ceiling, equation = sd1_g / (reduction * period_s), "7.2-3"
    else:
        ceiling, equation = sd1_g * long_period_s / (reduction * period_s ** 2), "7.2-4"
    value, governing = (plateau, "7.2-2") if plateau <= ceiling else (ceiling, equation)
    least = max(LEAST_COEFFICIENT_FACTOR * sds_g * importance, LEAST_COEFFICIENT)
    return (least, "7.2-5") if value < least else (value, governing)


def design_category(sds_g: float, sd1_g: float, seismic_class: str) -> dict:
    letters = CATEGORIES[seismic_class]
    short, one_second = (letters[sum(value >= limit for limit in CATEGORY_LIMITS_G[key])]
                         for key, value in (("short_period", sds_g), ("one_second", sd1_g)))
    return {"short_period": short, "one_second": one_second, "governing": max(short, one_second)}


def conditions(summary: dict, axes) -> list[dict]:
    target = summary["spectrum_scaling"]["target"]
    level = RECORDED_LEVEL[len(axes)]
    factors = [target["lower_period_factor"], target["upper_period_factor"]]
    rows = [
        {"key": "scaling_level", "met": target["required_ratio"] >= level - LEVEL_TOLERANCE,
         "required_ratio": target["required_ratio"], "code_ratio": level},
        {"key": "scaling_range", "met": factors[0] <= CODE_PERIOD_FACTORS[0] and factors[1] >= CODE_PERIOD_FACTORS[1],
         "period_factors": factors, "code_period_factors": list(CODE_PERIOD_FACTORS)},
        {"key": "long_period", "met": target["long_period_s"] == CODE_LONG_PERIOD_S,
         "long_period_s": target["long_period_s"], "code_long_period_s": CODE_LONG_PERIOD_S},
    ]
    if len(axes) == 2:
        rows.append({"key": "components_exchanged", "met": bool(summary["statistic"].get("components_exchanged"))})
    ratio = summary["model"]["damping_ratio"]
    rows.append({"key": "damping", "met": ratio <= SPECTRUM_DAMPING + LEVEL_TOLERANCE, "damping_ratio": ratio,
                 "spectrum_damping_ratio": SPECTRUM_DAMPING})
    if TORSION_KEY in summary:
        rows.append({"key": TORSION_KEY, "met": True})
    rows.append(second_order_condition(summary))
    return rows


def weight_acts(report: dict) -> bool:
    if "p_delta" not in report:
        return False
    own = fsum(level["mass_kg"] for level in report["levels"]) * GRAVITY_M_S2
    permanent = report["model"].get(PERMANENT_KEY)
    own = own if permanent is None else fsum(permanent) * GRAVITY_M_S2
    return report["p_delta"]["total_load_n"] >= own * (1 - LEVEL_TOLERANCE)


def second_order_condition(report: dict) -> dict:
    acts, carried = weight_acts(report), bool(report.get("p_delta", {}).get("includes_live_load"))
    return {"key": "second_order", "met": acts and carried, "weight_acts": acts, "live_load_acts": carried}


def shared_conditions(report: dict, design: dict, category: str, height: float, axes) -> list[dict]:
    system = SYSTEMS[design["system"]]
    limit = system.get("height_limit_m", {}).get(category)
    rows = [{"key": "both_directions", "met": len(axes) == len(AXES), "directions": list(axes)},
            {"key": "system_height", "met": limit is None or height <= limit + HEIGHT_TOLERANCE_M, "category": category, "height_m": height,
             "limit_m": limit}]
    if design["system"] in CONCRETE_SYSTEMS:
        rows.append({"key": cracked_sections.KEY, "met": cracked_sections.KEY in report})
    else:
        rows += [{"key": "solid_sections", "met": False}, {"key": "panel_zones", "met": False}]
    rows += building_checks.conditions(report.get(BUILDING_KEY, {}))
    weight = report.get(load_combinations.KEY, {}).get("seismic_weight")
    if weight is not None:
        rows.append({"key": "seismic_weight", "met": weight["met"], **{key: weight[key] for key in ("asked_n_m2", "counted_n_m2")}})
    return rows


def spectrum_conditions(report: dict, axes) -> list[dict]:
    spectrum, combination, directions = report["spectrum"], report["combination"], report["directions"]
    return [
        {"key": "modal_mass", "met": all(directions[axis]["mass_ratio"] >= MODAL_MASS_SHARE - LEVEL_TOLERANCE for axis in axes),
         "mass_ratio": {axis: directions[axis]["mass_ratio"] for axis in axes}, "code_ratio": MODAL_MASS_SHARE,
         "modes_for_code_ratio": {axis: directions[axis]["modes_for_code_mass"] for axis in axes},
         "mode_count": combination["mode_count"]},
        {"key": "combination", "met": combination["rule"] == "cqc" or not combination["close_modes"],
         "rule": combination["rule"], "close_modes": combination["close_modes"], "close_within": CLOSE_PERIODS},
        {"key": "spectrum_level", "met": all(directions[axis]["spectrum_scale"] >= 1 - LEVEL_TOLERANCE for axis in axes),
         "scale": {axis: directions[axis]["spectrum_scale"] for axis in axes}},
        {"key": "long_period", "met": spectrum["long_period_s"] == CODE_LONG_PERIOD_S,
         "long_period_s": spectrum["long_period_s"], "code_long_period_s": CODE_LONG_PERIOD_S},
        {"key": TORSION_KEY, "met": True},
        second_order_condition(report),
    ]


def stability(second_order: dict, axes, amplification: float) -> dict:
    rows = [{"id": story["id"], "coefficient": {axis: story["stability_coefficient"][axis] for axis in axes}}
            for story in second_order["stories"]]
    value, story, axis = max((row["coefficient"][axis], row["id"], axis) for row in rows for axis in axes)
    limit = min(STABILITY_NUMERATOR / amplification, STABILITY_CAP)
    return {"stories": rows, "largest": {"value": value, "story": story, "axis": axis}, "negligible_below": STABILITY_NEGLIGIBLE,
            "limit": limit, "within": value <= limit}


def softer_frame(report: dict, design: dict) -> dict | None:
    return report.get(cracked_sections.KEY) if design["system"] in CONCRETE_SYSTEMS else None


def code_values(design: dict, source: dict, target: dict, report: dict, elastic: dict, stories, checks, torsion=None) -> dict:
    levels, cracked = report["levels"], softer_frame(report, design)
    second_order = (cracked or report).get("p_delta") if "p_delta" in report else None
    system, grade = SYSTEMS[design["system"]], CLASSES[design["seismic_class"]]
    modification, amplification = system["response_modification"], system["deflection_amplification"]
    importance = grade["importance_factor"]
    reduction = modification / importance
    displacement_factor = amplification / modification
    weight = GRAVITY_M_S2 * fsum(level["mass_kg"] for level in levels)
    height = fsum(level["height_m"] for level in levels)
    approximate = approximate_period(system, height)
    limit = period_limit_coefficient(target["sd1_g"])
    directions = {}
    for axis, response in elastic.items():
        computed = response["period_s"]
        period = min(computed, limit * approximate)
        coefficient, equation = response_coefficient(target["sds_g"], target["sd1_g"], target["long_period_s"], period,
                                                     reduction, importance)
        static = coefficient * weight
        reduced = response["base_shear_n"] / reduction
        correction = max(1.0, SHEAR_SHARE * static / reduced)
        directions[axis] = {
            "computed_period_s": computed, "design_period_s": period, "period_limited": computed > limit * approximate,
            "seismic_response_coefficient": coefficient, "governing_equation": equation, "static_base_shear_n": static,
            "elastic_base_shear_n": response["base_shear_n"], "reduced_base_shear_n": reduced, "correction_factor": correction,
            "design_base_shear_n": reduced * correction,
            "design_overturning_moment_nm": response["overturning_moment_nm"] / reduction * correction,
        }
    allowable = grade["allowable_drift_ratio"]
    rows, governing, uncracked = [], None, 0.0
    for level, story in zip(levels, stories, strict=True):
        row = {"id": level["id"], "z_m": level["z_m"], "design_story_shear_n": {}, "design_displacement_m": {},
               "design_drift_ratio": {}, "drift_utilization": {}}
        if torsion is not None:
            row["design_torsional_moment_nm"] = {axis: story["torsional_moment_nm"][axis] / reduction
                                                 * directions[axis]["correction_factor"] for axis in elastic}
        for axis in elastic:
            row["design_story_shear_n"][axis] = story["story_shear_n"][axis] / reduction * directions[axis]["correction_factor"]
            row["design_displacement_m"][axis] = story["displacement_m"][axis] * displacement_factor
            drift = story["drift_ratio"][axis] * displacement_factor
            uncracked = max(uncracked, story["uncracked_drift_ratio"][axis] * displacement_factor)
            row["design_drift_ratio"][axis] = drift
            row["drift_utilization"][axis] = drift / allowable
            if governing is None or drift > governing["design_drift_ratio"]:
                governing = {"id": level["id"], "axis": axis, "design_drift_ratio": drift}
        rows.append(row)
    block = {
        "code": CODE, "system": {"key": design["system"], **system},
        "seismic_class": {"key": design["seismic_class"], **grade}, **source,
        CATEGORY_KEY: design_category(target["sds_g"], target["sd1_g"], design["seismic_class"]),
        "effective_weight_n": weight, "height_m": height, "approximate_period_s": approximate,
        "period_limit_coefficient": limit, "period_limit_s": limit * approximate, "base_shear_share": SHEAR_SHARE,
        "force_factor": 1 / reduction, "displacement_factor": displacement_factor,
        "directions": directions, "levels": rows,
        "drift": {"allowable_ratio": allowable, "governing": governing,
                  "within": governing["design_drift_ratio"] <= allowable},
    }
    block["conditions"] = checks + shared_conditions(report, design, block[CATEGORY_KEY]["governing"], height, list(elastic))
    if cracked:
        block[cracked_sections.KEY] = {**cracked_sections.basis(), "fundamental_period_s": cracked["fundamental_period_s"],
                                       "uncracked": uncracked}
    if torsion is not None:
        block[TORSION_KEY] = torsion
    if second_order is not None:
        block["stability"] = {**stability(second_order, list(elastic), amplification),
                              **({"includes_live_load": True} if report["p_delta"].get("includes_live_load") else {})}
    return block


def design_values(summary: dict, design: dict) -> dict:
    design = read_design(design)
    scaling = summary.get("spectrum_scaling")
    count = summary["statistic"]["record_count"]
    require_suite(scaling, count)
    axes = [axis for axis in AXES if axis in summary["model"]["record_scale"]]
    cracked = softer_frame(summary, design)
    elastic = {axis: {"period_s": scaling["fundamental_period_s"][axis], "base_shear_n": summary["floor_force_base_shear_n"][axis]["design"],
                      "overturning_moment_nm": summary["overturning_moment_nm"][axis]["design"]} for axis in axes}
    stories = [{"story_shear_n": {axis: level["peak_story_shear_n"][axis]["design"] for axis in axes},
                "displacement_m": {axis: softer["peak_displacement_m"][axis]["design"] for axis in axes},
                "drift_ratio": {axis: softer["peak_drift_ratio"][axis]["design"] for axis in axes},
                "uncracked_drift_ratio": {axis: (level.get(SUITE_DRIFT_KEY, {}).get(axis) or {"value": level["peak_drift_ratio"][axis]["design"]})
                                          ["value"] for axis in axes}}
               for level, softer in zip(summary["levels"], cracked["levels"] if cracked else summary["levels"], strict=True)]
    source = {"method": TIME_HISTORY, "statistic": summary["statistic"]["rule"], "record_count": count}
    torsion = None
    if TORSION_KEY in summary:
        drifts = [level["drift_ratio"] for level in cracked["levels"]] if cracked else [level[SUITE_DRIFT_KEY] for level in summary["levels"]]
        torsion = with_torsion(summary[TORSION_KEY], stories, drifts, axes,
                               design_category(scaling["target"]["sds_g"], scaling["target"]["sd1_g"], design["seismic_class"]),
                               cracked and cracked[TORSION_KEY])
    block = code_values(design, source, scaling["target"], summary, elastic, stories, conditions(summary, axes), torsion)
    if MEMBERS_KEY in summary:
        category = block[CATEGORY_KEY]["governing"]
        amplified = bool(torsion and torsion["amplified"])
        block[MEMBERS_KEY] = suite_design_block(
            summary, block["force_factor"], {axis: row["correction_factor"] for axis, row in block["directions"].items()},
            amplified, category)
        if load_combinations.KEY in summary:
            block[load_combinations.DESIGN_KEY] = load_combinations.design_block(
                summary, block[MEMBERS_KEY]["force_factor"], amplified, category)
    return block


def with_torsion(twist, stories, drifts, axes, category, cracked=None):
    counted = category["governing"] in AMPLIFIED_CATEGORIES
    swaying = cracked or twist
    amplified, drift_amplified = twist["irregular"] and counted, swaying["irregular"] and counted
    moment = "amplified_torsional_moment_nm" if amplified else "torsional_moment_nm"
    for k, (story, drift) in enumerate(zip(stories, drifts, strict=True)):
        rows = {axis: twist["directions"][axis]["stories"][k] for axis in axes}
        swayed = {axis: swaying["directions"][axis]["stories"][k] for axis in axes}
        if amplified:
            story["uncracked_drift_ratio"] = {axis: rows[axis]["amplified_drift_ratio"]["value"] for axis in axes}
        story["drift_ratio"] = {axis: (swayed[axis]["amplified_drift_ratio"] if drift_amplified else drift[axis])["value"] for axis in axes}
        story["torsional_moment_nm"] = {axis: rows[axis][moment] for axis in axes}
    frames = [twist, swaying] if cracked else [twist]
    return {
        "irregular": any(frame["irregular"] for frame in frames), "amplified": amplified, "drift_amplified": drift_amplified,
        "eccentricity_m": {axis: twist["directions"][axis]["eccentricity_m"] for axis in axes},
        "largest_ratio": max(({"axis": axis, **frame["directions"][axis]["largest_ratio"]} for frame in frames for axis in axes),
                             key=lambda row: row["value"]),
        "largest_amplification": max([1.0, *(row["amplification_factor"] for frame, used in zip(frames, (amplified, drift_amplified))
                                             if used for axis in axes for row in frame["directions"][axis]["stories"])]),
    }


def spectrum_design_values(report: dict, design: dict) -> dict:
    design = read_design(design)
    directions = report["directions"]
    cracked = softer_frame(report, design)
    elastic = {axis: {"period_s": row["fundamental_period_s"], "base_shear_n": row["floor_force_base_shear_n"],
                      "overturning_moment_nm": row["overturning_moment_nm"]} for axis, row in directions.items()}
    spectrum, axes = report["spectrum"], list(directions)
    swaying = (cracked or report)["levels"]
    stories = [{"story_shear_n": level["story_shear_n"], "displacement_m": softer["displacement_m"],
                "uncracked_drift_ratio": {axis: level["drift_ratio"][axis]["value"] for axis in axes}}
               for level, softer in zip(report["levels"], swaying, strict=True)]
    torsion = with_torsion(report[TORSION_KEY], stories, [level["drift_ratio"] for level in swaying], axes,
                           design_category(spectrum["sds_g"], spectrum["sd1_g"], design["seismic_class"]), cracked and cracked[TORSION_KEY])
    source = {"method": RESPONSE_SPECTRUM, "combination": report["combination"]["rule"],
              "mode_count": report["combination"]["mode_count"]}
    block = code_values(design, source, spectrum, report, elastic, stories, spectrum_conditions(report, list(directions)), torsion)
    if MEMBERS_KEY in report:
        factors = {axis: block["force_factor"] * row["correction_factor"] for axis, row in block["directions"].items()}
        block[MEMBERS_KEY] = design_block(report, factors, torsion["amplified"], block[CATEGORY_KEY]["governing"])
        if load_combinations.KEY in report:
            block[load_combinations.DESIGN_KEY] = load_combinations.design_block(
                report, factors, torsion["amplified"], block[CATEGORY_KEY]["governing"])
    return block


def design_csv(summary: dict) -> str:
    block = summary[KEY]
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    twisted = TORSION_KEY in block
    writer.writerow(("story_id", "top_z_m", "direction", "design_story_shear_n", "design_displacement_m", "design_drift_ratio",
                     "allowable_drift_ratio", "drift_utilization", *(("design_accidental_torsional_moment_nm",) if twisted else ())))
    for level in block["levels"]:
        for axis in block["directions"]:
            writer.writerow((level["id"], level["z_m"], axis, level["design_story_shear_n"][axis],
                             level["design_displacement_m"][axis], level["design_drift_ratio"][axis],
                             block["drift"]["allowable_ratio"], level["drift_utilization"][axis],
                             *((level["design_torsional_moment_nm"][axis],) if twisted else ())))
    return buffer.getvalue()
