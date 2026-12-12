"""Check a lumped-mass cantilever under a simultaneous pressure load vector."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import isfinite, pi
from pathlib import Path

from .structural_import import verify_story_import


LIMITS = {"frequency_relative": 1e-6, "static_relative": 1e-7, "trace_relative": 0.005,
          "displacement_floor_m": 1e-9, "drift_ratio_floor": 1e-10}


def read_model(raw, ids):
    model = json.loads(raw)
    positive = ("youngs_modulus_pa", "inertia_about_x_m4", "inertia_about_y_m4", "ramp_s", "duration_s")
    keys = {"schema_version", *positive, "mass_kg_by_story", "first_mode_damping_ratio", "coarse_steps"}
    if not isinstance(model, dict) or set(model) != keys or type(model["schema_version"]) is not int or model["schema_version"] != 1:
        raise ValueError("Use the version 1 response model fields")
    masses = model["mass_kg_by_story"]
    if not isinstance(masses, dict) or set(masses) != set(ids):
        raise ValueError("Specify one mass for every story in the selected load case")
    values = [*(model[k] for k in positive), *masses.values()]
    if any(type(v) not in (int, float) or not isfinite(v) or v <= 0 for v in values):
        raise ValueError("Mass, stiffness and timing inputs must be positive and finite")
    damping, steps = model["first_mode_damping_ratio"], model["coarse_steps"]
    if type(damping) not in (int, float) or not 0 <= damping < 1:
        raise ValueError("Specify an underdamped first-mode ratio in [0, 1)")
    if type(steps) is not int or steps < 1 or model["ramp_s"] > model["duration_s"]:
        raise ValueError("Specify a positive integer step count and a ramp within the record")
    return model


def cantilever_reference(z, mass, rigidity, forces, moments, damping, ramp, times):
    import numpy as np

    h, a = z[:, None], z[None, :]
    low, high = np.minimum(h, a), np.maximum(h, a)
    flexibility = low**2 * (3 * high - low) / (6 * rigidity)
    moment_flexibility = np.where(h <= a, h**2, a * (2 * h - a)) / (2 * rigidity)
    static = flexibility @ forces + moment_flexibility @ moments
    omega, history = ramp_response(flexibility, mass, static, damping, ramp, times)
    return omega, static, history


def ramp_response(flexibility, mass, static, damping, ramp, times):
    import numpy as np

    root_mass = np.sqrt(mass)
    compliance, vectors = np.linalg.eigh(root_mass[:, None] * flexibility * root_mass)
    if np.any(compliance <= 0):
        raise ValueError("Mass-weighted flexibility must be positive definite")
    omega = 1 / np.sqrt(compliance[::-1])
    modes = vectors[:, ::-1]
    decay = damping * omega[0]
    damped = np.sqrt(omega**2 - decay**2)
    constant = 2 * decay / omega**2

    def unit_ramp(t):
        b = damped * t[:, None]
        return t[:, None] - constant + np.exp(-decay * t[:, None]) * (
            constant * np.cos(b) + (decay * constant - 1) * np.sin(b) / damped)

    factor = (unit_ramp(times) - unit_ramp(np.maximum(times - ramp, 0))) / ramp
    amplitudes = modes.T @ (root_mass * static)
    history = ((factor * amplitudes) @ modes.T) / root_mass
    return omega, history


def opensees_plane(ops, z, mass, young, inertia, forces, moments, model, steps, *, static=False):
    import numpy as np

    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the response benchmark")
    try:
        ops.model("basic", "-ndm", 2, "-ndf", 3)
        ops.node(1, 0., 0.)
        ops.fix(1, 1, 1, 1)
        ops.geomTransf("Linear", 1)
        for i, (height, lumped_mass) in enumerate(zip(z, mass, strict=True), 2):
            ops.node(i, float(height), 0.)
            ops.fix(i, 1, 0, 0)
            ops.mass(i, 0., float(lumped_mass), 0.)
            ops.element("elasticBeamColumn", i-1, i-1, i, 1., young, inertia, 1)
        if static:
            ops.timeSeries("Linear", 1)
        else:
            omega = np.sqrt(ops.eigen("-fullGenLapack", len(z)))
            if not np.all(np.isfinite(omega)) or np.any(omega <= 0):
                raise ValueError("OpenSees returned invalid bending frequencies")
            ops.rayleigh(2 * model["first_mode_damping_ratio"] * float(omega[0]), 0., 0., 0.)
            ops.timeSeries("Path", 1, "-time", 0., model["ramp_s"], 2 * model["duration_s"], "-values", 0., 1., 1.)
        ops.pattern("Plain", 1, 1)
        for i, (force, moment) in enumerate(zip(forces, moments, strict=True), 2):
            ops.load(i, 0., float(force), float(moment))
        ops.constraints("Plain")
        ops.numberer("RCM")
        ops.system("BandGeneral")
        ops.algorithm("Linear")

        def displacements():
            return [ops.nodeDisp(i, 2) for i in range(2, len(z) + 2)]

        if static:
            ops.integrator("LoadControl", 1.)
            ops.analysis("Static")
            if ops.analyze(1) != 0:
                raise ValueError("OpenSees static bending solve failed")
            return np.asarray(displacements())
        ops.integrator("Newmark", 0.5, 0.25)
        ops.analysis("Transient")
        dt = model["duration_s"] / steps
        history = [displacements()]
        for step in range(1, steps + 1):
            if ops.analyze(1, dt) != 0:
                raise ValueError(f"OpenSees transient solve failed at {ops.getTime():g} s")
            if abs(ops.getLoadFactor(1) - min(step * dt / model["ramp_s"], 1.)) > 1e-9:
                raise ValueError("OpenSees applied load factor differs from the prescribed ramp and hold")
            history.append(displacements())
        return omega, np.asarray(history)
    finally:
        ops.wipe()


def drift_ratios(history, elevations):
    import numpy as np

    return np.diff(history, axis=-1, prepend=0.) / np.diff(elevations, prepend=0.)


def trace_check(expected, measured, absolute_floor):
    import numpy as np

    scale = np.max(np.abs(expected), axis=0)
    error = np.max(np.abs(measured - expected), axis=0)
    return {"max_absolute_error": float(np.max(error)),
            "passed": bool(np.all(error <= absolute_floor + LIMITS["trace_relative"] * scale))}


def check_axis(ops, axis, stories, z, mass, loads, model, times):
    import numpy as np

    if axis == "x":
        inertia, forces, moments = model["inertia_about_y_m4"], loads[:, 0], loads[:, 4]
    else:
        inertia, forces, moments = model["inertia_about_x_m4"], loads[:, 1], -loads[:, 3]
    young = model["youngs_modulus_pa"]
    omega, static, reference = cantilever_reference(
        z, mass, young * inertia, forces, moments, model["first_mode_damping_ratio"], model["ramp_s"], times)
    args = (ops, z, mass, young, inertia, forces, moments, model)
    steps = model["coarse_steps"]
    native_static = opensees_plane(*args, steps, static=True)
    _, coarse = opensees_plane(*args, steps)
    native_omega, fine = opensees_plane(*args, 2 * steps)
    analytical_drift = drift_ratios(reference, z)
    native_drift = drift_ratios(fine, z)
    comparisons = {}
    for label, actual, truth, drift in (("coarse", coarse, reference[::2], analytical_drift[::2]),
                                        ("fine", fine, reference, analytical_drift)):
        comparisons[label] = {
            "step_s": model["duration_s"] / (len(actual) - 1),
            "displacement_m": trace_check(truth, actual, LIMITS["displacement_floor_m"]),
            "drift_ratio": trace_check(drift, drift_ratios(actual, z), LIMITS["drift_ratio_floor"])}
    checks = {"frequencies": bool(np.all(np.abs(native_omega / omega - 1) <= LIMITS["frequency_relative"])),
              "static": bool(np.allclose(native_static, static, rtol=LIMITS["static_relative"], atol=LIMITS["displacement_floor_m"])),
              "displacement_time_history": comparisons["fine"]["displacement_m"]["passed"],
              "drift_time_history": comparisons["fine"]["drift_ratio"]["passed"]}
    results = []
    for i, story in enumerate(stories):
        a = int(np.argmax(np.abs(analytical_drift[:, i])))
        b = int(np.argmax(np.abs(native_drift[:, i])))
        results.append({"id": story["id"], "z_m": float(z[i]), "mass_kg": float(mass[i]),
                        "force_n": float(forces[i]), "bending_couple_nm": float(moments[i]),
                        "static_m": {"analytical": float(static[i]), "opensees": float(native_static[i])},
                        "peak_drift_ratio": {"analytical": float(analytical_drift[a, i]), "analytical_time_s": float(times[a]),
                                             "opensees": float(native_drift[b, i]), "opensees_time_s": float(times[b])},
                        "displacement_m": {"analytical": reference[:, i].tolist(), "opensees": fine[:, i].tolist()}})
    return {"rigidity_nm2": young * inertia, "mass_damping_per_s": 2 * model["first_mode_damping_ratio"] * float(omega[0]),
            "frequencies_hz": {"analytical": (omega/(2*pi)).tolist(), "opensees": (native_omega/(2*pi)).tolist()},
            "checks": checks, "time_step_comparison": comparisons, "stories": results}


def check_attachment_line(stories):
    nodes = [s["node_xyz_m"] for s in stories]
    previous_z = 0.
    for x, y, z in nodes:
        if (x, y) != tuple(nodes[0][:2]) or z <= previous_z:
            raise ValueError("The reference beam requires collinear nodes at increasing heights above its fixed base")
        previous_z = z


def verify_response(case: Path, loads_raw: bytes, schedule_raw: bytes, model_raw: bytes, selection=None):
    transfer = verify_story_import(case, loads_raw, schedule_raw, selection)
    if not transfer["verified"] or transfer["numerical_screening"] != "screening_checks_passed":
        raise ValueError("Response requires a verified pressure transfer and a screened source case")
    import numpy as np
    import openseespy.opensees as ops

    stories = transfer["stories"]
    model = read_model(model_raw, [s["id"] for s in stories])
    check_attachment_line(stories)
    z = np.array([s["node_xyz_m"][2] for s in stories])
    mass = np.array([model["mass_kg_by_story"][s["id"]] for s in stories])
    loads = np.array([s["imported_at_node"] for s in stories])
    times = np.linspace(0., model["duration_s"], 2 * model["coarse_steps"] + 1)
    axes = {axis: check_axis(ops, axis, stories, z, mass, loads, model, times) for axis in ("x", "y")}
    hashes = {**transfer["sha256"], "case_inputs": sha256((case / "inputs.json").read_bytes()).hexdigest(),
              "model": sha256(model_raw).hexdigest()}
    return {"schema_version": 1, "kind": "cantilever_pressure_response",
            "verified": all(all(a["checks"].values()) for a in axes.values()), "load_case": transfer["load_case"],
            "wind_from_deg": transfer["wind_from_deg"], "openfoam_build": transfer["openfoam_build"],
            "opensees_version": transfer["opensees_version"], "numerical_screening": transfer["numerical_screening"],
            "pressure_transfer_checks": transfer["checks"], "sha256": hashes,
            "base_xyz_m": transfer["frame"]["base_xyz_m"], "model": model, "tolerances": LIMITS,
            "load_history": "All story forces and couples rise linearly from zero to full load, then remain constant.",
            "time_s": times.tolist(), "axes": axes}


def story_history(stories, index, quantity, *, method=None):
    story = stories[index]
    actual = story["displacement_m"]
    if quantity == "displacement":
        return actual[method] if method else actual
    if quantity != "drift":
        raise ValueError("Choose displacement or drift")
    lower = stories[index - 1] if index else None
    height = story["z_m"] - (lower["z_m"] if lower else 0.)

    def drift(key):
        series = actual[key]
        if lower is None:
            return [u / height for u in series]
        return [(a - b) / height for a, b in zip(series, lower["displacement_m"][key], strict=True)]

    return drift(method) if method else {key: drift(key) for key in actual}


def response_csv(report):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("time_s", "load_factor", "axis", "story_id", "node_z_m", "analytical_displacement_m",
                     "opensees_displacement_m", "analytical_drift_ratio", "opensees_drift_ratio"))
    for axis, result in report["axes"].items():
        stories = result["stories"]
        for index, story in enumerate(stories):
            u = story["displacement_m"]
            drift = story_history(stories, index, "drift")
            for t, a, b, da, db in zip(report["time_s"], u["analytical"], u["opensees"], drift["analytical"], drift["opensees"], strict=True):
                writer.writerow((t, min(t / report["model"]["ramp_s"], 1.), axis, story["id"], story["z_m"], a, b, da, db))
    return buffer.getvalue()
