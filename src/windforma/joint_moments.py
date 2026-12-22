"""Raised column end moments of a story that sways, shared among the beams of each joint by KDS 14 20 20, 4.4.7 (5)."""

from . import load_combinations, rc_columns
from .member_forces import COLUMN_FORCES
from .rc_sections import FLEXURE_CODE


CLAUSE = "4.4.7 (5)"
SHARED_BY = "beam_stiffness_with_equal_sections"
RAISE_LIMIT = rc_columns.SECOND_ORDER_LIMIT
BELOW = [COLUMN_FORCES.index(name) for name in ("moment_y_top_nm", "moment_x_top_nm")]
ABOVE = [COLUMN_FORCES.index(name) for name in ("moment_y_bottom_nm", "moment_x_bottom_nm")]


def span(beam: dict) -> float:
    along = 0 if beam["direction"] == "x" else 1
    return beam["end_xy_m"][along] - beam["start_xy_m"][along]


def joints(columns: list, beams: list) -> dict:
    import numpy as np

    stories = list(dict.fromkeys(column["story"] for column in columns))
    found = {(stories.index(column["story"]), column["x_m"], column["y_m"]): index for index, column in enumerate(columns)}
    ends = [[(stories.index(beam["level"]), *beam[place]) for place in ("start_xy_m", "end_xy_m")] for beam in beams]
    stiffness = {}
    for beam, places in zip(beams, ends, strict=True):
        for place in places:
            key = (beam["direction"], place)
            stiffness[key] = stiffness.get(key, 0.0) + 1.0 / span(beam)
    return {
        "stories": stories, "axis": np.array([rc_columns.AXES.index(beam["direction"]) for beam in beams]),
        "span": np.array([span(beam) for beam in beams]), "sense": np.array([1.0 if beam["direction"] == "x" else -1.0 for beam in beams]),
        "below": np.array([[found[place] for place in places] for places in ends]),
        "above": np.array([[found.get((place[0] + 1, *place[1:]), -1) for place in places] for places in ends]),
        "share": np.array([[1.0 / span(beam) / stiffness[beam["direction"], place] for place in places]
                           for beam, places in zip(beams, ends, strict=True)]),
    }


def sway_factors(cases: dict, combos: list, frame_state: dict, model: dict) -> tuple:
    import numpy as np

    table = rc_columns.cases_of(cases, combos, [(None, np.zeros_like(cases[load_combinations.DEAD]))])
    state = rc_columns.sway_state(table, frame_state, model)
    names = np.array(table["names"])
    return tuple({name: state[key][names == name].max(axis=0) for name, _ in combos} for key in ("sway_factor", "index"))


def shared(layout: dict, columns, factors, signed: bool):
    import numpy as np

    columns = np.asarray(columns, dtype=float)
    if not signed:
        columns = np.abs(columns)
    more = np.minimum(factors, RAISE_LIMIT) - 1.0
    axis, below, above = layout["axis"][:, None], layout["below"], layout["above"]
    raised = more[below, axis] * columns[below, np.array(BELOW)[axis]]
    raised = raised + np.where(above >= 0, more[above, axis] * columns[above, np.array(ABOVE)[axis]], 0.0)
    start, end = (layout["share"] * raised).T
    if signed:
        return np.column_stack((-layout["sense"] * (start + end) / layout["span"], -start, -end, (start - end) / 2.0))
    return np.column_stack(((start + end) / layout["span"], start, end, np.abs(start - end) / 2.0))


def raises(columns: list, beams: list, cases: dict, combos: list, frame_state: dict, model: dict, lateral_sets=()) -> dict:
    import numpy as np

    layout = joints(columns, beams)
    factors, index = sway_factors(cases, combos, frame_state, model)
    extra = {}
    for name, terms in combos:
        if load_combinations.SEISMIC in terms:
            extra[name] = np.max([shared(layout, values, factors[name], False) for _, values in lateral_sets], axis=0)
        elif load_combinations.WIND in terms:
            extra[name] = shared(layout, cases[load_combinations.WIND], factors[name], True)
    stories = np.array(frame_state["stories"])
    rows = []
    for level, story in enumerate(layout["stories"]):
        here = stories == level
        rows.append({"id": story, **{key: {axis: max(float(values[name][here, k].max()) for name in extra)
                                           for k, axis in enumerate(rc_columns.AXES)}
                                     for key, values in (("stability_index", index), ("sway_factor", factors))}})
    return {"extra": extra, "block": {
        "code": FLEXURE_CODE, "clause": CLAUSE, "shared_by": SHARED_BY, "raise_limit": RAISE_LIMIT,
        "sway_flexibility_per_n": frame_state["flexibility"], "stories": rows,
        "beyond_limit": [row["id"] for row in rows if max(row["sway_factor"].values()) > RAISE_LIMIT
                         or max(row["stability_index"].values()) >= 1.0]}}
