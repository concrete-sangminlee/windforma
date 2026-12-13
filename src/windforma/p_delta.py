"""Let floor weights act on a rigid-diaphragm OpenSees frame as a linearised P-Δ effect and state it independently."""

from .frame_analysis import solve_modes


AXES = ("x", "y")
NEGLIGIBLE_COEFFICIENT = 0.10
LARGEST_CODE_COEFFICIENT = 0.25
TRANSFORMATION = 3
PATTERN = 3
SWAY_PATTERN = 4
STRUT_INERTIA_RATIO = 1e-12
METHOD = "linearised_story_p_delta_with_floor_weights_on_pin_ended_struts_at_every_column_line"


def line_shares(lines):
    edges = [lines[0], *((a + b) / 2 for a, b in zip(lines, lines[1:])), lines[-1]]
    return [(upper - lower) / (lines[-1] - lines[0]) for lower, upper in zip(edges, edges[1:])]


def column_shares(frame):
    along_x, along_y = line_shares(frame.xs), line_shares(frame.ys)
    return [along_x[i] * along_y[j] for i, j in frame.lines]


def story_loads(floor_loads):
    import numpy as np

    return np.cumsum(np.asarray(floor_loads, dtype=float)[::-1])[::-1]


def geometric_stiffness(frame, floor_loads):
    import numpy as np

    count = len(frame.zs)
    plan = np.zeros((3, 3))
    for share, (xi, eta) in zip(column_shares(frame), frame.offsets(), strict=True):
        plan += share * np.array([[1., 0., -eta], [0., 1., xi], [-eta, xi, xi * xi + eta * eta]])
    matrix = np.zeros((3 * count, 3 * count))
    for k, (load, height) in enumerate(zip(story_loads(floor_loads), frame.heights, strict=True)):
        story = load / height * plan
        upper = slice(3 * k, 3 * k + 3)
        matrix[upper, upper] += story
        if k:
            lower = slice(3 * k - 3, 3 * k)
            matrix[lower, lower] += story
            matrix[lower, upper] -= story
            matrix[upper, lower] -= story
    return matrix


def critical_load_factor(elastic, geometric):
    import numpy as np

    lower = np.linalg.cholesky(elastic)
    reduced = np.linalg.solve(lower, np.linalg.solve(lower, geometric).T)
    return 1 / float(np.linalg.eigvalsh((reduced + reduced.T) / 2)[-1])


def effective_system(elastic, geometric, mass):
    import numpy as np

    factor = critical_load_factor(elastic, geometric)
    if not factor > 1:
        raise ValueError(f"The frame is unstable under this gravity load: it buckles sideways at {factor:.3g} times the load. "
                         "Stiffen the frame or reduce the gravity load.")
    stiffness = elastic - geometric
    root = np.sqrt(mass)
    values, vectors = np.linalg.eigh(stiffness / root[:, None] / root)
    return stiffness, np.sqrt(values), vectors / root[:, None], factor


def stability_coefficients(frame, elastic, floor_loads, lateral):
    import numpy as np

    count = len(frame.zs)
    lateral = np.asarray(lateral, dtype=float)
    shear = np.cumsum(lateral[::-1])[::-1]
    above, heights = story_loads(floor_loads), np.array(frame.heights)
    coefficients = {}
    for d, axis in enumerate(AXES):
        force = np.zeros(3 * count)
        force[d::3] = lateral
        sway = np.linalg.solve(elastic, force)[d::3]
        coefficients[axis] = above * np.diff(sway, prepend=0.) / (shear * heights)
    return coefficients


def strut_node(frame, level, index):
    return frame.masters[-1] + 1 + level * frame.per_level + index


