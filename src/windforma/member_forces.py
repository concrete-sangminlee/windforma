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
EACH_DIRECTION, HUNDRED_THIRTY, SRSS, SIMULTANEOUS = "each_direction", "100_30", "srss", "simultaneous"
RULES = (HUNDRED_THIRTY, SRSS)
TIME_HISTORY = "linear_time_history"
PEAK = "peak"
TIME_HISTORY_CLAUSE = "7.3.4.2"
END_FORCES = 12
COLUMN_ENDS = (8, 6, 7, 11, 3, 4, 9, 10)
PEAK_ENTRIES = 2_000_000
ENVELOPE_DIGITS = 16
TIE_RELATIVE = 1e-9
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
        columns[row] = [end[index] for index in COLUMN_ENDS]
    return columns, read_beams(ops, frame, range(len(frame.beams)), spans)


def read_beams(ops, frame, rows, spans=None):
    import numpy as np

    beams = np.zeros((len(rows), len(BEAM_FORCES)))
    for place, row in enumerate(rows):
        tag, _, i, j, direction = frame.beams[row]
        end = ops.eleForce(tag)
        bending = 4 if direction == "x" else 3
        beams[place] = (end[8], end[bending], end[6 + bending],
                        midspan(end, beam_length(frame, i, j, direction), direction, None if spans is None else spans[row]))
    return beams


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


def influence(modal, system):
    import numpy as np

    return np.einsum("mce,dm->ced", modal, system.mass[:, None] * system.reduced_shapes)


