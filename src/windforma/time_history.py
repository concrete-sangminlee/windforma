"""Run linear time histories of a rigid-diaphragm OpenSees frame under ground motion or gust loading."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import ceil, hypot, isclose, isfinite, pi
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import NamedTuple

from . import member_forces, progress
from .design_spectrum import TARGET_DAMPING, combined_spectrum, design_spectrum, read_target, scale_factor, scaling_periods, scaling_range
from .frame_analysis import (DOF, LINES, MAX_ELEMENTS, MAX_LINES, PERMANENT_MASSES, Frame, applied_resultant, drift_assessment, drift_fields,
                             element_count, governing, modal_rows, number, read_frame_model, solve_modes, solve_static,
                             transfer_loads)
from . import building_checks, cracked_sections, floor_weight, p_delta
from .structural_import import ABSOLUTE_TOLERANCE, RELATIVE_TOLERANCE, verify_story_import
from .wind_record import read_velocity_samples


KIND = "opensees_frame_time_history"
GRAVITY_M_S2 = 9.80665
ANCHOR_FREQUENCY_RATIO = 5.0
MASS_TARGET = 0.9
POINTS_PER_PERIOD = 25
MAX_REFINEMENTS = 4
MAX_BYTES = 8 * 1024 * 1024
MAX_SAMPLES = 60000
MAX_STEPS = 120000
MAX_LEVELS = 80
STORED_LEVEL_SAMPLES = 30000
SPECTRUM_PERIODS = 80
SPECTRUM_RANGE_S = (0.05, 6.0)
SPECTRUM_POINTS_PER_PERIOD = 40
SPECTRUM_MAX_STEPS = 480000
SCALING_CHECK_POINTS = 100
SCALING_TOLERANCE = 0.01
LIMITS = {"reciprocity_relative": 1e-9, "frequency_relative": 1e-6, "kinematics_relative": 1e-9, "solver_relative": 1e-6,
          "peak_relative": 0.02, "displacement_floor_m": 1e-9, "rotation_floor_rad": 1e-10, "drift_ratio_floor": 1e-10}
SECTION_KEYS = ("youngs_modulus_pa", "column_width_x_m", "column_depth_y_m", "beam_width_m", "beam_depth_m")
GRAVITY_KEY = "p_delta_gravity_factor"
PERMANENT_KEY = "story_permanent_mass_kg"
BUILD_UP_KEY = floor_weight.KEY
AXES = ("x", "y")
AT2_HEADER = re.compile(r"NPTS\s*=\s*(\d+)\s*,\s*DT\s*=\s*([0-9.eE+-]+)", re.IGNORECASE)
AT2_LEGACY = re.compile(r"^\s*(\d+)\s+([0-9.eE+-]+)\s+NPTS\s*,\s*DT", re.IGNORECASE | re.MULTILINE)
CSV_UNITS = {"acceleration_g": GRAVITY_M_S2, "acceleration_m_s2": 1.0}


def read_ground_motion(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise ValueError("The ground motion file exceeds 8 MiB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("The ground motion file must be plain text: a PEER AT2 record or a CSV table.") from error
    header = AT2_HEADER.search(text) or AT2_LEGACY.search(text)
    if header:
        kind = "peer_at2"
        if not re.search(r"UNITS\s+OF\s+G\b", text[:header.start()], re.IGNORECASE):
            raise ValueError("The AT2 header must state acceleration in units of g.")
        count, dt = int(header[1]), float(header[2])
        try:
            values = [float(token) * GRAVITY_M_S2 for token in text[text.index("\n", header.end()):].split()]
        except ValueError as error:
            raise ValueError("The AT2 record holds a value that is not a number.") from error
        if len(values) != count:
            raise ValueError(f"The AT2 header promises {count:,} points but the file holds {len(values):,}.")
    else:
        kind = "csv"
        table = csv.DictReader(StringIO(text, newline=""))
        columns = table.fieldnames or []
        units = [name for name in CSV_UNITS if name in columns]
        if len(set(columns)) != len(columns) or "time_s" not in columns or len(units) != 1:
            raise ValueError("The ground motion CSV needs a time_s column and one of acceleration_g or acceleration_m_s2.")
        times, values = [], []
        for row in table:
            try:
                times.append(float(row["time_s"]))
                values.append(float(row[units[0]]) * CSV_UNITS[units[0]])
            except (TypeError, ValueError) as error:
                raise ValueError(f"Invalid ground motion value on line {table.line_num}.") from error
        if len(times) < 2:
            raise ValueError("The ground motion needs at least two samples.")
        dt = (times[-1] - times[0]) / (len(times) - 1)
        if not isfinite(dt) or dt <= 0 or any(not isclose(b - a, dt, rel_tol=1e-5, abs_tol=1e-9) for a, b in zip(times, times[1:])):
            raise ValueError("Ground motion times must increase in equal steps.")
    if not isfinite(dt) or dt <= 0 or not 2 <= len(values) <= MAX_SAMPLES or not all(map(isfinite, values)):
        raise ValueError(f"A ground motion needs a positive time step and 2 to {MAX_SAMPLES:,} finite samples.")
    if not any(values):
        raise ValueError("The ground motion holds no acceleration.")
    return {"format": kind, "dt_s": dt, "acceleration_m_s2": values, "sha256": sha256(raw).hexdigest()}


def read_building(raw: bytes) -> dict:
    model = json.loads(raw)
    keys = {"schema_version", "story_heights_m", "story_mass_kg", *LINES, *SECTION_KEYS, "poisson_ratio", "damping_ratio",
            "modes", "record_scale", "steps_per_sample"}
    if (not isinstance(model, dict) or set(model) - {GRAVITY_KEY, PERMANENT_KEY, BUILD_UP_KEY} != keys or type(model["schema_version"]) is not int
            or model["schema_version"] != 1):
        raise ValueError("Use the version 1 time history model fields")
    if GRAVITY_KEY in model and (not number(model[GRAVITY_KEY]) or model[GRAVITY_KEY] <= 0):
        raise ValueError("Give the P-Δ gravity factor as a positive number, or leave the field out for a first-order analysis")
    heights, masses = model["story_heights_m"], model["story_mass_kg"]
    if (not isinstance(heights, list) or not isinstance(masses, list) or not 1 <= len(heights) <= MAX_LEVELS
            or len(masses) != len(heights)):
        raise ValueError(f"Specify one height and one mass for each of 1 to {MAX_LEVELS} stories")
    permanent = model.get(PERMANENT_KEY, masses)
    if not isinstance(permanent, list) or len(permanent) != len(masses) or not all(map(number, permanent)) or not all(map(number, masses)) or any(
            not 0 < part <= whole for part, whole in zip(permanent, masses)):
        raise ValueError("The permanent mass of every story must be above zero and no more than the mass of that story")
    for key in LINES:
        lines = model[key]
        if (not isinstance(lines, list) or not 2 <= len(lines) <= MAX_LINES or not all(map(number, lines))
                or any(a >= b for a, b in zip(lines, lines[1:]))):
            raise ValueError(f"Specify 2 to {MAX_LINES} increasing column line coordinates in each plan direction")
    if any(not number(v) or v <= 0 for v in (*heights, *masses, *(model[k] for k in SECTION_KEYS))):
        raise ValueError("Story heights, masses, stiffness and section sizes must be positive and finite")
    if BUILD_UP_KEY in model:
        floor_weight.read_build_up(model[BUILD_UP_KEY])
    building_checks.check_sizes(model)
    building_checks.check_floor_masses(model, {f"L{k:02d}": mass for k, mass in enumerate(masses, 1)})
    ratio, damping = model["poisson_ratio"], model["damping_ratio"]
    if not number(ratio) or not 0 <= ratio < 0.5 or not number(damping) or not 0 <= damping < 1:
        raise ValueError("Specify Poisson's ratio in [0, 0.5) and a damping ratio in [0, 1)")
    scale, substeps = model["record_scale"], model["steps_per_sample"]
    if (not isinstance(scale, dict) or not scale or set(scale) - set(AXES)
            or any(not number(v) or v == 0 for v in scale.values())):
        raise ValueError("Give a non-zero scale factor for each ground motion direction, x or y")
    if type(model["modes"]) is not int or model["modes"] < 1 or (substeps is not None and (type(substeps) is not int or substeps < 1)):
        raise ValueError("Specify whole numbers of modes and analysis steps per record sample")
    elements = element_count(len(model[LINES[0]]), len(model[LINES[1]]), len(heights))
    if elements > MAX_ELEMENTS:
        raise ValueError(f"The frame has {elements:,} members. Use at most {MAX_ELEMENTS:,} columns and beams.")
    return model


def building_frame(model):
    ids = [f"L{k:02d}" for k in range(1, len(model["story_heights_m"]) + 1)]
    center = [sum(model[key][::len(model[key]) - 1]) / 2 for key in LINES]
    z, stories = 0.0, []
    for name, height in zip(ids, model["story_heights_m"], strict=True):
        z += height
        stories.append({"id": name, "node_xyz_m": [*center, z]})
    frame_model = {**{key: model[key] for key in (*LINES, *SECTION_KEYS, "poisson_ratio")},
                   "mass_kg_by_story": dict(zip(ids, model["story_mass_kg"], strict=True)),
                   PERMANENT_MASSES: dict(zip(ids, model.get(PERMANENT_KEY, model["story_mass_kg"]), strict=True)),
                   **({BUILD_UP_KEY: model[BUILD_UP_KEY]} if BUILD_UP_KEY in model else {})}
    return Frame(frame_model, stories), stories


def reference_pattern(frame, stories):
    top = frame.zs[-1]
    return [{**story, "imported_at_node": [mass * GRAVITY_M_S2 * z / top, mass * GRAVITY_M_S2 * z / top, 0., 0., 0., 0.]}
            for story, mass, z in zip(stories, frame.masses, frame.zs, strict=True)]


def condensed_system(frame, flexibility):
    import numpy as np

    stiffness = np.linalg.inv((flexibility + flexibility.T) / 2)
    stiffness = (stiffness + stiffness.T) / 2
    mass = np.array([v for m, inertia in zip(frame.masses, frame.inertias, strict=True) for v in (m, m, inertia)])
    root = np.sqrt(mass)
    values, vectors = np.linalg.eigh(stiffness / root[:, None] / root)
    if np.any(values <= 0):
        raise ValueError("The condensed frame stiffness must be positive definite")
    return stiffness, mass, np.sqrt(values), vectors / root[:, None]


def rayleigh(omega, ratio):
    upper = ANCHOR_FREQUENCY_RATIO * omega
    return 2 * ratio * omega * upper / (omega + upper), 2 * ratio / (omega + upper)


def newmark_history(stiffness, mass, alpha, beta, forcing, dt, start):
    import numpy as np

    damping = alpha * np.diag(mass) + beta * stiffness
    inverse = np.linalg.inv(stiffness + 2 / dt * damping + 4 / dt**2 * np.diag(mass))
    u, v, a = start.copy(), np.zeros_like(start), np.zeros_like(start)
    history = np.empty((len(forcing), len(start)))
    history[0] = u
    for step in range(1, len(forcing)):
        effective = forcing[step] + mass * (4 / dt**2 * u + 4 / dt * v + a) + damping @ (2 / dt * u + v)
        following = inverse @ effective
        velocity = 2 / dt * (following - u) - v
        a = 4 / dt**2 * (following - u) - 4 / dt * v - a
        u, v = following, velocity
        history[step] = u
    return history


def modal_recurrence(omega, ratio, dt):
    import numpy as np

    ratio = np.where(np.abs(ratio - 1) < 1e-9, 1 + 1e-9, ratio).astype(complex)
    root = np.sqrt(1 - ratio**2)
    damped = omega * root
    decay, s, c = np.exp(-ratio * omega * dt), np.sin(damped * dt), np.cos(damped * dt)
    r, k, span = ratio / root, omega**2, omega * dt
    displacement = (decay * (r * s + c), decay * s / damped,
                    (2 * ratio / span + decay * (((1 - 2 * ratio**2) / (damped * dt) - r) * s - (1 + 2 * ratio / span) * c)) / k,
                    (1 - 2 * ratio / span + decay * ((2 * ratio**2 - 1) / (damped * dt) * s + 2 * ratio / span * c)) / k)
    velocity = (-decay * omega / root * s, decay * (c - r * s),
                (-1 / dt + decay * ((omega / root + r / dt) * s + c / dt)) / k, (1 - decay * (r * s + c)) / (k * dt))
    return [term.real for term in displacement], [term.real for term in velocity]


def exact_history(omega, shapes, mass, alpha, beta, forcing, dt, start):
    import numpy as np

    ratios = alpha / (2 * omega) + beta * omega / 2
    (a, b, c, d), (a1, b1, c1, d1) = modal_recurrence(omega, ratios, dt)
    modal_force = forcing @ shapes
    q, v = shapes.T @ (mass * start), np.zeros(len(omega))
    history = np.empty_like(modal_force)
    history[0] = q
    for step in range(1, len(modal_force)):
        before, after = modal_force[step - 1], modal_force[step]
        q, v = a * q + b * v + c * before + d * after, a1 * q + b1 * v + c1 * before + d1 * after
        history[step] = q
    return history @ shapes.T, ratios


def spectrum_periods():
    import numpy as np

    return np.array([float(f"{period:.6g}") for period in np.geomspace(*SPECTRUM_RANGE_S, SPECTRUM_PERIODS)])


def spectrum_substeps(samples, dt, shortest_period):
    wanted = ceil(SPECTRUM_POINTS_PER_PERIOD * dt / shortest_period - 1e-9)
    return max(1, min(wanted, SPECTRUM_MAX_STEPS // (samples - 1)))


def response_spectrum(acceleration, dt, ratio, periods=None):
    import numpy as np

    periods = spectrum_periods() if periods is None else np.asarray(periods, dtype=float)
    record = np.asarray(acceleration, dtype=float)
    substeps = spectrum_substeps(len(record), dt, float(periods.min()))
    step = dt / substeps
    if substeps > 1:
        record = np.interp(np.arange((len(record) - 1) * substeps + 1) * step, np.arange(len(record)) * dt, record)
    omega = 2 * pi / periods
    (a, b, c, d), (a1, b1, c1, d1) = modal_recurrence(omega, np.full_like(omega, ratio), step)
    q, v, peak = np.zeros_like(omega), np.zeros_like(omega), np.zeros_like(omega)
    for before, after in zip(record, record[1:]):
        q, v = a * q + b * v - c * before - d * after, a1 * q + b1 * v - c1 * before - d1 * after
        peak = np.maximum(peak, np.abs(q))
    return periods, omega**2 * peak


def transient(ops, frame, alpha, beta, dt, steps, excite, preload=None, gravity=None, envelope=None):
    import numpy as np

    frame.build(ops)
    if gravity is not None:
        p_delta.lean(ops, frame, gravity)
    if preload is not None:
        ops.timeSeries("Constant", 1)
        ops.pattern("Plain", 1, 1)
        frame.apply(ops, preload)
        ops.integrator("LoadControl", 0.)
        ops.analysis("Static")
        if ops.analyze(1) != 0:
            raise ValueError("OpenSees could not solve the frame under the starting wind load")
        ops.loadConst("-time", 0.)
        ops.wipeAnalysis()
        ops.constraints("Transformation")
        ops.numberer("RCM")
        ops.system("UmfPack")
    ops.algorithm("Linear", "-factorOnce")
    ops.rayleigh(float(alpha), float(beta), 0., 0.)
    excite(ops)
    if envelope is not None:
        member_forces.record_envelope(ops, frame, envelope)
    ops.integrator("Newmark", 0.5, 0.25)
    ops.analysis("Transient")
    displacement = np.empty((steps + 1, 3 * len(frame.zs)))
    acceleration = np.zeros_like(displacement)
    displacement[0] = frame.master_state(ops)
    every = progress.stride(steps)
    progress.report("transient", 0, steps)
    for step in range(1, steps + 1):
        if ops.analyze(1, dt) != 0:
            raise ValueError(f"OpenSees frame transient solve failed at {ops.getTime():g} s")
        displacement[step] = frame.master_state(ops)
        acceleration[step] = [ops.nodeAccel(tag, dof) for tag in frame.masters for dof in (1, 2, 6)]
        if step % every == 0 or step == steps:
            progress.report("transient", step, steps)
    return displacement, acceleration


def model_checks(ops, frame, stories, modes):
    import numpy as np

    loads, _ = transfer_loads(frame, stories)
    reaction, static, kinematics, columns, _, flexibility = solve_static(ops, frame, loads)
    ops.wipe()
    omega, shapes = solve_modes(ops, frame, modes)
    ops.wipe()
    scale = float(np.max(np.abs(flexibility)))
    reciprocity = float(np.max(np.abs(flexibility - flexibility.T)) / scale)
    shears = []
    for k, story in enumerate(frame.ids):
        selected = [c for c in columns if c["story"] == story]
        above = np.sum(np.array(loads["diaphragm"])[k:, :2], axis=0)
        shears.append((sum(c["shear_x_n"] for c in selected), sum(c["shear_y_n"] for c in selected), *above))
    shears = np.array(shears)
    checks = {
        "support_equilibrium": bool(np.allclose(-reaction, applied_resultant(stories), atol=ABSOLUTE_TOLERANCE, rtol=RELATIVE_TOLERANCE)),
        "story_shear_equilibrium": bool(np.allclose(shears[:, :2], shears[:, 2:], atol=ABSOLUTE_TOLERANCE, rtol=RELATIVE_TOLERANCE)),
        "diaphragm_kinematics": kinematics <= LIMITS["kinematics_relative"],
        "flexibility_reciprocity": reciprocity <= LIMITS["reciprocity_relative"],
    }
    errors = {"diaphragm_kinematics_relative": kinematics, "flexibility_reciprocity_relative": reciprocity}
    return checks, errors, static, flexibility, omega, shapes, loads


def significant_period(omega, shapes, mass, directions):
    import numpy as np

    index = 0
    for d in directions:
        influence = np.zeros(len(mass))
        influence[d::3] = 1
        share = np.cumsum((shapes.T @ (mass * influence))**2) / mass[d::3].sum()
        index = max(index, int(np.searchsorted(share, MASS_TARGET)))
    return 2 * pi / float(omega[min(index, len(omega) - 1)])


def direction_periods(omega, shapes, mass, axes):
    import numpy as np

    periods = {}
    for axis in axes:
        d = AXES.index(axis)
        periods[axis] = 2 * pi / float(omega[int(np.argmax((shapes[d::3].T @ mass[d::3])**2))])
    return periods


def oscillator_demand(records, dt, period, factor):
    import numpy as np

    omega = 2 * pi / period
    substeps = max(1, ceil(SCALING_CHECK_POINTS * dt / period - 1e-9))
    samples = len(next(iter(records.values())))
    times = np.arange((samples - 1) * substeps + 1) * (dt / substeps)
    ground = np.column_stack([np.interp(times, np.arange(samples) * dt, factor * values) for values in records.values()])
    count = ground.shape[1]
    history = newmark_history(omega**2 * np.eye(count), np.ones(count), 2 * TARGET_DAMPING * omega, 0.0, -ground,
                              dt / substeps, np.zeros(count))
    return omega**2 * float(np.sqrt(np.sum(np.max(np.abs(history), axis=0)**2)))


def every_period(fundamental: dict, cracked=None) -> dict:
    return {**fundamental, **({} if cracked is None else {f"cracked_{axis}": cracked.periods[axis] for axis in fundamental})}


def spectrum_scaling(records, dt, target, fundamental, cracked=None):
    import numpy as np

    lower, upper = scaling_range(target, every_period(fundamental, cracked))
    grid = scaling_periods(lower, upper)
    spectra = {axis: response_spectrum(values, dt, TARGET_DAMPING, grid)[1] for axis, values in records.items()}
    shape = (target["sds_g"], target["sd1_g"], target["long_period_s"])
    factor, index = scale_factor(spectra, design_spectrum(grid, *shape), target["required_ratio"], GRAVITY_M_S2)
    controlling = float(grid[index])
    independent = oscillator_demand(records, dt, controlling, factor)
    required = target["required_ratio"] * float(design_spectrum(controlling, *shape)) * GRAVITY_M_S2
    display = spectrum_periods()
    shown = {axis: factor * response_spectrum(values, dt, TARGET_DAMPING, display)[1] for axis, values in records.items()}
    return {
        "target": {**target, "damping_ratio": TARGET_DAMPING}, "fundamental_period_s": fundamental,
        **({} if cracked is None else {"cracked_period_s": cracked.periods}),
        "period_range_s": [lower, upper], "periods_checked": len(grid),
        "combination": "single_component" if len(records) == 1 else "srss", "factor": factor,
        "controlling_period_s": controlling, "independent_ratio": independent / required,
        "independent_tolerance": SCALING_TOLERANCE,
        "period_s": display.tolist(),
        "target_pseudo_acceleration_m_s2": (design_spectrum(display, *shape) * GRAVITY_M_S2).tolist(),
        "record_pseudo_acceleration_m_s2": combined_spectrum(shown).tolist(),
    }


def substeps_for(requested, record_dt, period, samples):
    count = requested or max(1, ceil(record_dt / (period / POINTS_PER_PERIOD) - 1e-9))
    if (samples - 1) * count > MAX_STEPS:
        raise ValueError(f"The record needs {(samples - 1) * count:,} analysis steps. Use at most {MAX_STEPS:,}: "
                         "shorten the record or use fewer steps per sample.")
    return count


def peak(series, times):
    import numpy as np

    index = int(np.argmax(np.abs(series)))
    return {"signed": float(series[index]), "time_s": float(times[index])}


def trace_error(expected, measured, floors):
    import numpy as np

    scale = np.max(np.abs(expected), axis=0)
    error = np.max(np.abs(measured - expected), axis=0)
    allowed = floors + LIMITS["solver_relative"] * scale
    moving = scale > floors
    return float(np.max(error[moving] / scale[moving])) if np.any(moving) else 0.0, bool(np.all(error <= allowed))


def peak_error(frame, expected, measured):
    import numpy as np

    worst, passed = 0.0, True
    pairs = [(np.abs(expected[..., d]).max(axis=0), np.abs(measured[..., d]).max(axis=0), LIMITS["displacement_floor_m"]) for d in (0, 1)]
    reference, actual = drift_fields(frame, expected), drift_fields(frame, measured)
    for axis in AXES:
        for (_, a), (_, b) in zip(reference[axis]["edges"], actual[axis]["edges"], strict=True):
            pairs.append((np.abs(a).max(axis=0), np.abs(b).max(axis=0), LIMITS["drift_ratio_floor"]))
    for target, value, floor in pairs:
        significant = target > max(floor, 1e-6 * float(target.max()))
        if np.any(significant):
            worst = max(worst, float(np.max(np.abs(value[significant] / target[significant] - 1))))
        passed = passed and bool(np.all(np.abs(value - target) <= floor + LIMITS["peak_relative"] * target))
    return worst, passed


def assemble(frame, model_report, stiffness, times, stride, displacement, acceleration, ground, drift_limit_pct, effective=None):
    import numpy as np

    count = len(frame.zs)
    state = displacement.reshape(len(times), count, 3)
    absolute = acceleration.reshape(len(times), count, 3).copy()
    for d, axis in enumerate(AXES):
        if axis in ground:
            absolute[..., d] += ground[axis][:, None]
    restoring = (displacement @ stiffness).reshape(len(times), count, 3)
    shear = np.cumsum(restoring[:, ::-1, :2], axis=1)[:, ::-1]
    pushed = (displacement @ (stiffness if effective is None else effective)).reshape(len(times), count, 3)[..., :2].sum(axis=1)
    heights = np.array(frame.zs)
    overturning = np.stack((restoring[..., 0] @ heights, restoring[..., 1] @ heights), axis=1)
    drift = drift_fields(frame, state)
    kept = slice(None, None, stride)
    levels = []
    for k, story in enumerate(frame.ids):
        levels.append({
            "id": story, "z_m": frame.zs[k], "height_m": frame.heights[k], "mass_kg": frame.masses[k],
            "rotational_inertia_kg_m2": frame.inertias[k],
            "peak_displacement_m": {axis: peak(state[:, k, d], times) for d, axis in enumerate(AXES)},
            "peak_drift_ratio": {axis: governing(drift[axis]["edges"], k, times) for axis in AXES},
            "peak_acceleration_m_s2": {axis: peak(absolute[:, k, d], times) for d, axis in enumerate(AXES)},
            "peak_story_shear_n": {axis: peak(shear[:, k, d], times) for d, axis in enumerate(AXES)},
            "history": {name: state[kept, k, d].tolist() for d, name in enumerate(DOF)}})
    report = {
        **model_report, "time_step_s": float(times[1] - times[0]), "stored_step_s": float(times[stride] - times[0]),
        "time_s": times[kept].tolist(), "levels": levels,
        "base_shear_n": {axis: {**peak(shear[:, 0, d], times), "history": shear[kept, 0, d].tolist()} for d, axis in enumerate(AXES)},
        "floor_force_base_shear_n": {axis: peak(pushed[:, d], times) for d, axis in enumerate(AXES)},
        "overturning_moment_nm": {axis: peak(overturning[:, d], times) for d, axis in enumerate(AXES)},
        "roof_acceleration_m_s2": {axis: absolute[kept, -1, d].tolist() for d, axis in enumerate(AXES)},
    }
    if drift_limit_pct is not None:
        report["drift_check"] = drift_assessment(levels, drift_limit_pct)
    return report


def frame_summary(frame, alpha, beta, ratio, omega, ratios):
    return {"type": "fixed_base_linear_elastic_3d_moment_frame_with_rigid_diaphragms",
            "column_lines_x_m": frame.xs, "column_lines_y_m": frame.ys, "mass_center_xy_m": list(frame.center),
            "plan_m": list(frame.plan), "column_count": len(frame.columns), "beam_count": len(frame.beams),
            "sections": frame.sections,
            "damping": {"type": "rayleigh", "ratio": ratio, "mass_coefficient_per_s": float(alpha),
                        "stiffness_coefficient_s": float(beta),
                        "anchor_periods_s": [2 * pi / float(omega[0]), 2 * pi / float(omega[0]) / ANCHOR_FREQUENCY_RATIO],
                        "modal_ratios": ratios.tolist()}}


def stored_stride(samples, substeps, levels):
    return substeps * max(1, ceil(samples * levels / STORED_LEVEL_SAMPLES))


class LinearModel(NamedTuple):
    checks: dict
    errors: dict
    static: object
    loads: dict
    elastic: object
    stiffness: object
    mass: object
    omega: object
    shapes: object
    reduced_omega: object
    reduced_shapes: object
    floors: object
    second_order: dict | None


def linear_model(ops, frame, stories, modes, gravity=None) -> LinearModel:
    import numpy as np

    progress.report("model")
    checks, errors, static, flexibility, omega, shapes, loads = model_checks(ops, frame, stories, modes)
    elastic, mass, reduced_omega, reduced_shapes = condensed_system(frame, flexibility)
    errors["modal_frequency_relative"] = float(np.max(np.abs(omega / reduced_omega[:len(omega)] - 1)))
    floors = np.tile([LIMITS["displacement_floor_m"], LIMITS["displacement_floor_m"], LIMITS["rotation_floor_rad"]], len(frame.zs))
    stiffness, second_order = elastic, None
    if gravity is not None:
        progress.report("gravity")
        first_order = omega
        stiffness, reduced_omega, reduced_shapes, factor = p_delta.effective_system(
            elastic, p_delta.geometric_stiffness(frame, gravity), mass)
        try:
            omega, shapes = p_delta.loaded_modes(ops, frame, modes, gravity)
            ops.wipe()
            sway = p_delta.loaded_sway(ops, frame, gravity, loads)
        finally:
            ops.wipe()
        errors["modal_frequency_relative"] = max(errors["modal_frequency_relative"],
                                                 float(np.max(np.abs(omega / reduced_omega[:len(omega)] - 1))))
        errors["p_delta_relative"] = p_delta.sway_error(frame, elastic, stiffness, loads, *sway, floors[:3])
        lateral = [row[0] for row in loads["diaphragm"]]
        second_order = p_delta.summary(frame, gravity, p_delta.stability_coefficients(frame, elastic, gravity, lateral),
                                       factor, first_order, omega)
    checks["modal_frequencies"] = errors["modal_frequency_relative"] <= LIMITS["frequency_relative"]
    if second_order is not None:
        checks["p_delta_stiffness"] = errors["p_delta_relative"] <= LIMITS["solver_relative"]
    return LinearModel(checks, errors, static, loads, elastic, stiffness, mass, omega, shapes, reduced_omega, reduced_shapes, floors,
                       second_order)


class CrackedFrame(NamedTuple):
    frame: Frame
    system: LinearModel
    periods: dict
    gravity: list | None


def cracked_frame(ops, model, axes, gravity=None) -> CrackedFrame:
    frame, stories = building_frame(model)
    frame = cracked_sections.cracked(frame)
    try:
        system = linear_model(ops, frame, reference_pattern(frame, stories), model["modes"], gravity)
    finally:
        ops.wipe()
    return CrackedFrame(frame, system, direction_periods(system.reduced_omega, system.reduced_shapes, system.mass, axes), gravity)


def cracked_history(cracked: CrackedFrame, ratio, forcing, dt):
    import numpy as np

    frame, system, count = cracked.frame, cracked.system, len(cracked.frame.zs)
    alpha, beta = rayleigh(float(system.reduced_omega[0]), ratio)
    start = np.zeros(3 * count)
    stepped = newmark_history(system.stiffness, system.mass, alpha, beta, forcing, dt, start).reshape(-1, count, 3)
    exact, _ = exact_history(system.reduced_omega, system.reduced_shapes, system.mass, alpha, beta, forcing, dt, start)
    state = exact.reshape(-1, count, 3)
    error, accurate = peak_error(frame, state, stepped)
    restoring = (exact @ system.elastic).reshape(-1, count, 3)
    shear = np.abs(np.cumsum(restoring[:, ::-1, :2], axis=1)[:, ::-1]).max(axis=0)
    drift = drift_fields(frame, state)
    return {
        "peak_displacement_m": np.abs(state[:, :, :2]).max(axis=0).tolist(), "peak_story_shear_n": shear.tolist(),
        "peak_drift_ratio": np.column_stack([np.maximum.reduce([np.abs(values).max(axis=0) for _, values in drift[axis]["edges"]])
                                             for axis in AXES]).tolist(),
        "peak_relative": error, "accurate": accurate,
    }


def solve(ops, frame, stories, modes, ratio, requested, record_dt, samples, directions, forcing_for, excite_for, preload=0.0,
          before_forcing=None, gravity=None, envelope=None):
    import numpy as np

    system = linear_model(ops, frame, stories, modes, gravity)
    (checks, errors, static, loads, elastic, stiffness, mass, omega, shapes, reduced_omega, reduced_shapes, floors,
     second_order) = system
    if before_forcing is not None:
        before_forcing(reduced_omega, reduced_shapes, mass)
    alpha, beta = rayleigh(float(omega[0]), ratio)
    substeps = substeps_for(requested, record_dt, significant_period(reduced_omega, reduced_shapes, mass, directions), samples)
    start = preload * static.reshape(-1)
    count = len(frame.zs)
    progress.report("reference")
    for refinements in range(MAX_REFINEMENTS + 1):
        dt, steps = record_dt / substeps, (samples - 1) * substeps
        times = np.linspace(0., record_dt * (samples - 1), steps + 1)
        forcing = forcing_for(times, stiffness, mass, static.reshape(-1))
        independent = newmark_history(stiffness, mass, alpha, beta, forcing, dt, start)
        exact, ratios = exact_history(reduced_omega, reduced_shapes, mass, alpha, beta, forcing, dt, start)
        accurate = peak_error(frame, exact.reshape(steps + 1, count, 3), independent.reshape(steps + 1, count, 3))[1]
        if accurate or requested or 2 * steps > MAX_STEPS or refinements == MAX_REFINEMENTS:
            break
        substeps *= 2
    try:
        displacement, acceleration = transient(ops, frame, alpha, beta, dt, steps, excite_for(loads),
                                               scale_loads(loads, preload) if preload else None, gravity, envelope)
    finally:
        ops.wipe()
    errors["newmark_relative"], checks["newmark_solution"] = trace_error(independent, displacement, floors)
    errors["peak_relative"], checks["time_step_accuracy"] = peak_error(
        frame, exact.reshape(steps + 1, count, 3), displacement.reshape(steps + 1, count, 3))
    summary = {"frame": frame_summary(frame, alpha, beta, ratio, omega, ratios),
               "modes": modal_rows(frame, omega, reduced_omega, shapes), "steps_per_sample": substeps}
    if refinements:
        summary["time_step_refinements"] = refinements
    if second_order is not None:
        summary["p_delta"] = second_order
    return checks, errors, summary, elastic, times, displacement, acceleration, static, system


def member_history(ops, frame, system, gravity, displacement, envelope, shared=None):
    from .spectrum_analysis import static_response

    store = {} if shared is None else shared
    if not store:
        try:
            columns, beams, store["equilibrium"] = member_forces.modal_forces(ops, frame, system, gravity, static_response)
        finally:
            ops.wipe()
        store["columns"], store["beams"] = (member_forces.influence(modal, system) for modal in (columns, beams))
    peaks = tuple(member_forces.history_peaks(store[kind], displacement) for kind in ("columns", "beams"))
    return member_forces.history_block(frame, peaks, store["equilibrium"],
                                       member_forces.envelope_error(member_forces.recorded_envelope(envelope, frame), peaks))


def analyze_ground_motion(model_raw: bytes, records: dict[str, bytes], drift_limit_pct=None, target=None, shared=None,
                          members=None, floor_weights=None, cracked=None) -> dict:
    model = read_building(model_raw)
    if target is not None and shared is not None:
        raise ValueError("Scale a record to its own design spectrum or as part of a suite, not both")
    target = None if target is None else read_target(target)
    if set(records) != set(model["record_scale"]):
        raise ValueError("Provide one ground motion file for each direction that has a scale factor")
    motions = {axis: read_ground_motion(records[axis]) for axis in AXES if axis in records}
    first = next(iter(motions.values()))
    if any(len(m["acceleration_m_s2"]) != len(first["acceleration_m_s2"]) or not isclose(m["dt_s"], first["dt_s"], rel_tol=1e-9)
           for m in motions.values()):
        raise ValueError("Both ground motion components need the same time step and number of samples")
    import numpy as np
    import openseespy.opensees as ops

    frame, stories = building_frame(model)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the time history analysis")
    gravity = [model[GRAVITY_KEY] * GRAVITY_M_S2 * mass for mass in frame.masses] if GRAVITY_KEY in model else None
    if gravity is not None and floor_weights is not None:
        gravity = list(floor_weights)
    samples, record_dt = len(first["acceleration_m_s2"]), first["dt_s"]
    scaled = {axis: model["record_scale"][axis] * np.array(m["acceleration_m_s2"]) for axis, m in motions.items()}
    record_times = np.arange(samples) * record_dt

    def forcing_for(times, stiffness, mass, static):
        forcing = np.zeros((len(times), len(mass)))
        for d, axis in enumerate(AXES):
            if axis in scaled:
                forcing[:, d::3] = -np.interp(times, record_times, scaled[axis])[:, None] * mass[d::3]
        return forcing

    def excite_for(loads):
        def excite(engine):
            for d, axis in enumerate(AXES, 1):
                if axis in scaled:
                    engine.timeSeries("Path", d, "-dt", record_dt, "-values", *scaled[axis].tolist(), "-useLast")
                    engine.pattern("UniformExcitation", d, d, "-accel", d)
        return excite

    scaling = {}

    def scale_to_target(omega, shapes, mass):
        progress.report("scaling")
        periods = direction_periods(omega, shapes, mass, list(scaled))
        scaling.update(spectrum_scaling(scaled, record_dt, target, periods, cracked) if shared is None else shared(periods))
        for axis in scaled:
            scaled[axis] = scaling["factor"] * scaled[axis]

    with TemporaryDirectory() as folder:
        envelope = Path(folder) / "member-envelope.out"
        try:
            checks, errors, summary, stiffness, times, displacement, acceleration, _, system = solve(
                ops, frame, reference_pattern(frame, stories), model["modes"], model["damping_ratio"], model["steps_per_sample"],
                record_dt, samples, [d for d, axis in enumerate(AXES) if axis in scaled], forcing_for, excite_for,
                before_forcing=scale_to_target if target is not None or shared is not None else None, gravity=gravity,
                envelope=envelope)
        finally:
            ops.wipe()
        progress.report("members")
        forces = member_history(ops, frame, system, gravity, displacement, envelope, members)
    errors["member_equilibrium_relative"], errors["member_envelope_relative"] = (forces["equilibrium_relative"],
                                                                                 forces["envelope_relative"])
    checks["member_equilibrium"] = errors["member_equilibrium_relative"] <= LIMITS["solver_relative"]
    checks["member_envelope"] = errors["member_envelope_relative"] <= LIMITS["solver_relative"]
    if gravity is not None:
        summary["p_delta"] = {"gravity_load_factor": model[GRAVITY_KEY], "includes_live_load": floor_weights is not None, **summary["p_delta"]}
    if target is not None:
        errors["spectrum_scaling_relative"] = abs(scaling["independent_ratio"] - 1)
        checks["spectrum_scaling"] = errors["spectrum_scaling_relative"] <= SCALING_TOLERANCE
    stride = stored_stride(samples, summary["steps_per_sample"], len(frame.zs))
    ground = {axis: np.interp(times, record_times, values) for axis, values in scaled.items()}
    spectra = {}
    progress.report("spectrum")
    for axis, values in scaled.items():
        periods, spectrum = response_spectrum(values, record_dt, model["damping_ratio"])
        spectra[axis] = spectrum.tolist()
    components = {axis: {"format": m["format"], "sha256": m["sha256"], "time_step_s": m["dt_s"], "samples": samples,
                         "scale": model["record_scale"][axis] * scaling.get("factor", 1.0),
                         "peak_ground_acceleration_m_s2": float(np.max(np.abs(scaled[axis]))),
                         "peak_ground_acceleration_g": float(np.max(np.abs(scaled[axis]))) / GRAVITY_M_S2}
                  for axis, m in motions.items()}
    header = {
        "schema_version": 1, "kind": KIND, "verified": all(checks.values()), "checks": checks,
        "excitation": {"type": "ground_motion", "duration_s": float(record_times[-1]), "components": components,
                       "description": "Uniform horizontal base acceleration; displacements are relative to the ground."},
        "opensees_version": ops.version(), "sha256": {"model": sha256(model_raw).hexdigest(),
                                                      **{f"record_{axis}": m["sha256"] for axis, m in motions.items()}},
        "model": model, "tolerances": LIMITS, "errors": errors, **summary,
    }
    progress.report("report")
    report = assemble(frame, header, stiffness, times, stride, displacement, acceleration, ground, drift_limit_pct, system.stiffness)
    if cracked is not None:
        report[cracked_sections.KEY] = cracked_history(
            cracked, model["damping_ratio"], forcing_for(times, None, cracked.system.mass, None), float(times[1] - times[0]))
        report["errors"]["cracked_peak_relative"] = report[cracked_sections.KEY].pop("peak_relative")
        report["checks"]["cracked_time_step"] = report[cracked_sections.KEY].pop("accurate")
        report["verified"] = all(report["checks"].values())
    report["ground_acceleration_m_s2"] = {axis: values[::stride].tolist() for axis, values in ground.items()}
    report[member_forces.KEY] = forces
    report["response_spectrum"] = {
        "damping_ratio": model["damping_ratio"], "period_s": periods.tolist(), "pseudo_acceleration_m_s2": spectra,
        "points_per_shortest_period": float(periods[0]) * spectrum_substeps(samples, record_dt, float(periods[0])) / record_dt,
    }
    if scaling:
        report["spectrum_scaling" if shared is None else "suite_scaling"] = scaling
    return report


def analyze_gust(case: Path, loads_raw: bytes, schedule_raw: bytes, model_raw: bytes, wind_raw: bytes, selection=None,
                 drift_limit_pct=None) -> dict:
    progress.report("transfer")
    transfer = verify_story_import(case, loads_raw, schedule_raw, selection)
    if not transfer["verified"] or transfer["numerical_screening"] != "screening_checks_passed":
        raise ValueError("Gust analysis requires a verified pressure transfer and a screened source case")
    import numpy as np
    import openseespy.opensees as ops

    stories = transfer["stories"]
    model = read_frame_model(model_raw, [s["id"] for s in stories])
    record_times, speeds, record_dt = read_velocity_samples(wind_raw)
    speeds = np.array(speeds)
    mean = float(speeds.mean())
    if len(speeds) > MAX_SAMPLES or mean <= 0 or np.any(speeds < 0):
        raise ValueError(f"The wind record needs non-negative along-wind speeds, a positive mean and at most {MAX_SAMPLES:,} samples")
    factor = (speeds / mean)**2
    sample_times = np.arange(len(speeds)) * record_dt
    frame = Frame(model, stories)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the time history analysis")

    def forcing_for(times, stiffness, mass, static):
        return np.interp(times, sample_times, factor)[:, None] * (stiffness @ static)

    def excite_for(loads):
        def excite(engine):
            engine.timeSeries("Path", 2, "-dt", record_dt, "-values", *(factor - factor[0]).tolist(), "-useLast")
            engine.pattern("Plain", 2, 2)
            frame.apply(engine, loads)
        return excite

    try:
        checks, errors, summary, stiffness, times, displacement, acceleration, static, _ = solve(
            ops, frame, stories, model["modes"], model["first_mode_damping_ratio"], None, record_dt, len(speeds), (0, 1),
            forcing_for, excite_for, float(factor[0]))
    finally:
        ops.wipe()
    stride = stored_stride(len(speeds), summary["steps_per_sample"], len(frame.zs))
    hashes = {**transfer["sha256"], "case_inputs": sha256((case / "inputs.json").read_bytes()).hexdigest(),
              "model": sha256(model_raw).hexdigest(), "wind_record": sha256(wind_raw).hexdigest()}
    header = {
        "schema_version": 1, "kind": KIND, "verified": all(checks.values()), "checks": checks,
        "excitation": {"type": "wind_gust", "duration_s": float(sample_times[-1]), "record_time_step_s": record_dt,
                       "samples": len(speeds), "mean_speed_m_s": mean, "peak_speed_m_s": float(speeds.max()),
                       "turbulence_intensity": float(speeds.std() / mean), "mean_load_factor": float(factor.mean()),
                       "peak_load_factor": float(factor.max()),
                       "description": "Every story load follows the squared ratio of wind speed to its record mean "
                                      "(quasi-steady, fully correlated gusts), starting from static equilibrium."},
        "load_case": transfer["load_case"], "wind_from_deg": transfer["wind_from_deg"], "openfoam_build": transfer["openfoam_build"],
        "opensees_version": transfer["opensees_version"], "numerical_screening": transfer["numerical_screening"],
        "pressure_transfer_checks": transfer["checks"], "sha256": hashes, "model": model, "tolerances": LIMITS,
        "errors": errors, **summary,
    }
    progress.report("report")
    report = assemble(frame, header, stiffness, times, stride, displacement, acceleration, {}, drift_limit_pct)
    count = len(frame.zs)
    state = displacement.reshape(len(times), count, 3)
    report["mean_load_response"] = {"roof_displacement_m": dict(zip(AXES, static.reshape(count, 3)[-1, :2].tolist(), strict=True))}
    report["load_factor"] = np.interp(times, sample_times, factor)[::stride].tolist()
    report["roof_statistics"] = {axis: {"mean_m": float(state[:, -1, d].mean()), "standard_deviation_m": float(state[:, -1, d].std()),
                                        "peak_m": float(state[int(np.argmax(np.abs(state[:, -1, d]))), -1, d])}
                                 for d, axis in enumerate(AXES)}
    return report


def scale_loads(loads, factor):
    return {"diaphragm": [tuple(factor * v for v in row) for row in loads["diaphragm"]],
            "column_vertical": [factor * forces for forces in loads["column_vertical"]]}


def history_csv(report):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    levels = report["levels"]
    writer.writerow(("time_s", "story_id", "node_z_m", *DOF, "center_drift_x_ratio", "center_drift_y_ratio"))
    for index, level in enumerate(levels):
        series = [level["history"][name] for name in DOF]
        below = [levels[index - 1]["history"][name] if index else [0.] * len(series[0]) for name in DOF[:2]]
        for row in zip(report["time_s"], *series, *below, strict=True):
            t, ux, uy, rz, lower_x, lower_y = row
            writer.writerow((t, level["id"], level["z_m"], ux, uy, rz, (ux - lower_x) / level["height_m"], (uy - lower_y) / level["height_m"]))
    return buffer.getvalue()
