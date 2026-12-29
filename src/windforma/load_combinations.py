"""Gravity member forces of a rigid-diaphragm OpenSees frame and their strength design combinations by KDS 41 12 00."""

import csv
from io import StringIO
from math import isfinite

from . import floor_weight, member_forces, snow_load
from .member_forces import (
    BEAM_FORCES, BEAM_MOMENTS, COLUMN_FORCES, COLUMN_MOMENTS, COLUMN_SHEARS, TIE_RELATIVE, beam_length, first_largest,
    first_largest_along,
)
from .time_history import GRAVITY_KEY, GRAVITY_M_S2


KEY = "gravity_member_forces"
DESIGN_KEY = "load_combinations"
CODE = "KDS 41 12 00"
CLAUSE = "1.7.1"
SEISMIC_CLAUSE = "KDS 41 17 00:2022 8.1.2.1"
METHOD = "first_order_linear_static_frame_under_floor_loads_on_the_beams"
SLABS = "45_degree_tributary_areas_of_every_panel_applied_as_uniform_pieces"
SEGMENTS = 16
PATTERN = 7
INPUTS = ("live_load_kn_m2", "roof_live_load_kn_m2", "parking_or_assembly")
ROOF_IN_USE, STORAGE = "roof_in_use", "storage"
OPTIONS = (ROOF_IN_USE, STORAGE)
UNUSED_ROOF_KN_M2 = 1.0
MOST_LIVE_KN_M2 = 50.0
STORAGE_MASS_SHARE = 0.25
DEAD, LIVE, ROOF_LIVE, SEISMIC, WIND = "dead", "live", "roof_live", "seismic", "wind"
SNOW = snow_load.KEY
CASES = (DEAD, LIVE, ROOF_LIVE)
DEAD_STAGED = "dead_staged"
STORED = (DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, SNOW)
ARRANGED = "@"
ONE_FLOOR = "_one_floor"
WHOLE = "whole"
ALTERNATE, ADJACENT = "alternate", "adjacent"
ARRANGEMENT_CODE, ARRANGEMENT_CLAUSES = "KDS 14 20 10", ("4.3.8 (1)", "4.3.9 (1)", "4.3.9 (2)")
PLACED_LIVE = (LIVE, ROOF_LIVE, SNOW)
PARTIAL_SNOW_CLAUSE, PARTIAL_SNOW_SHARE = "4.5.4", 0.5
STAGES = "dead_load_also_placed_floor_by_floor_on_the_frame_built_so_far"
REDUCED_LIVE_LIMIT_KN_M2 = 5.0
REDUCED_LIVE_FACTOR = 0.5
WEIGHT_TOLERANCE = 1e-6
REDUCIBLE = ("1.7-3", "1.7-4", "1.7-5", "1.7-3S", "1.7-4S")
SNOW_WITH_EARTHQUAKE = 0.2
COMBINATIONS = (
    ("1.7-1", {DEAD: 1.4}),
    ("1.7-2", {DEAD: 1.2, LIVE: 1.6, ROOF_LIVE: 0.5}),
    ("1.7-3", {DEAD: 1.2, ROOF_LIVE: 1.6, LIVE: 1.0}),
    ("1.7-5", {DEAD: 1.2, SEISMIC: 1.0, LIVE: 1.0}),
    ("1.7-7", {DEAD: 0.9, SEISMIC: 1.0}),
)
SYMBOLS = {DEAD: "D", LIVE: "L", ROOF_LIVE: "Lr", SEISMIC: "E", WIND: "W", SNOW: "S"}


