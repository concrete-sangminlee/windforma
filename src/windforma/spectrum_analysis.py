"""Combine the modal responses of a rigid-diaphragm OpenSees frame to a design response spectrum."""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite, pi

from . import accidental_torsion, cracked_sections, load_combinations, member_forces, p_delta, progress, rc_bars, rc_columns
from .design_spectrum import TARGET_DAMPING, design_spectrum, number
from .drift_check import DriftLimitError
from .frame_analysis import drift_fields, modal_rows
from .seismic_design import (BUILDING_KEY, CLOSE_PERIODS, CONCRETE_SYSTEMS, KEY as DESIGN_KEY, check_building, MODAL_MASS_SHARE, add_bar_layout, add_beam_design, add_column_design,
                             add_joint_design,
                             read_beam_materials, read_design, spectrum_design_values)
from .site_spectrum import SITE_KEY, SPECTRUM_KEYS, from_site
from .time_history import (AXES, GRAVITY_KEY, GRAVITY_M_S2, LIMITS, building_frame, cracked_frame, linear_model, read_building,
                           reference_pattern)


KIND = "opensees_frame_response_spectrum"
CQC, SRSS = "cqc", "srss"
COMBINATIONS = (CQC, SRSS)
VERIFIED_MASS_SHARE = 0.99
LISTED_MASS_SHARE = 1e-6
SIGNIFICANT_MASS_SHARE = 0.01
COMPLETENESS = 1e-9
SHARE_TOLERANCE = 1e-12
CURVE_PERIODS = 160
CURVE_RANGE_S = (0.02, 6.0)
CURVE_MARGIN = 1.25


def read_spectrum(values) -> dict:
    values, site = from_site(values)
    if not isinstance(values, dict) or set(values) != set(SPECTRUM_KEYS) or not all(number(values[key]) for key in SPECTRUM_KEYS):
        raise ValueError("Give the design spectrum as finite numbers: " + ", ".join(SPECTRUM_KEYS))
    spectrum = {key: float(values[key]) for key in SPECTRUM_KEYS}
    if site is not None:
        spectrum[SITE_KEY] = site
    if spectrum["sds_g"] <= 0 or spectrum["sd1_g"] <= 0:
        raise ValueError("The design spectral accelerations SDS and SD1 must be greater than zero, in g")
    corner = spectrum["sd1_g"] / spectrum["sds_g"]
    if spectrum["long_period_s"] < corner:
        raise ValueError(f"The long-period transition TL must be at least SD1/SDS = {corner:.3g} s")
    return spectrum


def read_limit(limit_pct) -> float:
    try:
        limit = float(limit_pct)
    except (ValueError, TypeError, OverflowError):
        limit = 0.0
    if not isfinite(limit) or limit <= 0 or isinstance(limit_pct, bool):
        raise DriftLimitError("Enter a finite drift limit greater than zero, in percent.")
    return limit


def correlation(omega, ratio):
    import numpy as np

    omega = np.asarray(omega, dtype=float)
    beta = omega[None, :] / omega[:, None]
    return 8 * ratio**2 * (1 + beta) * beta**1.5 / ((1 - beta**2)**2 + 4 * ratio**2 * beta * (1 + beta)**2)


def combine(modal, weights):
    import numpy as np

    return np.sqrt(np.maximum(np.einsum("i...,ij,j...->...", modal, weights, modal), 0.0))


def closest_periods(omega, share):
    import numpy as np

    modes = np.flatnonzero(share >= SIGNIFICANT_MASS_SHARE)
    if len(modes) < 2:
        return None
    ratios = omega[modes[:-1]] / omega[modes[1:]]
    index = int(np.argmax(ratios))
    return {"modes": [int(modes[index]) + 1, int(modes[index + 1]) + 1], "period_ratio": float(ratios[index])}


def static_response(ops, frame, loads, gravity):
    import numpy as np

    if gravity is not None:
        return p_delta.loaded_sway(ops, frame, gravity, loads)
    frame.build(ops)
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    frame.apply(ops, loads)
    ops.integrator("LoadControl", 1.)
    ops.analysis("Static")
    if ops.analyze(1) != 0:
        raise ValueError("OpenSees could not solve the frame under the forces of a vibration mode")
    state = np.array(frame.master_state(ops))
    shears = np.zeros((len(frame.zs), 2))
    for tag, level, _, _ in frame.columns:
        shears[level - 1] += ops.eleForce(tag)[6:8]
    return state, shears