def lean(ops, frame, floor_loads):
    column, young = frame.sections["column"], frame.model["youngs_modulus_pa"]
    slender = STRUT_INERTIA_RATIO * min(column["inertia_for_x_sway_m4"], column["inertia_for_y_sway_m4"])
    for level, z in enumerate((0.0, *frame.zs)):
        for index, (i, j) in enumerate(frame.lines):
            ops.node(strut_node(frame, level, index), float(frame.xs[i]), float(frame.ys[j]), float(z))
            ops.fix(strut_node(frame, level, index), *((1, 1, 1, 1, 1, 1) if level == 0 else (0, 0, 0, 1, 1, 0)))
        if level:
            ops.rigidDiaphragm(3, frame.masters[level - 1], *(strut_node(frame, level, index) for index in range(frame.per_level)))
    ops.geomTransf("PDelta", TRANSFORMATION, 1., 0., 0.)
    tag = len(frame.columns) + len(frame.beams)
    for level in range(1, len(frame.zs) + 1):
        for index in range(frame.per_level):
            tag += 1
            ops.element("elasticBeamColumn", tag, strut_node(frame, level - 1, index), strut_node(frame, level, index),
                        column["area_m2"], young, frame.sections["shear_modulus_pa"], slender, slender, slender, TRANSFORMATION)
    ops.timeSeries("Constant", PATTERN)
    ops.pattern("Plain", PATTERN, PATTERN)
    for level, load in enumerate(floor_loads, 1):
        for index, share in enumerate(column_shares(frame)):
            ops.load(strut_node(frame, level, index), 0., 0., -float(share * load), 0., 0., 0.)
    ops.integrator("LoadControl", 0.)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise ValueError("OpenSees could not solve the frame under its gravity load")
    ops.loadConst("-time", 0.)
    ops.wipeAnalysis()
    ops.constraints("Transformation")
    ops.numberer("RCM")
    ops.system("UmfPack")
    ops.algorithm("Linear")


def loaded_modes(ops, frame, requested, floor_loads):
    return solve_modes(ops, frame, requested, lambda: lean(ops, frame, floor_loads))


def loaded_sway(ops, frame, floor_loads, loads):
    import numpy as np

    frame.build(ops)
    lean(ops, frame, floor_loads)
    ops.timeSeries("Linear", SWAY_PATTERN)
    ops.pattern("Plain", SWAY_PATTERN, SWAY_PATTERN)
    frame.apply(ops, loads)
    ops.integrator("LoadControl", 1.)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise ValueError("OpenSees could not solve the frame under gravity and the reference lateral load")
    state = np.array(frame.master_state(ops))
    shears = np.zeros((len(frame.zs), 2))
    for tag, level, _, _ in frame.columns:
        end = ops.eleForce(tag)
        shears[level - 1] += end[6:8]
    return state, shears


def sway_error(frame, elastic, stiffness, loads, state, shears, floors):
    import numpy as np

    count = len(frame.zs)
    expected = np.linalg.solve(stiffness, np.array(loads["diaphragm"], dtype=float).reshape(-1))
    carried = np.cumsum((elastic @ expected).reshape(count, 3)[::-1, :2], axis=0)[::-1]
    worst = float(np.max(np.abs(shears - carried)) / np.max(np.abs(carried)))
    for d, floor in enumerate(floors):
        scale = float(np.max(np.abs(expected[d::3])))
        if scale > floor:
            worst = max(worst, float(np.max(np.abs(state[d::3] - expected[d::3])) / scale))
    return worst


def summary(frame, floor_loads, coefficients, factor, first_order_omega, omega):
    from math import pi

    above = story_loads(floor_loads)
    stories = [{"id": story, "load_above_n": float(above[k]),
                "stability_coefficient": {axis: float(coefficients[axis][k]) for axis in AXES}}
               for k, story in enumerate(frame.ids)]
    value, story, axis = max((row["stability_coefficient"][axis], row["id"], axis) for row in stories for axis in AXES)
    return {
        "method": METHOD, "floor_load_n": [float(load) for load in floor_loads], "total_load_n": float(above[0]),
        "column_load_share": {"x": line_shares(frame.xs), "y": line_shares(frame.ys)},
        "first_order_period_s": [2 * pi / float(value) for value in first_order_omega],
        "period_ratio": float(first_order_omega[0] / omega[0]), "critical_load_factor": factor,
        "stories": stories, "largest_stability_coefficient": {"value": value, "story": story, "axis": axis},
        "negligible_below": NEGLIGIBLE_COEFFICIENT, "largest_code_limit": LARGEST_CODE_COEFFICIENT,
    }