def history_peaks(matrix, displacement):
    import numpy as np

    flat = matrix.reshape(-1, matrix.shape[-1])
    peak = np.zeros(len(flat))
    size = max(1, PEAK_ENTRIES // len(flat))
    for start in range(0, len(displacement), size):
        peak = np.maximum(peak, np.abs(displacement[start:start + size] @ flat.T).max(axis=0))
    return peak.reshape(matrix.shape[:-1])


def record_envelope(ops, frame, path):
    tags = [tag for tag, *_ in (*frame.columns, *frame.beams)]
    ops.recorder("EnvelopeElement", "-file", str(path), "-precision", ENVELOPE_DIGITS, "-ele", *tags, "force")


def recorded_envelope(path, frame):
    import numpy as np

    largest = np.loadtxt(path, ndmin=2)[2].reshape(len(frame.columns) + len(frame.beams), END_FORCES)
    columns = largest[:len(frame.columns)][:, COLUMN_ENDS]
    beams = np.array([(end[8], end[4 if direction == "x" else 3], end[10 if direction == "x" else 9])
                      for end, (_, _, _, _, direction) in zip(largest[len(frame.columns):], frame.beams, strict=True)])
    return columns, beams


def envelope_error(recorded, peaks):
    import numpy as np

    worst = 0.0
    for measured, rebuilt, names in zip(recorded, peaks, (COLUMN_FORCES, BEAM_FORCES), strict=True):
        for moment in (False, True):
            pick = [index for index, name in enumerate(names[:measured.shape[1]]) if name.endswith("_nm") == moment]
            size = float(np.max(rebuilt[:, pick]))
            if size > 0:
                worst = max(worst, float(np.max(np.abs(measured[:, pick] - rebuilt[:, pick])) / size))
    return worst


def history_block(frame, peaks, equilibrium, envelope) -> dict:
    columns, beams = peaks
    return {"column_forces": list(COLUMN_FORCES), "beam_forces": list(BEAM_FORCES), **members(frame),
            "equilibrium_relative": equilibrium, "envelope_relative": envelope,
            PEAK: {"columns": listed(columns), "beams": listed(beams)}}


def suite_summary(first: dict, peaks: list, rule: str, torsion: dict, equilibrium: float, envelope: float) -> dict:
    import numpy as np

    pick = np.mean if rule == "mean" else np.max
    block = {"code": CODE, "source": TIME_HISTORY, **{key: first[key] for key in ("column_forces", "beam_forces", "columns", "beams")},
             "equilibrium_relative": equilibrium, "envelope_relative": envelope, "statistic": rule,
             "records": {kind: [listed(peak[kind]) for peak in peaks] for kind in ("columns", "beams")},
             "design": {kind: listed(pick([peak[kind] for peak in peaks], axis=0)) for kind in ("columns", "beams")},
             TORSION_PART: {}}
    for axis, parts in torsion.items():
        block[TORSION_PART][axis] = {part: {"columns": listed(columns), "beams": listed(beams)}
                                     for part, (columns, beams) in parts.items()}
    return block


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


def simultaneous(block: dict, factor: float, amplified: bool) -> dict:
    import numpy as np

    twists = block[TORSION_PART]
    axes = list(twists)
    parts = {axis: AMPLIFIED_PART if amplified and AMPLIFIED_PART in twists[axis] else TORSION_PART for axis in axes}
    effects, rules = {}, {}
    for kind in ("columns", "beams"):
        shaken = factor * np.array(block["design"][kind])
        twisted = np.array([factor * np.abs(np.array(twists[axis][parts[axis]][kind])) for axis in axes])
        effects[kind] = {"records": shaken, "torsion": dict(zip(axes, twisted, strict=True))}
        rules[kind] = {SIMULTANEOUS: (shaken + twisted.max(axis=0), np.array(axes)[first_largest_along(twisted)])}
    return {"axes": axes, "torsion": AMPLIFIED_PART if AMPLIFIED_PART in parts.values() else TORSION_PART,
            "effects": effects, "rules": rules, "governing": SIMULTANEOUS}


def lateral_sets(result: dict, kind: str) -> list:
    if result["governing"] == SIMULTANEOUS:
        return [("both", result["rules"][kind][SIMULTANEOUS][0])]
    effects = {axis: result["effects"][axis][kind] for axis in result["axes"]}
    if result["governing"] != HUNDRED_THIRTY:
        return list(effects.items())
    first, second = effects["x"], effects["y"]
    return [("x", first + ORTHOGONAL_SHARE * second), ("y", ORTHOGONAL_SHARE * first + second)]


def design_forces(block: dict, factors, amplified: bool, category: str) -> dict:
    if block.get("source") == TIME_HISTORY:
        return simultaneous(block, factors, amplified)
    return combined(block, factors, amplified, category)


def first_largest(values):
    import numpy as np

    values = np.asarray(values)
    peak = values.max()
    return np.unravel_index(int(np.argmax(values >= peak - TIE_RELATIVE * abs(peak))), values.shape)


def first_largest_along(values):
    import numpy as np

    values = np.asarray(values)
    peak = values.max(axis=0)
    return (values >= peak - TIE_RELATIVE * np.abs(peak)).argmax(axis=0)


def largest(values, names, pick):
    index = first_largest(values[:, pick])
    return int(index[0]), names[pick[index[1]]], float(values[:, pick].max())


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


def history_rows(block: dict) -> list:
    import numpy as np

    return story_rows(block, {"rules": {kind: {PEAK: (np.array(block[PEAK][kind]), None)} for kind in ("columns", "beams")}})


def design_block(report: dict, factors: dict, amplified: bool, category: str) -> dict:
    block = report[KEY]
    result = combined(block, factors, amplified, category)
    return {
        "code": CODE, "clause": "8.1.3.3" if category == "D" else "8.1.3.1" if category == "B" else "8.1.3.2",
        "seismic_design_category": category, "directions": result["axes"], "torsion": result["torsion"],
        "force_factor": factors, "orthogonal_share": ORTHOGONAL_SHARE, "rules": list(result["rules"]["columns"]),
        "governing_rule": result["governing"], "stories": story_rows(block, result),
    }


def suite_design_block(summary: dict, reduction: float, corrections: dict, amplified: bool, category: str) -> dict:
    block = summary[KEY]
    direction = max(corrections, key=corrections.get)
    factor = reduction * corrections[direction]
    result = simultaneous(block, factor, amplified)
    return {
        "code": CODE, "clause": TIME_HISTORY_CLAUSE, "method": TIME_HISTORY, "seismic_design_category": category,
        "directions": result["axes"], "torsion": result["torsion"], "statistic": block["statistic"],
        "force_factor": factor, "correction_factor": corrections[direction], "correction_direction": direction,
        "rules": [SIMULTANEOUS], "governing_rule": SIMULTANEOUS, "stories": story_rows(block, result),
    }


def member_place(kind: str, member: dict) -> tuple:
    if kind == "columns":
        return "column", member["story"], member["x_m"], member["y_m"], member["x_m"], member["y_m"]
    return f"beam_{member['direction']}", member["level"], *member["start_xy_m"], *member["end_xy_m"]


def history_member_csv(report: dict) -> str:
    block = report[KEY]
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "force", "elastic_peak"))
    for kind, names in (("columns", block["column_forces"]), ("beams", block["beam_forces"])):
        for member, peak in zip(block[kind], block[PEAK][kind], strict=True):
            for name, value in zip(names, peak, strict=True):
                writer.writerow((*member_place(kind, member), name, value))
    return buffer.getvalue()


def suite_member_csv(summary: dict, design: dict) -> str:
    block = summary[KEY]
    governing = design[KEY]
    result = simultaneous(block, governing["force_factor"], governing["torsion"] == AMPLIFIED_PART)
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    axes = result["axes"]
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "force",
                     *(row["name"] for row in summary["records"]), f"suite_{block['statistic']}", "force_factor",
                     "design_of_records", *(f"design_accidental_torsion_{axis}" for axis in axes), "design_value"))
    for kind, names in (("columns", block["column_forces"]), ("beams", block["beam_forces"])):
        effects, (values, _) = result["effects"][kind], result["rules"][kind][SIMULTANEOUS]
        for index, member in enumerate(block[kind]):
            for component, name in enumerate(names):
                writer.writerow((*member_place(kind, member), name,
                                 *(record[index][component] for record in block["records"][kind]),
                                 block["design"][kind][index][component], governing["force_factor"],
                                 effects["records"][index, component],
                                 *(effects["torsion"][axis][index, component] for axis in axes), values[index, component]))
    return buffer.getvalue()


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
            place = member_place(kind, member)
            for component, name in enumerate(names):
                values = [result["rules"][kind][rule][0][index, component] for rule in rules]
                writer.writerow((*place, name, *(result["effects"][axis][kind][index, component] for axis in axes), *values,
                                 result["governing"], result["rules"][kind][result["governing"]][0][index, component]))
    return buffer.getvalue()
