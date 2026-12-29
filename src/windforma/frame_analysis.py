"""Analyze a rigid-diaphragm moment frame in OpenSees under simultaneous CFD story loads."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import hypot, isfinite, pi
from pathlib import Path

from . import building_checks
from .building_response import ramp_response, trace_check
from .drift_check import DriftLimitError
from .structural_import import ABSOLUTE_TOLERANCE, RELATIVE_TOLERANCE, verify_story_import


KIND = "opensees_frame_response"
LIMITS = {"reciprocity_relative": 1e-9, "frequency_relative": 1e-6, "kinematics_relative": 1e-9, "trace_relative": 0.005,
          "displacement_floor_m": 1e-9, "rotation_floor_rad": 1e-10, "drift_ratio_floor": 1e-10}
GRAVITY_LIMIT = 1e-6
MAX_LINES = 24
MAX_ELEMENTS = 6000
FULL_EIGEN_EQUATIONS = 1500
POSITIVE = ("youngs_modulus_pa", "column_width_x_m", "column_depth_y_m", "beam_width_m", "beam_depth_m", "ramp_s", "duration_s")
LINES = ("column_lines_x_m", "column_lines_y_m")
DOF = ("ux_m", "uy_m", "rz_rad")
PERMANENT_MASSES = "permanent_mass_kg_by_story"


def number(value):
    return type(value) in (int, float) and isfinite(value)


def read_frame_model(raw, ids):
    model = json.loads(raw)
    keys = {"schema_version", *POSITIVE, *LINES, "poisson_ratio", "mass_kg_by_story", "first_mode_damping_ratio",
            "time_steps", "modes"}
    if not isinstance(model, dict) or set(model) != keys or type(model["schema_version"]) is not int or model["schema_version"] != 1:
        raise ValueError("Use the version 1 frame model fields")
    for key in LINES:
        lines = model[key]
        if (not isinstance(lines, list) or not 2 <= len(lines) <= MAX_LINES or not all(map(number, lines))
                or any(a >= b for a, b in zip(lines, lines[1:]))):
            raise ValueError(f"Specify 2 to {MAX_LINES} increasing column line coordinates in each plan direction")
    masses = model["mass_kg_by_story"]
    if not isinstance(masses, dict) or set(masses) != set(ids):
        raise ValueError("Specify one mass for every story in the selected load case")
    if any(not number(v) or v <= 0 for v in (*(model[k] for k in POSITIVE), *masses.values())):
        raise ValueError("Mass, stiffness, section and timing inputs must be positive and finite")
    building_checks.check_sizes(model)
    building_checks.check_floor_masses(model, masses)
    ratio, damping = model["poisson_ratio"], model["first_mode_damping_ratio"]
    if not number(ratio) or not 0 <= ratio < 0.5 or not number(damping) or not 0 <= damping < 1:
        raise ValueError("Specify Poisson's ratio in [0, 0.5) and an underdamped first-mode ratio in [0, 1)")
    steps, modes = model["time_steps"], model["modes"]
    if type(steps) is not int or steps < 1 or type(modes) is not int or modes < 1 or model["ramp_s"] > model["duration_s"]:
        raise ValueError("Specify positive whole numbers of time steps and modes, and a ramp within the record")
    elements = element_count(len(model[LINES[0]]), len(model[LINES[1]]), len(ids))
    if elements > MAX_ELEMENTS:
        raise ValueError(f"The frame has {elements:,} members. Use at most {MAX_ELEMENTS:,} columns and beams.")
    return model


def element_count(nx, ny, levels):
    return levels * (nx * ny + (nx - 1) * ny + nx * (ny - 1))


def rectangle(width, depth):
    long, short = max(width, depth), min(width, depth)
    torsion = long * short**3 * (1 / 3 - 0.21 * short / long * (1 - short**4 / (12 * long**4)))
    return {"area_m2": width * depth, "torsion_constant_m4": torsion}


def section_properties(model):
    bx, by = model["column_width_x_m"], model["column_depth_y_m"]
    width, depth = model["beam_width_m"], model["beam_depth_m"]
    return {
        "shear_modulus_pa": model["youngs_modulus_pa"] / (2 * (1 + model["poisson_ratio"])),
        "column": {**rectangle(bx, by), "inertia_for_x_sway_m4": by * bx**3 / 12, "inertia_for_y_sway_m4": bx * by**3 / 12},
        "beam": {**rectangle(width, depth), "inertia_vertical_bending_m4": width * depth**3 / 12,
                 "inertia_lateral_bending_m4": depth * width**3 / 12},
    }


class Frame:
    def __init__(self, model, stories):
        self.xs, self.ys = model[LINES[0]], model[LINES[1]]
        self.zs = [s["node_xyz_m"][2] for s in stories]
        if any(top <= bottom for bottom, top in zip([0.0, *self.zs], self.zs)):
            raise ValueError("Frame levels require strictly increasing node heights above the fixed base")
        self.ids = [s["id"] for s in stories]
        self.heights = [top - bottom for bottom, top in zip([0.0, *self.zs], self.zs)]
        self.center = (self.xs[0] / 2 + self.xs[-1] / 2, self.ys[0] / 2 + self.ys[-1] / 2)
        self.plan = (self.xs[-1] - self.xs[0], self.ys[-1] - self.ys[0])
        self.masses = [model["mass_kg_by_story"][i] for i in self.ids]
        self.permanent_masses = [model.get(PERMANENT_MASSES, model["mass_kg_by_story"])[i] for i in self.ids]
        self.inertias = [m * (self.plan[0]**2 + self.plan[1]**2) / 12 for m in self.masses]
        self.model, self.sections = model, section_properties(model)
        self.per_level = len(self.xs) * len(self.ys)
        self.lines = [(i, j) for i in range(len(self.xs)) for j in range(len(self.ys))]
        self.masters = [(len(self.zs) + 1) * self.per_level + k for k in range(1, len(self.zs) + 1)]
        self.columns, self.beams = [], []
        tag = 0
        for k in range(1, len(self.zs) + 1):
            for i, j in self.lines:
                tag += 1
                self.columns.append((tag, k, i, j))
            for i in range(len(self.xs) - 1):
                for j in range(len(self.ys)):
                    tag += 1
                    self.beams.append((tag, k, i, j, "x"))
            for i in range(len(self.xs)):
                for j in range(len(self.ys) - 1):
                    tag += 1
                    self.beams.append((tag, k, i, j, "y"))

    def node(self, level, i, j):
        return 1 + level * self.per_level + i * len(self.ys) + j

    def offsets(self):
        return [(self.xs[i] - self.center[0], self.ys[j] - self.center[1]) for i, j in self.lines]

    def build(self, ops):
        young, shear = self.model["youngs_modulus_pa"], self.sections["shear_modulus_pa"]
        column, beam = self.sections["column"], self.sections["beam"]
        ops.model("basic", "-ndm", 3, "-ndf", 6)
        for level, z in enumerate((0.0, *self.zs)):
            for i, j in self.lines:
                ops.node(self.node(level, i, j), float(self.xs[i]), float(self.ys[j]), float(z))
                if level == 0:
                    ops.fix(self.node(level, i, j), 1, 1, 1, 1, 1, 1)
        for level, (tag, z, mass, inertia) in enumerate(zip(self.masters, self.zs, self.masses, self.inertias, strict=True), 1):
            ops.node(tag, float(self.center[0]), float(self.center[1]), float(z))
            ops.fix(tag, 0, 0, 1, 1, 1, 0)
            ops.rigidDiaphragm(3, tag, *(self.node(level, i, j) for i, j in self.lines))
            ops.mass(tag, float(mass), float(mass), 0., 0., 0., float(inertia))
        ops.geomTransf("Linear", 1, 1., 0., 0.)
        ops.geomTransf("Linear", 2, 0., 0., 1.)
        for tag, level, i, j in self.columns:
            ops.element("elasticBeamColumn", tag, self.node(level - 1, i, j), self.node(level, i, j), column["area_m2"], young,
                        shear, column["torsion_constant_m4"], column["inertia_for_x_sway_m4"], column["inertia_for_y_sway_m4"], 1)
        for tag, level, i, j, direction in self.beams:
            end = self.node(level, i + 1, j) if direction == "x" else self.node(level, i, j + 1)
            ops.element("elasticBeamColumn", tag, self.node(level, i, j), end, beam["area_m2"], young, shear,
                        beam["torsion_constant_m4"], beam["inertia_vertical_bending_m4"], beam["inertia_lateral_bending_m4"], 2)
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("UmfPack")
        ops.algorithm("Linear")

    def apply(self, ops, loads):
        for tag, (fx, fy, mz) in zip(self.masters, loads["diaphragm"], strict=True):
            ops.load(tag, float(fx), float(fy), 0., 0., 0., float(mz))
        for level, forces in enumerate(loads["column_vertical"], 1):
            for (i, j), force in zip(self.lines, forces, strict=True):
                ops.load(self.node(level, i, j), 0., 0., float(force), 0., 0., 0.)

    def master_state(self, ops):
        return [ops.nodeDisp(tag, dof) for tag in self.masters for dof in (1, 2, 6)]


def transfer_loads(frame, stories):
    import numpy as np

    offsets = np.array(frame.offsets())
    xi, eta = offsets[:, 0], offsets[:, 1]
    system = np.array([[len(xi), xi.sum(), eta.sum()], [eta.sum(), (xi * eta).sum(), (eta**2).sum()],
                       [-xi.sum(), -(xi**2).sum(), -(xi * eta).sum()]])
    diaphragm, vertical, rows = [], [], []
    for story in stories:
        fx, fy, fz, mx, my, mz = story["imported_at_node"]
        dx, dy = story["node_xyz_m"][0] - frame.center[0], story["node_xyz_m"][1] - frame.center[1]
        at_center = [fx, fy, fz, mx + dy * fz, my - dx * fz, mz + dx * fy - dy * fx]
        a, b, c = np.linalg.solve(system, at_center[2:5])
        forces = a + b * xi + c * eta
        diaphragm.append((fx, fy, at_center[5]))
        vertical.append(forces)
        rows.append({"id": story["id"], "at_schedule_node": list(story["imported_at_node"]), "at_mass_center": at_center,
                     "column_vertical_force_n": forces.tolist()})
    return {"diaphragm": diaphragm, "column_vertical": vertical}, rows


def applied_resultant(stories):
    import numpy as np

    total = np.zeros(6)
    for story in stories:
        load = np.array(story["imported_at_node"])
        total[:3] += load[:3]
        total[3:] += load[3:] + np.cross(story["node_xyz_m"], load[:3])
    return total


def solve_static(ops, frame, loads):
    import numpy as np

    frame.build(ops)
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    frame.apply(ops, loads)
    ops.integrator("LoadControl", 1.)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise ValueError("OpenSees could not solve the frame under the pressure loads")
    ops.reactions()
    reaction = np.zeros(6)
    for i, j in frame.lines:
        support = np.array(ops.nodeReaction(frame.node(0, i, j)))
        reaction[:3] += support[:3]
        reaction[3:] += support[3:] + np.cross((frame.xs[i], frame.ys[j], 0.), support[:3])
    state = np.array(frame.master_state(ops)).reshape(-1, 3)
    scale = max(float(np.max(np.abs(state[:, :2]))), LIMITS["displacement_floor_m"])
    error = 0.
    for level, (ux, uy, rz) in enumerate(state, 1):
        for (i, j), (dx, dy) in zip(frame.lines, frame.offsets(), strict=True):
            actual = ops.nodeDisp(frame.node(level, i, j))
            error = max(error, abs(actual[0] - (ux - rz * dy)), abs(actual[1] - (uy + rz * dx)),
                        abs(actual[5] - rz) * max(frame.plan))
    columns = []
    for tag, level, i, j in frame.columns:
        end = ops.eleForce(tag)
        columns.append({"story": frame.ids[level - 1], "x_m": frame.xs[i], "y_m": frame.ys[j], "axial_n": end[8],
                        "shear_x_n": end[6], "shear_y_n": end[7], "torsion_nm": end[11],
                        "moment_bottom_xy_nm": end[3:5], "moment_top_xy_nm": end[9:11]})
    beams = []
    for tag, level, i, j, direction in frame.beams:
        end = ops.eleForce(tag)
        bending = 4 if direction == "x" else 3
        other = (frame.xs[i + 1], frame.ys[j]) if direction == "x" else (frame.xs[i], frame.ys[j + 1])
        beams.append({"level": frame.ids[level - 1], "direction": direction, "start_xy_m": [frame.xs[i], frame.ys[j]],
                      "end_xy_m": list(other), "shear_z_n": end[8], "moment_start_nm": end[bending],
                      "moment_end_nm": end[6 + bending]})
    flexibility = np.zeros((state.size, state.size))
    for column in range(state.size):
        ops.remove("loadPattern", column + 1)
        ops.reset()
        ops.pattern("Plain", column + 2, 1)
        unit = [0.] * 6
        unit[(0, 1, 5)[column % 3]] = 1.
        ops.load(frame.masters[column // 3], *unit)
        if ops.analyze(1) != 0:
            raise ValueError("OpenSees could not solve a unit diaphragm load")
        flexibility[:, column] = frame.master_state(ops)
    return reaction, state, error / scale, columns, beams, flexibility


def solve_modes(ops, frame, requested, prepare=None):
    import numpy as np

    frame.build(ops)
    if prepare is not None:
        prepare()
    available = 3 * len(frame.zs)
    equations = 6 * frame.per_level * len(frame.zs)
    if 2 * requested <= available:
        count, solver = requested, ()
    elif equations <= FULL_EIGEN_EQUATIONS:
        count, solver = min(requested, available), ("-fullGenLapack",)
    else:
        count, solver = available // 2, ()
    values = np.asarray(ops.eigen(*solver, count), dtype=float)
    if values.shape != (count,) or not np.all(np.isfinite(values)) or np.any(values <= 0):
        raise ValueError("OpenSees returned invalid frame frequencies")
    shapes = np.array([[ops.nodeEigenvector(tag, mode, dof) for tag in frame.masters for dof in (1, 2, 6)]
                       for mode in range(1, count + 1)])
    return np.sqrt(values), shapes


def solve_history(ops, frame, loads, omega, steps):
    import numpy as np

    model = frame.model
    frame.build(ops)
    ops.rayleigh(2 * model["first_mode_damping_ratio"] * float(omega), 0., 0., 0.)
    ops.timeSeries("Path", 1, "-time", 0., model["ramp_s"], 2 * model["duration_s"], "-values", 0., 1., 1.)
    ops.pattern("Plain", 1, 1)
    frame.apply(ops, loads)
    ops.integrator("Newmark", 0.5, 0.25)
    ops.analysis("Transient")
    dt = model["duration_s"] / steps
    history = [frame.master_state(ops)]
    for step in range(1, steps + 1):
        if ops.analyze(1, dt) != 0:
            raise ValueError(f"OpenSees frame transient solve failed at {ops.getTime():g} s")
        if abs(ops.getLoadFactor(1) - min(step * dt / model["ramp_s"], 1.)) > 1e-9:
            raise ValueError("OpenSees applied load factor differs from the prescribed ramp and hold")
        history.append(frame.master_state(ops))
    return np.asarray(history)


def drift_fields(frame, state):
    import numpy as np

    lower = np.concatenate((np.zeros_like(state[..., :1, :]), state[..., :-1, :]), axis=-2)
    change = (state - lower) / np.array(frame.heights)[:, None]
    half_x, half_y = frame.plan[0] / 2, frame.plan[1] / 2
    ux, uy, rz = change[..., 0], change[..., 1], change[..., 2]
    return {"x": {"center": ux, "edges": ((frame.ys[0], ux + rz * half_y), (frame.ys[-1], ux - rz * half_y))},
            "y": {"center": uy, "edges": ((frame.xs[0], uy - rz * half_x), (frame.xs[-1], uy + rz * half_x))}}


def governing(edges, level, times=None):
    import numpy as np

    best = None
    for position, values in edges:
        series = values[..., level]
        index = int(np.argmax(np.abs(series))) if times is not None else None
        signed = float(series[index]) if times is not None else float(series)
        if best is None or abs(signed) > abs(best["signed"]):
            best = {"signed": signed, "edge_m": position}
            if times is not None:
                best["time_s"] = float(times[index])
    return best


def modal_rows(frame, omega, reference, shapes):
    import numpy as np

    mass = np.array([v for m, inertia in zip(frame.masses, frame.inertias, strict=True) for v in (m, m, inertia)])
    totals = (sum(frame.masses), sum(frame.masses), sum(frame.inertias))
    rows = []
    for index, (value, shape) in enumerate(zip(omega, shapes, strict=True)):
        generalized = float(shape @ (mass * shape))
        ratios = [float((shape[d::3] @ mass[d::3])**2 / generalized / totals[d]) for d in range(3)]
        levels = shape.reshape(-1, 3)
        peak = max(hypot(ux - rz * dy, uy + rz * dx) for ux, uy, rz in levels
                   for dx in (-frame.plan[0] / 2, frame.plan[0] / 2) for dy in (-frame.plan[1] / 2, frame.plan[1] / 2))
        axis = int(np.argmax(ratios))
        scale = (-1 if levels[-1][axis] < 0 else 1) / peak
        rows.append({"mode": index + 1, "period_s": 2 * pi / float(value), "frequency_hz": float(value) / (2 * pi),
                     "reference_frequency_hz": float(reference[index]) / (2 * pi),
                     "effective_mass_ratio": dict(zip(("x", "y", "rz"), ratios, strict=True)),
                     "direction": ("x", "y", "torsion")[axis],
                     "shape": [dict(zip(DOF, (row * scale).tolist(), strict=True)) for row in levels]})
    return rows


def drift_assessment(levels, limit_pct):
    try:
        limit = float(limit_pct)
    except (ValueError, TypeError, OverflowError):
        limit = 0.0
    if not isfinite(limit) or limit <= 0 or isinstance(limit_pct, bool):
        raise DriftLimitError("Enter a finite drift limit greater than zero, in percent.")
    intervals = []
    for level in levels:
        for axis in ("x", "y"):
            peak = level["peak_drift_ratio"][axis]
            magnitude = abs(peak["signed"]) * 100
            used = magnitude / limit * 100
            if not isfinite(used):
                raise DriftLimitError("The drift utilization exceeds the numeric range. Check the limit and drift units.")
            intervals.append({"id": level["id"], "axis": axis, "lower_z_m": level["z_m"] - level["height_m"], "upper_z_m": level["z_m"],
                              "signed_peak_pct": peak["signed"] * 100, "time_s": peak["time_s"], "edge_m": peak["edge_m"],
                              "utilization_pct": used,
                              "status": "exceeds" if magnitude > limit else "at_limit" if magnitude == limit else "within"})
    index = max(range(len(intervals)), key=lambda i: abs(intervals[i]["signed_peak_pct"]))
    return {"limit_pct": limit, "intervals": intervals, "governing_index": index,
            "exceeded_count": sum(row["status"] == "exceeds" for row in intervals)}


def analyze_frame(case: Path, loads_raw: bytes, schedule_raw: bytes, model_raw: bytes, selection=None, drift_limit_pct=None,
                  combination=None, beam_materials=None, column_bars=None, bar_sizes=None):
    from . import load_combinations, rc_bars, rc_beams, rc_columns, rc_cutoffs, rc_joints, wind_combinations

    if combination is not None:
        combination = wind_combinations.read_inputs(combination)
    elif beam_materials is not None:
        raise ValueError("A beam design needs the load combinations: give the live load and the multiplier of the wind loads")
    transfer = verify_story_import(case, loads_raw, schedule_raw, selection)
    if not transfer["verified"] or transfer["numerical_screening"] != "screening_checks_passed":
        raise ValueError("Frame analysis requires a verified pressure transfer and a screened source case")
    import numpy as np
    import openseespy.opensees as ops

    stories = transfer["stories"]
    model = read_frame_model(model_raw, [s["id"] for s in stories])
    if beam_materials is not None:
        from .rc_sections import read_materials

        beam_materials = read_materials(beam_materials, model["beam_depth_m"] * 1000.0)
    if column_bars is not None:
        column_bars = rc_columns.read_inputs(model, beam_materials, column_bars)
    bar_sizes = rc_bars.read_inputs(bar_sizes, beam_materials, column_bars)
    frame = Frame(model, stories)
    if beam_materials is not None:
        building = building_checks.check_concrete_building(model, frame.heights, frame.masses, frame.ids, beam_materials["concrete_strength_mpa"])
    loads, load_rows = transfer_loads(frame, stories)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the frame analysis")
    try:
        reaction, static, kinematics, columns, beams, flexibility = solve_static(ops, frame, loads)
        ops.wipe()
        omega, shapes = solve_modes(ops, frame, model["modes"])
        ops.wipe()
        steps = model["time_steps"]
        history = solve_history(ops, frame, loads, omega[0], steps).reshape(steps + 1, -1, 3)
        gravity = None
        if combination is not None:
            ops.wipe()
            gravity = load_combinations.gravity_forces(ops, frame, {
                key: value for key, value in combination.items() if key != wind_combinations.MULTIPLIER})
        frame_state = None
        if beam_materials is not None:
            ops.wipe()
            frame_state = rc_columns.stability(ops, frame, beam_materials["concrete_strength_mpa"])
    finally:
        ops.wipe()
    target = applied_resultant(stories)
    scale = float(np.max(np.abs(flexibility)))
    reciprocity = float(np.max(np.abs(flexibility - flexibility.T)) / scale)
    mass = np.array([v for m, inertia in zip(frame.masses, frame.inertias, strict=True) for v in (m, m, inertia)])
    times = np.linspace(0., model["duration_s"], steps + 1)
    reference_omega, reference = ramp_response((flexibility + flexibility.T) / 2, mass, static.reshape(-1),
                                               model["first_mode_damping_ratio"], model["ramp_s"], times)
    reference = reference.reshape(steps + 1, -1, 3)
    frequency_error = float(np.max(np.abs(omega / reference_omega[:len(omega)] - 1)))
    traces = {"ux_m": trace_check(reference[..., 0], history[..., 0], LIMITS["displacement_floor_m"]),
              "uy_m": trace_check(reference[..., 1], history[..., 1], LIMITS["displacement_floor_m"]),
              "rz_rad": trace_check(reference[..., 2], history[..., 2], LIMITS["rotation_floor_rad"])}
    static_drift, actual_drift, reference_drift = (drift_fields(frame, state) for state in (static, history, reference))
    drift_traces = {f"{axis}_at_{position:g}_m": trace_check(expected, measured, LIMITS["drift_ratio_floor"])
                    for axis in ("x", "y")
                    for (position, expected), (_, measured) in zip(reference_drift[axis]["edges"], actual_drift[axis]["edges"], strict=True)}
    shears = []
    for k, story in enumerate(frame.ids):
        selected = [c for c in columns if c["story"] == story]
        above = np.sum(np.array(loads["diaphragm"])[k:, :2], axis=0)
        shears.append((sum(c["shear_x_n"] for c in selected), sum(c["shear_y_n"] for c in selected), *above))
    shears = np.array(shears)
    checks = {
        "support_equilibrium": bool(np.allclose(-reaction, target, atol=ABSOLUTE_TOLERANCE, rtol=RELATIVE_TOLERANCE)),
        "story_shear_equilibrium": bool(np.allclose(shears[:, :2], shears[:, 2:], atol=ABSOLUTE_TOLERANCE, rtol=RELATIVE_TOLERANCE)),
        "diaphragm_kinematics": kinematics <= LIMITS["kinematics_relative"],
        "flexibility_reciprocity": reciprocity <= LIMITS["reciprocity_relative"],
        "modal_frequencies": frequency_error <= LIMITS["frequency_relative"],
        "displacement_time_history": all(t["passed"] for t in traces.values()),
        "drift_time_history": all(t["passed"] for t in drift_traces.values()),
    }
    levels = []
    for k, story in enumerate(frame.ids):
        peaks = {}
        for d, axis in enumerate(("x", "y")):
            index = int(np.argmax(np.abs(history[:, k, d])))
            peaks[axis] = {"signed": float(history[index, k, d]), "time_s": float(times[index])}
        levels.append({
            "id": story, "z_m": frame.zs[k], "height_m": frame.heights[k], "mass_kg": frame.masses[k],
            "rotational_inertia_kg_m2": frame.inertias[k], "story_shear_xy_n": shears[k, :2].tolist(),
            "static": dict(zip(DOF, static[k].tolist(), strict=True)),
            "static_drift_ratio": {axis: {"center": float(static_drift[axis]["center"][k]),
                                          **governing(static_drift[axis]["edges"], k)} for axis in ("x", "y")},
            "peak_displacement_m": peaks,
            "peak_drift_ratio": {axis: governing(actual_drift[axis]["edges"], k, times) for axis in ("x", "y")},
            "history": {name: history[:, k, d].tolist() for d, name in enumerate(DOF)}})
    roof = max((abs(static[-1, d]), d) for d in (0, 1))[1]
    amplification = abs(levels[-1]["peak_displacement_m"]["xy"[roof]]["signed"]) / abs(static[-1, roof]) if static[-1, roof] else None
    hashes = {**transfer["sha256"], "case_inputs": sha256((case / "inputs.json").read_bytes()).hexdigest(),
              "model": sha256(model_raw).hexdigest()}
    report = {
        "schema_version": 1, "kind": KIND, "verified": all(checks.values()), "checks": checks, "load_case": transfer["load_case"],
        "wind_from_deg": transfer["wind_from_deg"], "openfoam_build": transfer["openfoam_build"],
        "opensees_version": transfer["opensees_version"], "numerical_screening": transfer["numerical_screening"],
        "pressure_transfer_checks": transfer["checks"], "sha256": hashes, "model": model, "tolerances": LIMITS,
        "load_history": "All story forces and couples rise linearly from zero to full load, then remain constant.",
        "frame": {"type": "fixed_base_linear_elastic_3d_moment_frame_with_rigid_diaphragms",
                  "column_lines_x_m": frame.xs, "column_lines_y_m": frame.ys, "mass_center_xy_m": list(frame.center),
                  "plan_m": list(frame.plan), "column_count": len(frame.columns), "beam_count": len(frame.beams),
                  "sections": frame.sections, "mass_damping_per_s": 2 * model["first_mode_damping_ratio"] * float(omega[0])},
        "loads": load_rows, "applied_at_origin": target.tolist(), "reaction_at_origin": reaction.tolist(),
        "base_shear_n": hypot(*reaction[:2]), "overturning_moment_nm": hypot(*reaction[3:5]),
        "errors": {"diaphragm_kinematics_relative": kinematics, "flexibility_reciprocity_relative": reciprocity,
                   "modal_frequency_relative": frequency_error, "displacement_traces": traces, "edge_drift_traces": drift_traces},
        "roof_dynamic_amplification": amplification, "time_step_s": model["duration_s"] / steps, "time_s": times.tolist(),
        "modes": modal_rows(frame, omega, reference_omega, shapes), "levels": levels,
        "roof_reference_history": {name: reference[:, -1, d].tolist() for d, name in enumerate(DOF)},
        "members": {"columns": columns, "beams": beams},
    }
    if gravity is not None:
        report["errors"]["gravity_equilibrium_relative"] = gravity["equilibrium_relative"]
        checks["gravity_equilibrium"] = gravity["equilibrium_relative"] <= GRAVITY_LIMIT
        report["verified"] = all(checks.values())
        report["tolerances"] = {**LIMITS, "gravity_equilibrium_relative": GRAVITY_LIMIT}
        report[load_combinations.KEY] = gravity
        report[load_combinations.DESIGN_KEY] = wind_combinations.design_block(
            report["members"], gravity, combination[wind_combinations.MULTIPLIER])
    if beam_materials is not None:
        design = wind_combinations.beam_design(report["members"], gravity, combination[wind_combinations.MULTIPLIER], model,
                                               beam_materials, load_combinations.beam_totals(frame, gravity["floor_load_n_m2"]),
                                               frame_state)
        report["errors"][rc_beams.ERROR] = design["strength_relative"]
        checks[rc_beams.CHECK] = design["strength_relative"] <= rc_beams.ROUND_TRIP_LIMIT
        report["verified"] = all(checks.values())
        report["tolerances"] = {**report["tolerances"], rc_beams.ERROR: rc_beams.ROUND_TRIP_LIMIT}
        report[rc_beams.KEY] = design
        report["building_checks"] = building
    if column_bars is not None:
        rc_columns.add_to(report, wind_combinations.column_design(
            report["members"], gravity, combination[wind_combinations.MULTIPLIER], model, beam_materials, column_bars, frame_state))
    if beam_materials is not None:
        rc_joints.add_to(report, rc_joints.design(report["members"]["columns"], report["members"]["beams"], model, report[rc_beams.KEY],
                                                  frame_state["heights_m"]))
        floor = gravity["floor_load_n_m2"]
        span = rc_cutoffs.span_state(wind_combinations.beam_inputs(
            report["members"], gravity, combination[wind_combinations.MULTIPLIER], model, load_combinations.beam_totals(frame, floor),
            frame_state), frame, floor, report["members"]["beams"], model, report[rc_beams.KEY])
        rc_bars.add_to(report, rc_bars.design(report["members"]["columns"], report["members"]["beams"], model, report[rc_beams.KEY],
                                              report[rc_joints.KEY], frame_state["heights_m"], report.get(rc_columns.KEY),
                                              choices=bar_sizes, span=span), span)
    if drift_limit_pct is not None:
        report["drift_check"] = drift_assessment(levels, drift_limit_pct)
    return report


def level_drift(levels, index, axis):
    level = levels[index]
    upper = level["history"][f"u{axis}_m"]
    lower = levels[index - 1]["history"][f"u{axis}_m"] if index else [0.] * len(upper)
    return [(a - b) / level["height_m"] for a, b in zip(upper, lower, strict=True)]


def frame_history_csv(report):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("time_s", "load_factor", "story_id", "node_z_m", *DOF, "center_drift_x_ratio", "center_drift_y_ratio"))
    ramp, levels = report["model"]["ramp_s"], report["levels"]
    for index, level in enumerate(levels):
        series = [level["history"][name] for name in DOF]
        drifts = [level_drift(levels, index, axis) for axis in ("x", "y")]
        for t, *values in zip(report["time_s"], *series, *drifts, strict=True):
            writer.writerow((t, min(t / ramp, 1.), level["id"], level["z_m"], *values))
    return buffer.getvalue()


def member_csv(report):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("member", "story_or_level", "x_m", "y_m", "end_x_m", "end_y_m", "axial_n", "shear_x_n", "shear_y_n",
                     "shear_z_n", "torsion_nm", "moment_start_x_nm", "moment_start_y_nm", "moment_end_x_nm", "moment_end_y_nm"))
    for c in report["members"]["columns"]:
        writer.writerow(("column", c["story"], c["x_m"], c["y_m"], c["x_m"], c["y_m"], c["axial_n"], c["shear_x_n"],
                         c["shear_y_n"], "", c["torsion_nm"], *c["moment_bottom_xy_nm"], *c["moment_top_xy_nm"]))
    for b in report["members"]["beams"]:
        start, end = b["moment_start_nm"], b["moment_end_nm"]
        moments = ("", start, "", end) if b["direction"] == "x" else (start, "", end, "")
        writer.writerow((f'beam_{b["direction"]}', b["level"], *b["start_xy_m"], *b["end_xy_m"], "", "", "", b["shear_z_n"], "",
                         *moments))
    return buffer.getvalue()
