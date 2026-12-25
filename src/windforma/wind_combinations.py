"""Strength design combinations of KDS 41 12 00 for the member forces of a frame under CFD wind loads and gravity loads."""

from math import isfinite

from . import load_combinations
from .load_combinations import DEAD, DESIGN_KEY, KEY, LIVE, ROOF_LIVE, WIND


MULTIPLIER = "wind_load_multiplier"
INPUTS = (*load_combinations.INPUTS, MULTIPLIER)
SOURCE = "static_member_forces_under_the_cfd_story_loads_times_the_multiplier"
COMBINATIONS = (
    ("1.7-1", {DEAD: 1.4}),
    ("1.7-2", {DEAD: 1.2, LIVE: 1.6, ROOF_LIVE: 0.5}),
    ("1.7-3", {DEAD: 1.2, ROOF_LIVE: 1.6, LIVE: 1.0}),
    ("1.7-3W", {DEAD: 1.2, ROOF_LIVE: 1.6, WIND: 0.5}),
    ("1.7-4", {DEAD: 1.2, WIND: 1.0, LIVE: 1.0, ROOF_LIVE: 0.5}),
    ("1.7-6", {DEAD: 0.9, WIND: 1.0}),
)
EQUATIONS = {"1.7-3W": "1.7-3"}


def read_inputs(values) -> dict:
    if not isinstance(values, dict) or set(values) != set(INPUTS):
        raise ValueError("Load combinations with wind need the live load, the roof live load, whether the floors are parking "
                         "or public assembly, and the multiplier that turns the CFD loads into the design wind load")
    gravity = load_combinations.read_gravity({key: values[key] for key in load_combinations.INPUTS})
    multiplier = values[MULTIPLIER]
    if type(multiplier) not in (int, float) or not isfinite(multiplier) or multiplier <= 0:
        raise ValueError("The multiplier of the CFD wind loads must be a finite number above zero")
    return {**gravity, MULTIPLIER: float(multiplier)}


def wind_forces(members: dict):
    import numpy as np

    columns = np.array([[row["axial_n"], row["shear_x_n"], row["shear_y_n"], row["torsion_nm"], *row["moment_bottom_xy_nm"],
                         *row["moment_top_xy_nm"]] for row in members["columns"]])
    beams = np.zeros((len(members["beams"]), 4))
    for index, row in enumerate(members["beams"]):
        along = 0 if row["direction"] == "x" else 1
        lever = (row["end_xy_m"][along] - row["start_xy_m"][along]) / 2 * row["shear_z_n"]
        middle = -(row["moment_start_nm"] - lever) if along == 0 else -(row["moment_start_nm"] + lever)
        beams[index] = (row["shear_z_n"], row["moment_start_nm"], row["moment_end_nm"], middle)
    return columns, beams


def envelope(members: dict, gravity: dict, multiplier: float):
    columns, beams = wind_forces(members)
    wind = {"columns": multiplier * columns, "beams": multiplier * beams}
    table = load_combinations.envelopes(gravity, dict.fromkeys(("columns", "beams")), gravity["live_load_factor"], COMBINATIONS,
                                        {WIND: wind})
    return wind, table


def design_block(members: dict, gravity: dict, multiplier: float) -> dict:
    _, table = envelope(members, gravity, multiplier)
    live = gravity["live_load_factor"]
    return {
        "code": load_combinations.CODE, "clause": load_combinations.CLAUSE, "live_load_factor": live,
        "reduced_live_limit_kn_m2": load_combinations.REDUCED_LIVE_LIMIT_KN_M2, MULTIPLIER: multiplier, "wind": SOURCE,
        "combinations": [{"equation": name, "clause_equation": EQUATIONS.get(name, name), "factors": terms,
                          "formula": load_combinations.formula(terms)}
                         for name, terms in load_combinations.factors(live, COMBINATIONS)],
        "stories": load_combinations.story_rows(members, table),
    }


def beam_inputs(members: dict, gravity: dict, multiplier: float, model: dict, totals: dict, frame_state: dict) -> dict:
    import numpy as np

    from . import joint_moments

    columns, beams = wind_forces(members)
    cases = {case: np.array(gravity["cases"][case]["beams"]) for case in load_combinations.STORED if case in gravity["cases"]}
    cases[WIND] = multiplier * beams
    combos = load_combinations.factors(gravity["live_load_factor"], COMBINATIONS)
    pressed = {case: np.array(gravity["cases"][case]["columns"]) for case in load_combinations.STORED if case in gravity["cases"]}
    pressed[WIND] = multiplier * columns
    return {"cases": cases, "totals": totals, "combos": combos, "seismic": None,
            "raises": joint_moments.raises(members["columns"], members["beams"], pressed, combos, frame_state, model)}


def beam_design(members: dict, gravity: dict, multiplier: float, model: dict, materials: dict, totals: dict,
                frame_state: dict) -> dict:
    from . import rc_beams

    inputs = beam_inputs(members, gravity, multiplier, model, totals, frame_state)
    return rc_beams.design(members["beams"], model, materials, inputs["cases"], totals, inputs["combos"], raises=inputs["raises"])


def column_design(members: dict, gravity: dict, multiplier: float, model: dict, materials: dict, bars: int, frame_state: dict) -> dict:
    import numpy as np

    from . import rc_columns

    columns, _ = wind_forces(members)
    cases = {case: np.array(gravity["cases"][case]["columns"]) for case in load_combinations.STORED if case in gravity["cases"]}
    cases[WIND] = multiplier * columns
    combos = load_combinations.factors(gravity["live_load_factor"], COMBINATIONS)
    return rc_columns.design(members["columns"], model, materials, bars, cases, combos, frame_state)


def combination_csv(report: dict) -> str:
    combos = report[DESIGN_KEY]
    wind, table = envelope(report["members"], report[KEY], combos[MULTIPLIER])
    return load_combinations.csv_text(report["members"], table, [row["equation"] for row in combos["combinations"]],
                                      "wind_design", wind)
