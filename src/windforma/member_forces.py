"""Seismic member forces of a rigid-diaphragm OpenSees frame and their combination over two directions by KDS 41 17 00:2022."""

import csv
from io import StringIO
from math import sqrt


KEY = "member_forces"
CODE = "KDS 41 17 00:2022"
COLUMN_FORCES = ("axial_n", "shear_x_n", "shear_y_n", "torsion_nm", "moment_x_bottom_nm", "moment_y_bottom_nm",
                 "moment_x_top_nm", "moment_y_top_nm")
BEAM_FORCES = ("shear_n", "moment_start_nm", "moment_end_nm", "moment_mid_nm")
COLUMN_MOMENTS = ("moment_x_bottom_nm", "moment_y_bottom_nm", "moment_x_top_nm", "moment_y_top_nm")
BEAM_MOMENTS = ("moment_start_nm", "moment_end_nm", "moment_mid_nm")
COLUMN_SHEARS = ("shear_x_n", "shear_y_n")
ORTHOGONAL_SHARE = 0.3
EACH_DIRECTION, HUNDRED_THIRTY, SRSS = "each_direction", "100_30", "srss"
RULES = (HUNDRED_THIRTY, SRSS)
COMBINED_CATEGORIES = ("D",)
TORSION_PART, AMPLIFIED_PART = "accidental_torsion", "amplified_accidental_torsion"


def beam_length(frame, i, j, direction):
    return frame.xs[i + 1] - frame.xs[i] if direction == "x" else frame.ys[j + 1] - frame.ys[j]