def static_error(expected, carried, state, shears, floors):
    import numpy as np

    worst = float(np.max(np.abs(shears - carried)) / np.max(np.abs(carried)))
    for d, floor in enumerate(floors):
        scale = float(np.max(np.abs(expected[d::3])))
        if scale > floor:
            worst = max(worst, float(np.max(np.abs(state[d::3] - expected[d::3])) / scale))
    return worst


def direction_response(frame, elastic, mass, omega, shapes, d, acceleration, weights):
    import numpy as np

    count = len(frame.zs)
    influence = np.zeros(len(mass))
    influence[d::3] = 1.0
    generalized = np.einsum("ij,i,ij->j", shapes, mass, shapes)
    participation = shapes.T @ (mass * influence) / generalized
    share = participation**2 * generalized / mass[d::3].sum()
    displacement = shapes * (participation * acceleration / omega**2)
    restoring = elastic @ displacement
    shear = np.cumsum(restoring[d::3][::-1], axis=0)[::-1]
    forces = mass[:, None] * shapes * (participation * acceleration)
    edges = drift_fields(frame, displacement.T.reshape(len(omega), count, 3))[AXES[d]]["edges"]
    return {
        "participation": participation, "share": share, "displacement": displacement, "restoring": restoring,
        "forces": forces, "shear": shear,
        "completeness": float(np.max(np.abs(shapes @ participation - influence))),
        "combined": {
            "displacement": combine(displacement[d::3].T, weights), "shear": combine(shear.T, weights),
            "floor_forces": float(combine(forces[d::3].sum(axis=0), weights)),
            "overturning": float(combine(np.array(frame.zs) @ restoring[d::3], weights)),
            "drift": [(position, combine(values, weights)) for position, values in edges],
        },
    }


def checked_members(ops, frame, floor_forces):
    columns, beams = member_forces.read(ops, frame)
    return (columns, beams), member_forces.equilibrium_error(frame, floor_forces, columns)


def modes_for(share, target):
    import numpy as np

    ranked = np.argsort(-share, kind="stable")
    return ranked[:int(np.searchsorted(np.cumsum(share[ranked]), target - SHARE_TOLERANCE)) + 1]


def verified_statically(ops, frame, system, responses, gravity):
    import numpy as np

    count, worst = len(frame.zs), 0.0
    for response in responses.values():
        for index in modes_for(response["share"], VERIFIED_MASS_SHARE):
            pattern = {"diaphragm": [tuple(response["forces"][3 * k:3 * k + 3, index]) for k in range(count)],
                       "column_vertical": [np.zeros(frame.per_level) for _ in range(count)]}
            state, shears = static_response(ops, frame, pattern, gravity)
            ops.wipe()
            carried = np.cumsum(response["restoring"][:, index].reshape(count, 3)[::-1, :2], axis=0)[::-1]
            worst = max(worst, static_error(response["displacement"][:, index], carried, state, shears, system.floors[:3]))
    return worst


def modal_responses(frame, system, axes, scales, spectrum, combination):
    import numpy as np

    omega = system.reduced_omega
    periods = 2 * pi / omega
    ordinate = design_spectrum(periods, spectrum["sds_g"], spectrum["sd1_g"], spectrum["long_period_s"])
    weights = correlation(omega, TARGET_DAMPING) if combination == CQC else np.eye(len(omega))
    return periods, ordinate, weights, {axis: direction_response(frame, system.elastic, system.mass, omega, system.reduced_shapes, AXES.index(axis),
                                                                 abs(scales[axis]) * ordinate * GRAVITY_M_S2, weights) for axis in axes}