def read_gravity(values) -> dict:
    if not isinstance(values, dict) or set(values) - {SNOW, *OPTIONS} != set(INPUTS):
        raise ValueError("Load combinations need the live load, the roof live load and whether the floors are parking or "
                         "public assembly")
    loads = [values[key] for key in INPUTS[:2]]
    if any(type(value) not in (int, float) or not isfinite(value) or value < 0 for value in loads):
        raise ValueError("The live load and the roof live load must be finite numbers of zero or more, in kN/m²")
    if max(loads) > MOST_LIVE_KN_M2:
        raise ValueError(f"A live load of {max(loads):g} kN/m² is far above that of any building, about 2 to 25 kN/m². Enter it in kN/m², not in N/m² or kgf/m²")
    if type(values["parking_or_assembly"]) is not bool:
        raise ValueError("State whether the floors are parking or public assembly as true or false")
    if any(type(values.get(key, False)) is not bool for key in OPTIONS):
        raise ValueError("State whether people use the roof and whether the floors are storage as true or false")
    return {"live_load_kn_m2": float(loads[0]), "roof_live_load_kn_m2": float(loads[1]),
            "parking_or_assembly": values["parking_or_assembly"], **{key: True for key in OPTIONS if values.get(key)},
            **({SNOW: snow_load.read_inputs(values[SNOW])} if SNOW in values else {})}


def live_factor(gravity: dict) -> float:
    largest = max(gravity["live_load_kn_m2"], gravity["roof_live_load_kn_m2"] if gravity.get(ROOF_IN_USE) else 0.0)
    reduced = not gravity["parking_or_assembly"] and largest <= REDUCED_LIVE_LIMIT_KN_M2
    return REDUCED_LIVE_FACTOR if reduced else 1.0


def factors(live: float, combinations=COMBINATIONS) -> list:
    return [(name, {case: live if case == LIVE and name in REDUCIBLE else value for case, value in terms.items()})
            for name, terms in combinations]


def with_snow(combinations) -> tuple:
    result = []
    for name, terms in combinations:
        result.append((name, {**terms, SNOW: SNOW_WITH_EARTHQUAKE} if SEISMIC in terms and LIVE in terms else terms))
        if ROOF_LIVE in terms:
            result.append((f"{name}S", {SNOW if case == ROOF_LIVE else case: value for case, value in terms.items()}))
    return tuple(result)


def combinations_of(block: dict, combinations=COMBINATIONS) -> list:
    return factors(block["live_load_factor"], with_snow(combinations) if SNOW in block["cases"] else combinations)


def rows_of(combos: list, names: dict | None = None) -> list:
    rows = []
    for name, terms in combos:
        source = (names or {}).get(name.removesuffix("S"), name.removesuffix("S"))
        rows.append({"equation": name, **({"clause_equation": source} if names is not None or source != name else {}),
                     "factors": terms, "formula": formula(terms)})
    return rows


def formula(terms: dict) -> str:
    return " + ".join(f"{factor:.1f}{SYMBOLS[case]}" for case, factor in terms.items())


def floor_loads(frame, gravity: dict) -> dict:
    area = frame.plan[0] * frame.plan[1]
    count = len(frame.zs)
    snow = {} if SNOW not in gravity else {
        SNOW: [0.0] * (count - 1) + [snow_load.flat_roof(gravity[SNOW])["roof_snow_kn_m2"] * 1000.0]}
    roof, used = gravity["roof_live_load_kn_m2"] * 1000.0, gravity.get(ROOF_IN_USE)
    return {
        DEAD: [mass * GRAVITY_M_S2 / area for mass in frame.permanent_masses],
        LIVE: [gravity["live_load_kn_m2"] * 1000.0] * (count - 1) + [roof if used else 0.0],
        ROOF_LIVE: [0.0] * (count - 1) + [0.0 if used else roof], **snow,
    }


def sway_loads(model: dict, frame, gravity: dict | None = None):
    if GRAVITY_KEY not in model:
        return None
    entered = [model[GRAVITY_KEY] * GRAVITY_M_S2 * mass for mass in frame.masses]
    if gravity is None:
        return entered
    area, loads = frame.plan[0] * frame.plan[1], floor_loads(frame, gravity)
    roof = loads.get(SNOW, [0.0] * len(entered))
    carried = [area * (dead + live + max(roof_live, snow)) for dead, live, roof_live, snow in zip(
        loads[DEAD], loads[LIVE], loads[ROOF_LIVE], roof, strict=True)]
    return [max(pair) for pair in zip(entered, carried, strict=True)]