def half_span_moment(intensity, length):
    import numpy as np

    pieces = len(intensity)
    step = length / pieces
    centres = (np.arange(pieces // 2) + 0.5) * step
    return float(np.sum(np.asarray(intensity[:pieces // 2]) * step * (centres - length / 2)))


def midspan(end, length, direction, intensity=None):
    lever = 0.0 if intensity is None else half_span_moment(intensity, length)
    if direction == "x":
        return -(end[4] + length / 2 * end[2] + lever)
    return -(end[3] - length / 2 * end[2] - lever)


def read(ops, frame, spans=None):
    import numpy as np

    columns = np.zeros((len(frame.columns), len(COLUMN_FORCES)))
    for row, (tag, _, _, _) in enumerate(frame.columns):
        end = ops.eleForce(tag)
        columns[row] = (end[8], end[6], end[7], end[11], end[3], end[4], end[9], end[10])
    beams = np.zeros((len(frame.beams), len(BEAM_FORCES)))
    for row, (tag, _, i, j, direction) in enumerate(frame.beams):
        end = ops.eleForce(tag)
        bending = 4 if direction == "x" else 3
        beams[row] = (end[8], end[bending], end[6 + bending],
                      midspan(end, beam_length(frame, i, j, direction), direction, None if spans is None else spans[row]))
    return columns, beams


def story_resultants(frame, columns):
    import numpy as np

    position = dict(zip(frame.lines, frame.offsets(), strict=True))
    carried = np.zeros((len(frame.zs), 5))
    for (_, level, i, j), (axial, shear_x, shear_y, torsion, _, _, moment_x, moment_y) in zip(frame.columns, columns,
                                                                                            strict=True):
        xi, eta = position[(i, j)]
        carried[level - 1] += (shear_x, shear_y, xi * shear_y - eta * shear_x + torsion, moment_x + eta * axial,
                               moment_y - xi * axial)
    return carried


def story_loads(frame, floor_forces):
    import numpy as np

    forces = np.asarray(floor_forces, dtype=float).reshape(len(frame.zs), 3)
    zs = np.array(frame.zs)
    expected = np.zeros((len(frame.zs), 5))
    for k in range(len(frame.zs)):
        above, lever = forces[k:], zs[k:] - zs[k]
        expected[k] = (above[:, 0].sum(), above[:, 1].sum(), above[:, 2].sum(), -(lever * above[:, 1]).sum(),
                       (lever * above[:, 0]).sum())
    return expected


def equilibrium_error(frame, floor_forces, columns):
    import numpy as np

    expected, carried = story_loads(frame, floor_forces), story_resultants(frame, columns)
    scale = np.array([1.0, 1.0, sqrt(12) / max(frame.plan), 1 / max(frame.zs), 1 / max(frame.zs)])
    size = float(np.max(np.abs(expected * scale)))
    return float(np.max(np.abs((carried - expected) * scale)) / size) if size > 0 else 0.0


def displacement_error(expected, state, floors):
    import numpy as np

    worst = 0.0
    for d, floor in enumerate(floors):
        size = float(np.max(np.abs(expected[d::3])))
        if size > floor:
            worst = max(worst, float(np.max(np.abs(state[d::3] - expected[d::3])) / size))
    return worst


def modal_forces(ops, frame, system, gravity, solve):
    import numpy as np

    count, worst = len(frame.zs), 0.0
    columns, beams = [], []
    for mode in range(system.reduced_shapes.shape[1]):
        shape = system.reduced_shapes[:, mode]
        load = system.stiffness @ shape
        pattern = {"diaphragm": [tuple(load[3 * k:3 * k + 3]) for k in range(count)],
                   "column_vertical": [np.zeros(frame.per_level) for _ in range(count)]}
        state, _ = solve(ops, frame, pattern, gravity)
        column, beam = read(ops, frame)
        ops.wipe()
        worst = max(worst, displacement_error(shape, state, system.floors[:3]),
                    equilibrium_error(frame, system.elastic @ shape, column))
        columns.append(column)
        beams.append(beam)
    return np.array(columns), np.array(beams), worst


def direction_forces(columns, beams, amplitude, weights, combine):
    return combine(columns * amplitude[:, None, None], weights), combine(beams * amplitude[:, None, None], weights)


def listed(values):
    return [[float(value) for value in row] for row in values]


def members(frame):
    return {
        "columns": [{"story": frame.ids[level - 1], "x_m": frame.xs[i], "y_m": frame.ys[j]} for _, level, i, j in frame.columns],
        "beams": [{"level": frame.ids[level - 1], "direction": direction, "start_xy_m": [frame.xs[i], frame.ys[j]],
                   "end_xy_m": [frame.xs[i + 1], frame.ys[j]] if direction == "x" else [frame.xs[i], frame.ys[j + 1]]}
                  for _, level, i, j, direction in frame.beams],
    }


def summary(frame, directions, torsion, worst) -> dict:
    block = {"code": CODE, "column_forces": list(COLUMN_FORCES), "beam_forces": list(BEAM_FORCES), **members(frame),
             "equilibrium_relative": worst, "directions": {}}
    for axis, (columns, beams) in directions.items():
        row = {"columns": listed(columns), "beams": listed(beams)}
        for part, (twist_columns, twist_beams) in torsion[axis].items():
            row[part] = {"columns": listed(twist_columns), "beams": listed(twist_beams)}
        block["directions"][axis] = row
    return block


def design_effect(direction, factor, part):
    import numpy as np

    effect = {}
    for kind in ("columns", "beams"):
        effect[kind] = factor * (np.abs(np.array(direction[kind])) + np.abs(np.array(direction[part][kind])))
    return effect


def orthogonal(first, second, rule):
    import numpy as np

    if rule == SRSS:
        return np.sqrt(first**2 + second**2), None
    one, other = first + ORTHOGONAL_SHARE * second, ORTHOGONAL_SHARE * first + second
    return np.maximum(one, other), np.where(one >= other, "x", "y")


def combined(block: dict, factors: dict, amplified: bool, category: str) -> dict:
    import numpy as np

    axes = [axis for axis in block["directions"] if axis in factors]
    parts = {axis: AMPLIFIED_PART if amplified and AMPLIFIED_PART in block["directions"][axis] else TORSION_PART
             for axis in axes}
    part = AMPLIFIED_PART if AMPLIFIED_PART in parts.values() else TORSION_PART
    effects = {axis: design_effect(block["directions"][axis], factors[axis], parts[axis]) for axis in axes}
    rules = {}
    for kind in ("columns", "beams"):
        if len(axes) == 1:
            rules[kind] = {EACH_DIRECTION: (effects[axes[0]][kind], np.full(effects[axes[0]][kind].shape, axes[0]))}
            continue
        first, second = effects["x"][kind], effects["y"][kind]
        rows = {EACH_DIRECTION: (np.maximum(first, second), np.where(first >= second, "x", "y"))}
        for rule in RULES:
            rows[rule] = orthogonal(first, second, rule)
        rules[kind] = rows
    governing = (HUNDRED_THIRTY if category in COMBINED_CATEGORIES else EACH_DIRECTION) if len(axes) == 2 else EACH_DIRECTION
    return {"axes": axes, "torsion": part, "effects": effects, "rules": rules, "governing": governing}


def largest(values, names, pick):
    import numpy as np

    index = np.unravel_index(int(np.argmax(values[:, pick])), values[:, pick].shape)
    return int(index[0]), names[pick[index[1]]], float(values[:, pick][index])


def story_rows(frame_members: dict, result: dict) -> list:
    rows, stories = [], []
    for column in frame_members["columns"]:
        if column["story"] not in stories:
            stories.append(column["story"])
    columns, beams = result["rules"]["columns"], result["rules"]["beams"]
    groups = (("columns", frame_members["column_forces"], (("axial_n", ("axial_n",)), ("moment_nm", COLUMN_MOMENTS),
                                                           ("shear_n", COLUMN_SHEARS))),
              ("beams", frame_members["beam_forces"], (("moment_nm", BEAM_MOMENTS), ("shear_n", ("shear_n",)))))
    for story in stories:
        row = {"id": story}
        for kind, names, quantities in groups:
            places = [index for index, member in enumerate(frame_members[kind])
                      if (member["story"] if kind == "columns" else member["level"]) == story]
            values = {"columns": columns, "beams": beams}[kind]
            row[kind] = {}
            for quantity, components in quantities:
                pick = [names.index(name) for name in components if name in names]
                entry = {}
                for rule, (combined_values, _) in values.items():
                    local, component, value = largest(combined_values[places], names, pick)
                    entry[rule] = {"value": value, "member": places[local], "component": component}
                row[kind][quantity] = entry
        rows.append(row)
    return rows


def design_block(report: dict, factors: dict, amplified: bool, category: str) -> dict:
    block = report[KEY]
    result = combined(block, factors, amplified, category)
    return {
        "code": CODE, "clause": "8.1.3.3" if category == "D" else "8.1.3.1" if category == "B" else "8.1.3.2",
        "seismic_design_category": category, "directions": result["axes"], "torsion": result["torsion"],
        "force_factor": factors, "orthogonal_share": ORTHOGONAL_SHARE, "rules": list(result["rules"]["columns"]),
        "governing_rule": result["governing"], "stories": story_rows(block, result),
    }


def member_csv(report: dict, design: dict) -> str:
    block = report[KEY]
    governing = design[KEY]
    category = governing["seismic_design_category"]
    result = combined(block, governing["force_factor"], governing["torsion"] == AMPLIFIED_PART, category)
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    axes = result["axes"]
    rules = list(result["rules"]["columns"])
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "force",
                     *(f"design_{axis}_direction" for axis in axes), *(f"combined_{rule}" for rule in rules),
                     "governing_rule", "governing_value"))
    for kind, names in (("columns", block["column_forces"]), ("beams", block["beam_forces"])):
        for index, member in enumerate(block[kind]):
            if kind == "columns":
                place = ("column", member["story"], member["x_m"], member["y_m"], member["x_m"], member["y_m"])
            else:
                place = (f"beam_{member['direction']}", member["level"], *member["start_xy_m"], *member["end_xy_m"])
            for component, name in enumerate(names):
                values = [result["rules"][kind][rule][0][index, component] for rule in rules]
                writer.writerow((*place, name, *(result["effects"][axis][kind][index, component] for axis in axes), *values,
                                 result["governing"], result["rules"][kind][result["governing"]][0][index, component]))
    return buffer.getvalue()