def cracked_sway(ops, model, axes, gravity, spectrum, combination):
    cracked = cracked_frame(ops, model, axes, gravity)
    frame, system = cracked.frame, cracked.system
    periods, _, _, responses = modal_responses(frame, system, axes, model["record_scale"], spectrum, combination)
    worst = max(verified_statically(ops, frame, system, responses, gravity), system.errors.get("p_delta_relative", 0.0))
    twists, error, _ = accidental_torsion.checked_torsion(
        ops, frame, system, gravity, {axis: responses[axis]["combined"]["shear"] for axis in axes},
        {axis: responses[axis]["combined"]["drift"] for axis in axes}, static_response)
    worst = max(worst, error)
    block = {
        **cracked_sections.basis(), "fundamental_period_s": cracked.periods,
        "levels": [{"id": story, "displacement_m": {axis: float(responses[axis]["combined"]["displacement"][k]) for axis in axes},
                    "drift_ratio": {axis: twists[axis].drift[k] for axis in axes}} for k, story in enumerate(frame.ids)],
        accidental_torsion.KEY: accidental_torsion.summary({axis: twists[axis].block for axis in axes}),
        **({} if system.second_order is None else {"p_delta": system.second_order}),
    }
    passed = all(system.checks.values()) and worst <= LIMITS["solver_relative"] and all(
        response["completeness"] <= COMPLETENESS for response in responses.values())
    return block, worst, passed


def drift_check(levels, axes, limit):
    intervals = []
    for level in levels:
        for axis in axes:
            drift = level["drift_ratio"][axis]["value"] * 100
            intervals.append({"id": level["id"], "axis": axis, "lower_z_m": level["z_m"] - level["height_m"], "upper_z_m": level["z_m"],
                              "drift_pct": drift, "edge_m": level["drift_ratio"][axis]["edge_m"],
                              "utilization_pct": drift / limit * 100,
                              "status": "exceeds" if drift > limit else "at_limit" if drift == limit else "within"})
    index = max(range(len(intervals)), key=lambda i: intervals[i]["drift_pct"])
    return {"limit_pct": limit, "intervals": intervals, "governing_index": index,
            "exceeded_count": sum(row["status"] == "exceeds" for row in intervals)}