def seismic_weight(frame, gravity: dict) -> dict | None:
    area, count = frame.plan[0] * frame.plan[1], len(frame.zs)
    asked = [STORAGE_MASS_SHARE * gravity["live_load_kn_m2"] * 1000.0 if gravity.get(STORAGE) else 0.0] * (count - 1) + [0.0]
    if SNOW in gravity:
        asked[-1] = snow_load.seismic_weight_kn_m2(snow_load.flat_roof(gravity[SNOW])) * 1000.0
    if not any(asked):
        return None
    counted = [(mass - permanent) * GRAVITY_M_S2 / area for mass, permanent in zip(frame.masses, frame.permanent_masses, strict=True)]
    return {"asked_n_m2": asked, "counted_n_m2": counted,
            "met": all(found >= needed * (1 - WEIGHT_TOLERANCE) for found, needed in zip(counted, asked, strict=True))}


def depth_average(start, end, length, half_width):
    points = sorted({start, end, *(p for p in (half_width, length - half_width, length / 2) if start < p < end)})
    depth = [min(p, length - p, half_width) for p in points]
    area = sum((b - a) * (da + db) / 2 for a, b, da, db in zip(points, points[1:], depth, depth[1:]))
    return area / (end - start)


def arrangements(frame) -> list:
    rows = []
    for direction, lines in (("x", frame.xs), ("y", frame.ys)):
        count = len(lines) - 1
        if count < 2:
            continue
        sets = [(ALTERNATE, tuple(range(first, count, 2))) for first in (0, 1)]
        sets += [(ADJACENT, (bay, bay + 1)) for bay in range(count - 1)] if count > 2 else []
        rows += [{"name": f"{direction}_{kind}_{spans[0] + 1}", "direction": direction, "kind": kind, "spans": list(spans)}
                 for kind, spans in sets]
    return rows


def arranged_name(case: str, arrangement: dict) -> str:
    return f'{case}{ARRANGED}{arrangement["name"]}'


def variants(cases: dict, case: str) -> list:
    return [cases[case], *(values for name, values in cases.items() if name.startswith(case + ARRANGED))]


def stored(cases: dict) -> list:
    known = [case for case in STORED if case in cases]
    return known + [name for name in cases if ARRANGED in name]


def member_values(cases: dict, kind: str) -> dict:
    import numpy as np

    return {case: np.array(cases[case][kind]) for case in stored(cases) if kind in cases[case]}


def tributary(frame, arrangement=None):
    import numpy as np

    def loaded(across, along):
        bay = across if arrangement["direction"] == "x" else along
        return bay in arrangement["spans"]

    depths = np.zeros((len(frame.beams), SEGMENTS))
    for row, (_, _, i, j, direction) in enumerate(frame.beams):
        length = beam_length(frame, i, j, direction)
        lines, index = (frame.ys, j) if direction == "x" else (frame.xs, i)
        sides = [side for side in (index - 1, index) if 0 <= side < len(lines) - 1]
        if arrangement is not None:
            sides = [side for side in sides if loaded(*((i, side) if direction == "x" else (side, j)))]
        widths = [lines[side + 1] - lines[side] for side in sides]
        step = length / SEGMENTS
        for k in range(SEGMENTS):
            depths[row, k] = sum(depth_average(k * step, (k + 1) * step, length, width / 2) for width in widths)
    return depths


def segment_points(frame):
    rows = []
    for _, level, i, j, direction in frame.beams:
        length = beam_length(frame, i, j, direction)
        step = length / SEGMENTS
        for k in range(SEGMENTS):
            along = (k + 0.5) * step
            point = (frame.xs[i] + along, frame.ys[j]) if direction == "x" else (frame.xs[i], frame.ys[j] + along)
            rows.append((level, point[0] - frame.center[0], point[1] - frame.center[1], step))
    return rows


def intensities(frame, depths, loads):
    import numpy as np

    level = np.array([loads[level - 1] for _, level, _, _, _ in frame.beams])
    return depths * level[:, None]


def edge_walls(frame) -> list:
    entered = frame.model.get(floor_weight.KEY)
    if entered is None:
        return [0.0] * len(frame.zs)
    around = 2 * (frame.plan[0] + frame.plan[1])
    rows = floor_weight.breakdown({**frame.model, "story_heights_m": frame.heights}, entered)
    return [1000.0 * row["facade_kn"] / around if abs(1000.0 * sum(row.values()) - mass * GRAVITY_M_S2) <= WEIGHT_TOLERANCE * mass * GRAVITY_M_S2 else 0.0
            for row, mass in zip(rows, frame.permanent_masses, strict=True)]


