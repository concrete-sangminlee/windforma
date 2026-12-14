"""Add the accidental torsion of KDS 41 17 00:2022 to the story shears of a rigid-diaphragm frame."""

from math import hypot, sqrt
from typing import NamedTuple

from .frame_analysis import drift_fields


KEY = "accidental_torsion"
CODE = "KDS 41 17 00:2022"
AXES = ("x", "y")
ECCENTRICITY_PERCENT = 5
IRREGULAR_ABOVE = 1.2
LARGEST_AMPLIFICATION = 3.0
EQUAL_EDGES_RELATIVE = 1e-9
MODES_PART = "combined_modes"
RECORDS_PART = "records"
SUITE_DRIFT_KEY = "drift_ratio_with_accidental_torsion"


class Torsion(NamedTuple):
    block: dict
    drift: list
    cases: tuple


def amplification(ratio: float) -> float:
    return min(max((ratio / IRREGULAR_ABOVE) ** 2, 1.0), LARGEST_AMPLIFICATION)


def floor_values(story_values):
    import numpy as np

    values = np.asarray(story_values, dtype=float)
    return values - np.append(values[1:], 0.0)


def end_displacements(frame, d, state):
    turn = state[:, 2] * frame.plan[1 - d] / 2 * (1 if d == 0 else -1)
    return state[:, d] + turn, state[:, d] - turn


def displacement_ratio(frame, d, sway, twist):
    import numpy as np

    worst = np.zeros(len(sway))
    for sense in (1.0, -1.0):
        first, second = end_displacements(frame, d, sway + sense * twist)
        largest, mean = np.maximum(np.abs(first), np.abs(second)), np.abs(first + second) / 2
        if np.any(mean <= largest * 1e-9):
            raise ValueError("A floor turns without moving along the seismic force, so the torsional irregularity ratio of "
                             "KDS 41 17 00 Table 5.3-1 cannot be formed. Check the column lines of the frame.")
        worst = np.maximum(worst, largest / mean)
    return worst


def torque_loads(count, story_moments):
    import numpy as np

    loads = np.zeros(3 * count)
    loads[2::3] = floor_values(story_moments)
    return loads


def plan_edges(frame, axis, values):
    lines = frame.ys if axis == "x" else frame.xs
    return [(lines[0], list(values)), (lines[-1], list(values))]


def edge_drift(frame, axis, base_edges, twist, part=MODES_PART):
    count = len(frame.zs)
    added = drift_fields(frame, twist.reshape(count, 3))[axis]["edges"]
    rows = []
    for k in range(count):
        edges = [{"value": float(base[k] + abs(extra[k])), "edge_m": position, part: float(base[k]),
                  "accidental_torsion": float(abs(extra[k]))}
                 for (position, base), (_, extra) in zip(base_edges, added, strict=True)]
        largest = max(row["value"] for row in edges)
        rows.append(max((row for row in edges if row["value"] >= largest * (1 - EQUAL_EDGES_RELATIVE)),
                        key=lambda row: row["edge_m"]))
    return rows


def direction_torsion(frame, stiffness, d, shears, base_edges, part=MODES_PART) -> Torsion:
    import numpy as np

    count, axis = len(frame.zs), AXES[d]
    width = frame.plan[1 - d]
    eccentricity = width * ECCENTRICITY_PERCENT / 100
    shears = np.asarray(shears, dtype=float)
    moments = eccentricity * shears
    lateral = np.zeros(3 * count)
    lateral[d::3] = floor_values(shears)
    cases = [(lateral, np.linalg.solve(stiffness, lateral))]
    plain = torque_loads(count, moments)
    cases.append((plain, np.linalg.solve(stiffness, plain)))
    ratios = displacement_ratio(frame, d, cases[0][1].reshape(count, 3), cases[1][1].reshape(count, 3))
    factors = np.array([amplification(float(ratio)) for ratio in ratios])
    if np.any(factors > 1):
        raised = torque_loads(count, factors * moments)
        cases.append((raised, np.linalg.solve(stiffness, raised)))
    drift = edge_drift(frame, axis, base_edges, cases[1][1], part)
    amplified = edge_drift(frame, axis, base_edges, cases[-1][1], part)
    worst = int(np.argmax(ratios))
    block = {
        "plan_dimension_m": width, "eccentricity_m": eccentricity, "irregular": bool(np.any(ratios > IRREGULAR_ABOVE)),
        "largest_ratio": {"value": float(ratios[worst]), "story": frame.ids[worst]},
        "stories": [{"id": frame.ids[k], "story_shear_n": float(shears[k]), "torsional_moment_nm": float(moments[k]),
                     "displacement_ratio": float(ratios[k]), "amplification_factor": float(factors[k]),
                     "amplified_torsional_moment_nm": float(factors[k] * moments[k]), "amplified_drift_ratio": amplified[k]}
                    for k in range(count)],
    }
    return Torsion(block, drift, tuple(cases))


def column_resultants(ops, frame):
    import numpy as np

    position = dict(zip(frame.lines, frame.offsets(), strict=True))
    carried = np.zeros((len(frame.zs), 3))
    for tag, level, i, j in frame.columns:
        end = ops.eleForce(tag)
        xi, eta = position[(i, j)]
        carried[level - 1] += (end[6], end[7], xi * end[7] - eta * end[6] + end[11])
    return carried


def static_error(frame, elastic, expected, state, carried, floors):
    import numpy as np

    count = len(frame.zs)
    scale = np.array([1.0, 1.0, sqrt(12) / hypot(*frame.plan)])
    resisted = np.cumsum((elastic @ expected).reshape(count, 3)[::-1], axis=0)[::-1] * scale
    worst = float(np.max(np.abs(carried * scale - resisted)) / np.max(np.abs(resisted)))
    for d, floor in enumerate(floors):
        size = float(np.max(np.abs(expected[d::3])))
        if size > floor:
            worst = max(worst, float(np.max(np.abs(state[d::3] - expected[d::3])) / size))
    return worst


def checked_torsion(ops, frame, system, gravity, shears, edges, solve, part=MODES_PART, collect=None):
    import numpy as np

    count, twists, worst, collected = len(frame.zs), {}, 0.0, {}
    for axis, story_shears in shears.items():
        torsion = direction_torsion(frame, system.stiffness, AXES.index(axis), story_shears, edges[axis], part)
        collected[axis] = []
        for load, expected in torsion.cases:
            pattern = {"diaphragm": [tuple(load[3 * k:3 * k + 3]) for k in range(count)],
                       "column_vertical": [np.zeros(frame.per_level) for _ in range(count)]}
            state, _ = solve(ops, frame, pattern, gravity)
            carried = column_resultants(ops, frame)
            if collect is not None:
                collected[axis].append(collect(ops, frame, system.elastic @ expected))
            ops.wipe()
            worst = max(worst, static_error(frame, system.elastic, expected, state, carried, system.floors[:3]))
        twists[axis] = torsion
    return twists, worst, collected


def summary(directions: dict) -> dict:
    return {"code": CODE, "eccentricity_share": ECCENTRICITY_PERCENT / 100, "irregular_above": IRREGULAR_ABOVE,
            "largest_amplification": LARGEST_AMPLIFICATION,
            "irregular": any(direction["irregular"] for direction in directions.values()), "directions": directions}