def analyze_response_spectrum(model_raw: bytes, spectrum, combination=CQC, drift_limit_pct=None, design=None,
                              gravity_loads=None, beam_materials=None, column_bars=None, bar_sizes=None) -> dict:
    model = read_building(model_raw)
    spectrum = read_spectrum(spectrum)
    if combination not in COMBINATIONS:
        raise ValueError("Combine the modes by CQC or SRSS")
    if drift_limit_pct is not None:
        drift_limit_pct = read_limit(drift_limit_pct)
    if design is not None:
        design = read_design(design)
    if gravity_loads is not None:
        if design is None:
            raise ValueError("Load combinations need the design values: choose the structural system and the seismic class")
        gravity_loads = load_combinations.read_gravity(gravity_loads)
    if beam_materials is not None:
        beam_materials = read_beam_materials(model, design, gravity_loads, beam_materials, column_bars)
    if column_bars is not None:
        column_bars = rc_columns.read_inputs(model, beam_materials, column_bars)
    bar_sizes = rc_bars.read_inputs(bar_sizes, beam_materials, column_bars)
    building = check_building(model, design, beam_materials, [f"L{k:02d}" for k in range(1, len(model["story_heights_m"]) + 1)])
    import numpy as np
    import openseespy.opensees as ops

    frame, stories = building_frame(model)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the response spectrum analysis")
    gravity = load_combinations.sway_loads(model, frame, gravity_loads)
    count = len(frame.zs)
    axes = [axis for axis in AXES if axis in model["record_scale"]]
    directions, cracked = {}, None
    try:
        system = linear_model(ops, frame, reference_pattern(frame, stories), model["modes"], gravity)
        checks, errors, omega, shapes = system.checks, system.errors, system.reduced_omega, system.reduced_shapes
        progress.report("modes")
        periods, ordinate, weights, responses = modal_responses(frame, system, axes, model["record_scale"], spectrum, combination)
        errors["modal_completeness"] = 0.0
        progress.report("verification")
        errors["modal_static_relative"] = verified_statically(ops, frame, system, responses, gravity)
        progress.report("members")
        modal_columns, modal_beams, errors["member_equilibrium_relative"] = member_forces.modal_forces(
            ops, frame, system, gravity, static_response)
        progress.report("torsion")
        twists, errors["accidental_torsion_relative"], twisted = accidental_torsion.checked_torsion(
            ops, frame, system, gravity, {axis: responses[axis]["combined"]["shear"] for axis in axes},
            {axis: responses[axis]["combined"]["drift"] for axis in axes}, static_response, collect=checked_members)
        errors["member_equilibrium_relative"] = max(errors["member_equilibrium_relative"],
                                                    *(error for axis in axes for _, error in twisted[axis]))
        member_directions = {axis: member_forces.direction_forces(
            modal_columns, modal_beams, responses[axis]["participation"] * abs(model["record_scale"][axis])
            * ordinate * GRAVITY_M_S2 / omega**2, weights, combine) for axis in axes}
        member_torsion = {axis: {member_forces.TORSION_PART: twisted[axis][1][0],
                                 **({member_forces.AMPLIFIED_PART: twisted[axis][2][0]} if len(twisted[axis]) > 2 else {})}
                          for axis in axes}
        if design is not None and design["system"] in CONCRETE_SYSTEMS:
            with progress.scope("cracked"):
                cracked, errors[cracked_sections.ERROR], checks[cracked_sections.CHECK] = cracked_sway(
                    ops, model, axes, gravity, spectrum, combination)
        gravity_block = None
        if gravity_loads is not None:
            progress.report("loads")
            gravity_block = load_combinations.gravity_forces(ops, frame, gravity_loads)
            errors["gravity_equilibrium_relative"] = gravity_block["equilibrium_relative"]
        for axis in axes:
            response = responses[axis]
            share, combined = response["share"], response["combined"]
            scale = abs(model["record_scale"][axis])
            roof = shapes[3 * (count - 1) + AXES.index(axis)]
            errors["modal_completeness"] = max(errors["modal_completeness"], response["completeness"])
            directions[axis] = {
                "spectrum_scale": scale, "fundamental_period_s": float(periods[int(np.argmax(share))]),
                "mass_ratio": float(share.sum()), "modes_for_code_mass": len(modes_for(share, MODAL_MASS_SHARE)),
                "verified_modes": sorted(int(index) + 1 for index in modes_for(share, VERIFIED_MASS_SHARE)),
                "closest_periods": closest_periods(omega, share),
                "modes": [{"mode": int(index) + 1, "period_s": float(periods[index]),
                           "spectral_acceleration_g": float(scale * ordinate[index]),
                           "participation_factor": float(response["participation"][index] * roof[index]),
                           "effective_mass_ratio": float(share[index]),
                           "base_shear_n": float(response["shear"][0, index])}
                          for index in np.flatnonzero(share >= LISTED_MASS_SHARE)],
                "base_shear_n": float(combined["shear"][0]), "floor_force_base_shear_n": combined["floor_forces"],
                "overturning_moment_nm": combined["overturning"],
                "roof_displacement_m": float(combined["displacement"][-1]),
            }
    finally:
        ops.wipe()
    checks["modal_static_response"] = errors["modal_static_relative"] <= LIMITS["solver_relative"]
    checks["modal_completeness"] = errors["modal_completeness"] <= COMPLETENESS
    checks["accidental_torsion"] = errors["accidental_torsion_relative"] <= LIMITS["solver_relative"]
    checks["member_equilibrium"] = errors["member_equilibrium_relative"] <= LIMITS["solver_relative"]
    if gravity_block is not None:
        checks["gravity_equilibrium"] = errors["gravity_equilibrium_relative"] <= LIMITS["solver_relative"]
    levels = []
    for k, story in enumerate(frame.ids):
        row = {"id": story, "z_m": frame.zs[k], "height_m": frame.heights[k], "mass_kg": frame.masses[k],
               "displacement_m": {}, "drift_ratio": {}, "story_shear_n": {}}
        for axis in axes:
            combined = responses[axis]["combined"]
            row["displacement_m"][axis] = float(combined["displacement"][k])
            row["drift_ratio"][axis] = twists[axis].drift[k]
            row["story_shear_n"][axis] = float(combined["shear"][k])
        levels.append(row)
    closest = [directions[axis]["closest_periods"] for axis in axes if directions[axis]["closest_periods"]]
    listed = [row["period_s"] for axis in axes for row in directions[axis]["modes"]]
    shortest, longest = min(CURVE_RANGE_S[0], min(listed)), max(CURVE_RANGE_S[1], CURVE_MARGIN * max(listed))
    corner = spectrum["sd1_g"] / spectrum["sds_g"]
    corners = [period for period in (0.2 * corner, corner, spectrum["long_period_s"]) if shortest < period < longest]
    curve = sorted({float(f"{value:.6g}") for value in (*np.geomspace(shortest, longest, CURVE_PERIODS), *corners)})
    report = {
        "schema_version": 1, "kind": KIND, "verified": all(checks.values()), "checks": checks, "errors": errors,
        "tolerances": {**LIMITS, "modal_completeness": COMPLETENESS, "verified_mass_share": VERIFIED_MASS_SHARE},
        "opensees_version": ops.version(), "sha256": {"model": sha256(model_raw).hexdigest()}, "model": model,
        "frame": {"type": "fixed_base_linear_elastic_3d_moment_frame_with_rigid_diaphragms",
                  "column_lines_x_m": frame.xs, "column_lines_y_m": frame.ys, "mass_center_xy_m": list(frame.center),
                  "plan_m": list(frame.plan), "column_count": len(frame.columns), "beam_count": len(frame.beams),
                  "sections": frame.sections},
        "modes": modal_rows(frame, system.omega, omega, system.shapes),
        "spectrum": {**spectrum, "damping_ratio": TARGET_DAMPING, "period_s": curve,
                     "acceleration_g": design_spectrum(curve, spectrum["sds_g"], spectrum["sd1_g"],
                                                       spectrum["long_period_s"]).tolist()},
        "combination": {"rule": combination, "damping_ratio": TARGET_DAMPING, "mode_count": len(omega),
                        "close_within": CLOSE_PERIODS,
                        "close_modes": any(row["period_ratio"] > 1 - CLOSE_PERIODS for row in closest)},
        "directions": directions, "levels": levels,
        accidental_torsion.KEY: accidental_torsion.summary({axis: twists[axis].block for axis in axes}),
        member_forces.KEY: member_forces.summary(frame, member_directions, member_torsion, errors["member_equilibrium_relative"]),
    }
    if gravity_block is not None:
        report[load_combinations.KEY] = gravity_block
    if building is not None:
        report[BUILDING_KEY] = building
    if cracked is not None:
        report[cracked_sections.KEY] = cracked
    if system.second_order is not None:
        report["p_delta"] = {"gravity_load_factor": model[GRAVITY_KEY], "includes_live_load": gravity_loads is not None, **system.second_order}
    if drift_limit_pct is not None:
        report["drift_check"] = drift_check(levels, axes, drift_limit_pct)
    if design is not None:
        report[DESIGN_KEY] = spectrum_design_values(report, design)
    if beam_materials is not None:
        frame_state = rc_columns.stability(ops, frame, beam_materials["concrete_strength_mpa"])
        add_beam_design(report, model, beam_materials,
                        load_combinations.beam_totals(frame, gravity_block["floor_load_n_m2"]), frame_state)
        if column_bars is not None:
            add_column_design(report, model, beam_materials, column_bars, frame_state)
        add_joint_design(report, model, frame_state)
        add_bar_layout(report, model, frame_state, bar_sizes, frame)
    progress.report("report")
    return report