def walls_on_the_edge(frame, depths):
    import numpy as np

    walls = np.array(edge_walls(frame))
    level = np.array([level - 1 for _, level, _, _, _ in frame.beams])
    edge = np.array([j in (0, len(frame.ys) - 1) if direction == "x" else i in (0, len(frame.xs) - 1) for _, _, i, j, direction in frame.beams])
    spread = walls * 2 * (frame.plan[0] + frame.plan[1]) / (frame.plan[0] * frame.plan[1])
    return (walls[level] * edge)[:, None] - depths * spread[level][:, None]


def every_intensity(frame, loads: dict) -> dict:
    depths = tributary(frame)
    found = {case: intensities(frame, depths, loads[case]) for case in loads}
    found[DEAD] = found[DEAD] + walls_on_the_edge(frame, depths)
    several = len(loaded_levels(loads.get(LIVE, []))) > 1
    if several:
        found[f"{LIVE}{ARRANGED}{WHOLE}{ONE_FLOOR}"] = found[LIVE]
    for arrangement in arrangements(frame):
        depths = tributary(frame, arrangement)
        for case in PLACED_LIVE:
            if case in loads and any(loads[case]):
                placed = intensities(frame, depths, loads[case])
                name = arranged_name(case, arrangement)
                found[name] = PARTIAL_SNOW_SHARE * (found[case] + placed) if case == SNOW else placed
                if case == LIVE and several:
                    found[name + ONE_FLOOR] = placed
    return found


def loaded_levels(loads: list) -> list:
    return [level for level, load in enumerate(loads, 1) if load]


def beam_totals(frame, loads: dict) -> dict:
    import numpy as np

    step = np.array([beam_length(frame, i, j, direction) / SEGMENTS for _, _, i, j, direction in frame.beams])
    totals = {case: intensity.sum(axis=1) * step for case, intensity in every_intensity(frame, loads).items()}
    return {**totals, DEAD_STAGED: totals[DEAD]}


def expected_story(frame, intensity):
    import numpy as np

    points = segment_points(frame)
    count = len(frame.zs)
    floors = np.zeros((count, 3))
    for (level, xi, eta, step), load in zip(points, intensity.reshape(-1), strict=True):
        force = load * step
        floors[level - 1] += (force, xi * force, eta * force)
    above = np.cumsum(floors[::-1], axis=0)[::-1]
    return above


def equilibrium_error(frame, intensity, columns, beam_ends):
    import numpy as np

    above = expected_story(frame, intensity)
    total = float(above[0, 0])
    if total <= 0:
        return 0.0
    carried = member_forces.story_resultants(frame, columns)
    axial = np.zeros(len(frame.zs))
    for (_, level, _, _), row in zip(frame.columns, columns, strict=True):
        axial[level - 1] += row[0]
    size = max(frame.plan)
    errors = [np.abs(axial + above[:, 0]) / total, np.abs(carried[:, 0]) / total, np.abs(carried[:, 1]) / total,
              np.abs(carried[:, 2]) / (total * size), np.abs(carried[:, 3] + above[:, 2]) / (total * size),
              np.abs(carried[:, 4] - above[:, 1]) / (total * size)]
    step = np.array([beam_length(frame, i, j, direction) / SEGMENTS for _, _, i, j, direction in frame.beams])
    applied = intensity.sum(axis=1) * step
    largest = float(np.max(applied))
    errors.append(np.abs(beam_ends - applied) / largest)
    return float(max(float(np.max(error)) for error in errors))


def solve_case(ops, frame, intensity):
    import numpy as np

    frame.build(ops)
    ops.timeSeries("Linear", PATTERN)
    ops.pattern("Plain", PATTERN, PATTERN)
    for row, (tag, _, _, _, _) in enumerate(frame.beams):
        for k, load in enumerate(intensity[row]):
            if load:
                ops.eleLoad("-ele", tag, "-type", "-beamUniform", 0., -float(load), 0., k / SEGMENTS, (k + 1) / SEGMENTS)
    ops.integrator("LoadControl", 1.)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise ValueError("OpenSees could not solve the frame under its gravity loads")
    columns, beams = member_forces.read(ops, frame, intensity)
    beam_ends = np.array([ops.eleForce(tag)[2] + ops.eleForce(tag)[8] for tag, *_ in frame.beams])
    ops.wipe()
    return columns, beams, beam_ends