def story_csv(report: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("story_id", "top_z_m", "direction", "displacement_m", "drift_ratio", "drift_edge_m", "story_shear_n",
                     "drift_ratio_of_combined_modes", "drift_ratio_of_accidental_torsion", "accidental_torsional_moment_nm",
                     "end_displacement_ratio", "torsional_amplification_factor"))
    torsion = report.get(accidental_torsion.KEY)
    for k, level in enumerate(report["levels"]):
        for axis in report["directions"]:
            drift = level["drift_ratio"][axis]
            twist = torsion["directions"][axis]["stories"][k] if torsion else {}
            writer.writerow((level["id"], level["z_m"], axis, level["displacement_m"][axis], drift["value"], drift["edge_m"],
                             level["story_shear_n"][axis], drift.get("combined_modes", ""), drift.get("accidental_torsion", ""),
                             twist.get("torsional_moment_nm", ""), twist.get("displacement_ratio", ""),
                             twist.get("amplification_factor", "")))
    return buffer.getvalue()


def modes_csv(report: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("direction", "mode", "period_s", "spectral_acceleration_g", "participation_factor", "effective_mass_ratio",
                     "base_shear_n"))
    for axis, direction in report["directions"].items():
        for row in direction["modes"]:
            writer.writerow((axis, row["mode"], row["period_s"], row["spectral_acceleration_g"], row["participation_factor"],
                             row["effective_mass_ratio"], row["base_shear_n"]))
    return buffer.getvalue()