def gravity_case(ops, frame, intensity):
    columns, beams, beam_ends = solve_case(ops, frame, intensity)
    return columns, beams, equilibrium_error(frame, intensity, columns, beam_ends)


def staged_case(ops, frame, intensity):
    import numpy as np

    columns = np.zeros((len(frame.columns), len(COLUMN_FORCES)))
    beams = np.zeros((len(frame.beams), len(BEAM_FORCES)))
    beam_ends = np.zeros(len(frame.beams))
    stories = [{"id": name, "node_xyz_m": (0.0, 0.0, height)} for name, height in zip(frame.ids, frame.zs, strict=True)]
    for level in range(1, len(stories) + 1):
        built = type(frame)(frame.model, stories[:level])
        placed = np.zeros((len(built.beams), SEGMENTS))
        rows = [row for row, beam in enumerate(built.beams) if beam[1] == level]
        placed[rows] = intensity[rows]
        if not placed.any():
            continue
        part_columns, part_beams, part_ends = solve_case(ops, built, placed)
        columns[:len(part_columns)] += part_columns
        beams[:len(part_beams)] += part_beams
        beam_ends[:len(part_ends)] += part_ends
    return columns, beams, equilibrium_error(frame, intensity, columns, beam_ends)


def one_floor_beams(ops, frame, intensity, base_beams):
    import numpy as np

    beams, worst = np.array(base_beams, dtype=float), 0.0
    levels = np.array([level for _, level, _, _, _ in frame.beams])
    step = np.array([beam_length(frame, i, j, direction) / SEGMENTS for _, _, i, j, direction in frame.beams])
    applied = intensity.sum(axis=1) * step
    frame.build(ops)
    ops.algorithm("Linear", "-factorOnce")
    ops.timeSeries("Constant", PATTERN)
    ops.integrator("LoadControl", 0.)
    ops.analysis("Static")
    try:
        for level in sorted(set(levels[applied > 0].tolist())):
            rows = np.flatnonzero(levels == level)
            ops.pattern("Plain", PATTERN, PATTERN)
            for row in rows:
                for k, load in enumerate(intensity[row]):
                    if load:
                        ops.eleLoad("-ele", frame.beams[row][0], "-type", "-beamUniform", 0., -float(load), 0., k / SEGMENTS,
                                    (k + 1) / SEGMENTS)
            if ops.analyze(1) != 0:
                raise ValueError("OpenSees could not solve the frame under the live load of one floor")
            beams[rows] = member_forces.read_beams(ops, frame, rows, intensity)
            ends = [ops.eleForce(frame.beams[row][0]) for row in rows]
            carried = np.array([end[2] + end[8] for end in ends])
            worst = max(worst, float(np.max(np.abs(carried - applied[rows])) / np.max(applied[rows])))
            ops.remove("loadPattern", PATTERN)
    finally:
        ops.wipe()
    return beams, worst


def gravity_forces(ops, frame, gravity: dict) -> dict:
    loads = floor_loads(frame, gravity)
    applied = every_intensity(frame, loads)
    cases, totals, worst = {}, {}, 0.0
    step = [beam_length(frame, i, j, direction) / SEGMENTS for _, _, i, j, direction in frame.beams]
    for case in loads:
        intensity = applied[case]
        totals[case] = float(sum(row.sum() * length for row, length in zip(intensity, step, strict=True)))
        if totals[case] > 0:
            columns, beams, error = gravity_case(ops, frame, intensity)
        else:
            import numpy as np

            columns, beams, error = np.zeros((len(frame.columns), len(COLUMN_FORCES))), np.zeros((len(frame.beams), len(BEAM_FORCES))), 0.0
        worst = max(worst, error)
        cases[case] = {"columns": member_forces.listed(columns), "beams": member_forces.listed(beams)}
    columns, beams, error = staged_case(ops, frame, applied[DEAD])
    worst = max(worst, error)
    cases[DEAD_STAGED] = {"columns": member_forces.listed(columns), "beams": member_forces.listed(beams)}
    partial = [name for name in applied if ARRANGED in name]
    for name in partial:
        if name.endswith(ONE_FLOOR):
            beams, error = one_floor_beams(ops, frame, applied[name], cases.get(name.removesuffix(ONE_FLOOR), cases[LIVE])["beams"])
            cases[name] = {"beams": member_forces.listed(beams)}
        else:
            columns, beams, error = gravity_case(ops, frame, applied[name])
            cases[name] = {"columns": member_forces.listed(columns), "beams": member_forces.listed(beams)}
        worst = max(worst, error)
    weight, walls = seismic_weight(frame, gravity), edge_walls(frame)
    return {
        "code": CODE, "clause": CLAUSE, "method": METHOD, "construction": STAGES, "slab_distribution": SLABS,
        "segments_per_beam": SEGMENTS,
        "inputs": gravity, "live_load_factor": live_factor(gravity),
        **({"snow_load": snow_load.flat_roof(gravity[SNOW])} if SNOW in gravity else {}),
        **({"live_arrangements": {"code": ARRANGEMENT_CODE, "clauses": list(ARRANGEMENT_CLAUSES), "sets": arrangements(frame)}}
           if arrangements(frame) and partial else {}),
        **({"edge_wall_load_n_m": walls} if any(walls) else {}),
        **({} if weight is None else {"seismic_weight": weight}),
        "floor_load_n_m2": {case: [float(value) for value in loads[case]] for case in loads},
        "total_load_n": totals, "cases": cases, "equilibrium_relative": worst,
    }


def seismic_forces(report: dict, design_factors: dict, amplified: bool, category: str) -> dict:
    result = member_forces.design_forces(report[member_forces.KEY], design_factors, amplified, category)
    return {kind: result["rules"][kind][result["governing"]][0] for kind in ("columns", "beams")}, result["governing"]


def dead_range(cases: dict):
    import numpy as np

    if DEAD_STAGED not in cases:
        return cases[DEAD], cases[DEAD]
    return np.maximum(cases[DEAD], cases[DEAD_STAGED]), np.minimum(cases[DEAD], cases[DEAD_STAGED])


def extremes(cases: dict, seismic, terms: dict):
    import numpy as np

    high = np.zeros_like(cases[DEAD])
    low = np.zeros_like(cases[DEAD])
    for case, factor in terms.items():
        if case == SEISMIC:
            high, low = high + factor * seismic, low - factor * seismic
        elif case == DEAD:
            most, least = dead_range(cases)
            high, low = high + factor * most, low + factor * least
        else:
            values = factor * np.array(variants(cases, case))
            high, low = high + np.maximum(values.max(axis=0), 0.0), low + np.minimum(values.min(axis=0), 0.0)
    return high, low


def envelopes(block: dict, seismic: dict, combinations=COMBINATIONS, others=None) -> dict:
    import numpy as np

    table = {}
    for kind in ("columns", "beams"):
        cases = member_values(block["cases"], kind)
        cases.update({case: values[kind] for case, values in (others or {}).items()})
        rows = [(name, *extremes(cases, seismic[kind], terms)) for name, terms in combinations_of(block, combinations)]
        highs, lows = np.array([row[1] for row in rows]), np.array([row[2] for row in rows])
        table[kind] = {"cases": cases, "seismic": seismic[kind], "combinations": rows,
                       "high": highs.max(axis=0), "high_by": first_largest_along(highs),
                       "low": lows.min(axis=0), "low_by": first_largest_along(-lows)}
    return table


def entry(table, names, places, components, sense):
    import numpy as np

    pick = [names.index(name) for name in components]
    if sense == "high":
        values = table["high"][places][:, pick]
    elif sense == "low":
        values = -table["low"][places][:, pick]
    else:
        values = np.maximum(table["high"][places][:, pick], -table["low"][places][:, pick])
    local, column = first_largest(values)
    member, component = places[local], pick[column]
    if sense == "both":
        high, low = table["high"][member, component], -table["low"][member, component]
        sense = "high" if high >= low - TIE_RELATIVE * abs(low) else "low"
    by = table[f"{sense}_by"][member, component]
    return {"value": float(values.max()), "member": int(member), "component": names[component],
            "sense": "largest" if sense == "high" else "smallest", "combination": table["combinations"][by][0]}


def story_rows(frame_members: dict, table: dict) -> list:
    stories = []
    for column in frame_members["columns"]:
        if column["story"] not in stories:
            stories.append(column["story"])
    rows = []
    for story in stories:
        columns = [index for index, member in enumerate(frame_members["columns"]) if member["story"] == story]
        beams = [index for index, member in enumerate(frame_members["beams"]) if member["level"] == story]
        tension = entry(table["columns"], COLUMN_FORCES, columns, ("axial_n",), "high")
        rows.append({
            "id": story,
            "columns": {"compression_n": entry(table["columns"], COLUMN_FORCES, columns, ("axial_n",), "low"),
                        "tension_n": tension if tension["value"] > 0 else None,
                        "moment_nm": entry(table["columns"], COLUMN_FORCES, columns, COLUMN_MOMENTS, "both"),
                        "shear_n": entry(table["columns"], COLUMN_FORCES, columns, COLUMN_SHEARS, "both")},
            "beams": {"end_moment_nm": entry(table["beams"], BEAM_FORCES, beams, BEAM_MOMENTS[:2], "both"),
                      "midspan_moment_nm": entry(table["beams"], BEAM_FORCES, beams, ("moment_mid_nm",), "both"),
                      "shear_n": entry(table["beams"], BEAM_FORCES, beams, ("shear_n",), "both")},
        })
    return rows


def design_block(report: dict, design_factors: dict, amplified: bool, category: str) -> dict:
    block = report[KEY]
    seismic, rule = seismic_forces(report, design_factors, amplified, category)
    live = block["live_load_factor"]
    table = envelopes(block, seismic)
    return {
        "code": CODE, "clause": CLAUSE, "required_by": SEISMIC_CLAUSE, "live_load_factor": live,
        "reduced_live_limit_kn_m2": REDUCED_LIVE_LIMIT_KN_M2, "seismic_rule": rule,
        "combinations": rows_of(combinations_of(block)),
        "stories": story_rows(report[member_forces.KEY], table),
    }


def csv_text(members: dict, table: dict, names: list, lateral_name: str, lateral: dict) -> str:
    import numpy as np

    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    known = table["columns"]["cases"]
    listed = [(case, None) for case in STORED if case in known]
    for case in PLACED_LIVE:
        if case in known and len(variants(known, case)) > 1:
            at = listed.index((case, None)) + 1
            listed[at:at] = [(case, "largest"), (case, "smallest")]
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "force", *(case if side is None else f"{case}_{side}" for case, side in listed),
                     lateral_name, *(f"{name}_{side}" for name in names for side in ("largest", "smallest")),
                     "largest", "largest_by", "smallest", "smallest_by"))
    for kind, forces in (("columns", COLUMN_FORCES), ("beams", BEAM_FORCES)):
        rows = table[kind]
        shown = [rows["cases"][case] if side is None else
                 (np.max if side == "largest" else np.min)(variants(rows["cases"], case), axis=0) for case, side in listed]
        for index, member in enumerate(members[kind]):
            place = member_forces.member_place(kind, member)
            for component, name in enumerate(forces):
                values = [value for _, high, low in rows["combinations"] for value in (high[index, component], low[index, component])]
                writer.writerow((*place, name, *(values[index, component] for values in shown),
                                 lateral[kind][index, component], *values,
                                 rows["high"][index, component], names[rows["high_by"][index, component]],
                                 rows["low"][index, component], names[rows["low_by"][index, component]]))
    return buffer.getvalue()


def combination_csv(report: dict, design: dict) -> str:
    combos = design[DESIGN_KEY]
    members_design = design[member_forces.KEY]
    seismic, _ = seismic_forces(report, members_design["force_factor"],
                                members_design["torsion"] == member_forces.AMPLIFIED_PART,
                                members_design["seismic_design_category"])
    table = envelopes(report[KEY], seismic)
    return csv_text(report[member_forces.KEY], table, [row["equation"] for row in combos["combinations"]], "seismic_design",
                    seismic)
