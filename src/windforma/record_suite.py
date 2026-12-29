"""Run one building through a suite of ground motion records and state the response a design code takes from them."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import fsum

from . import accidental_torsion, cracked_sections, load_combinations, member_forces, progress, rc_bars, rc_columns
from .design_spectrum import (FACTOR_LIMITS, TARGET_DAMPING, combined_spectrum, design_spectrum, read_target, scaling_periods,
                              scaling_range)
from .seismic_design import (BUILDING_KEY, KEY as DESIGN_KEY, CONCRETE_SYSTEMS, check_building, add_bar_layout, add_beam_design, add_column_design, add_joint_design, design_values,
                             read_beam_materials, read_design, require_suite)
from .spectrum_analysis import checked_members, static_response
from .time_history import (AXES, GRAVITY_M_S2, LIMITS, SCALING_TOLERANCE, analyze_ground_motion, building_frame,
                           cracked_frame, every_period, linear_model, oscillator_demand, read_building, read_ground_motion,
                           reference_pattern, response_spectrum, spectrum_periods)


KIND = "opensees_frame_time_history_suite"
FEWEST = 2
MOST = 14
CODE_MINIMUM = 3
MEAN_FROM = 7
NAME_LENGTH = 80
SUITE_MEAN = "suite_mean"
EACH_RECORD = "each_record"
SCALING = (SUITE_MEAN, EACH_RECORD)
QUANTITIES = ("peak_displacement_m", "peak_drift_ratio", "peak_acceleration_m_s2", "peak_story_shear_n")
TOTALS = ("base_shear_n", "floor_force_base_shear_n", "overturning_moment_nm")
CRACKED_QUANTITIES = ("peak_displacement_m", "peak_drift_ratio", "peak_story_shear_n")
COMMON = ("opensees_version", "tolerances", "frame", "modes")
EXCHANGED_ROW = ("verified", "checks", "errors", "report_sha256", "time_step_s", "steps_per_sample", "components")
PEAK_OF_ONE = "Each value is the largest magnitude of a response during one record. "
PEAK_OF_BOTH = ("Every record is analysed twice, the second time with its two components exchanged. Each value is the largest "
                "magnitude of a response during either analysis of one record. ")
RULE = "The design value is the mean of those peaks with seven or more records and the largest of them with fewer."


def encoded(report: dict) -> bytes:
    return (json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n").encode()


def read_suite(model: dict, suite) -> list[str]:
    if not isinstance(suite, (list, tuple)) or not FEWEST <= len(suite) <= MOST:
        raise ValueError(f"A suite needs {FEWEST} to {MOST} ground motion records")
    names = []
    for entry in suite:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("Give every record of the suite as a name and its files")
        name, records = entry
        if not isinstance(name, str) or not name.strip() or len(name) > NAME_LENGTH or not name.isprintable():
            raise ValueError(f"Name every record with 1 to {NAME_LENGTH} printable characters")
        if not isinstance(records, dict) or set(records) != set(model["record_scale"]):
            raise ValueError(f"Record {name} needs one file for each direction that has a scale factor")
        names.append(name)
    if len(set(names)) != len(names):
        raise ValueError("Give every record of the suite its own name")
    return names


def suite_factors(spectra, goal, required_ratio: float):
    import numpy as np

    spectra, goal = np.asarray(spectra, dtype=float), np.asarray(goal, dtype=float)
    if np.any(spectra <= 0):
        raise ValueError("A record has no response at one of the scaling periods, so the suite cannot be scaled")
    fit = np.exp(np.mean(np.log(goal / spectra), axis=1))
    demand = required_ratio * goal / np.mean(fit[:, None] * spectra, axis=0)
    index = int(np.argmax(demand))
    return fit, float(demand[index]), index


def suite_scaling(names, motions, target, fundamental, cracked=None):
    import numpy as np

    lower, upper = scaling_range(target, every_period(fundamental, cracked))
    grid = scaling_periods(lower, upper)
    shape = (target["sds_g"], target["sd1_g"], target["long_period_s"])
    spectra = [combined_spectrum({axis: response_spectrum(values, dt, TARGET_DAMPING, grid)[1] for axis, values in motion.items()})
               for motion, dt in motions]
    fit, lift, index = suite_factors(spectra, design_spectrum(grid, *shape) * GRAVITY_M_S2, target["required_ratio"])
    factors = [float(lift * value) for value in fit]
    for name, factor in zip(names, factors, strict=True):
        if not FACTOR_LIMITS[0] <= factor <= FACTOR_LIMITS[1]:
            raise ValueError(f"Record {name} would need a scale factor of {factor:.3g}, outside {FACTOR_LIMITS[0]:g} to "
                             f"{FACTOR_LIMITS[1]:g}. Check the units of the record and the design spectrum, or choose another record.")
    controlling = float(grid[index])
    demands = [oscillator_demand(motion, dt, controlling, factor) for (motion, dt), factor in zip(motions, factors, strict=True)]
    required = target["required_ratio"] * float(design_spectrum(controlling, *shape)) * GRAVITY_M_S2
    display = spectrum_periods()
    shown = [factor * combined_spectrum({axis: response_spectrum(values, dt, TARGET_DAMPING, display)[1]
                                         for axis, values in motion.items()})
             for (motion, dt), factor in zip(motions, factors, strict=True)]
    return {
        "mode": SUITE_MEAN, "target": {**target, "damping_ratio": TARGET_DAMPING}, "fundamental_period_s": fundamental,
        **({} if cracked is None else {"cracked_period_s": cracked.periods}), "period_range_s": [lower, upper], "periods_checked": len(grid),
        "combination": "single_component" if len(motions[0][0]) == 1 else "srss",
        "factors": factors, "fit_factors": [float(value) for value in fit], "suite_factor": lift,
        "controlling_period_s": controlling, "independent_ratio": fsum(demands) / len(demands) / required,
        "independent_tolerance": SCALING_TOLERANCE, "period_s": display.tolist(),
        "target_pseudo_acceleration_m_s2": (design_spectrum(display, *shape) * GRAVITY_M_S2).tolist(),
        "record_pseudo_acceleration_m_s2": [values.tolist() for values in shown],
        "mean_pseudo_acceleration_m_s2": np.mean(shown, axis=0).tolist(),
    }


def shared_scaling(model, names, suite, target, cracked=None):
    import numpy as np

    block = {}

    def prepare(periods):
        if not block:
            motions = []
            for _, records in suite:
                parsed = {axis: read_ground_motion(records[axis]) for axis in AXES if axis in records}
                motions.append(({axis: model["record_scale"][axis] * np.array(motion["acceleration_m_s2"])
                                 for axis, motion in parsed.items()}, next(iter(parsed.values()))["dt_s"]))
            block.update(suite_scaling(names, motions, target, periods, cracked))
        return block

    def factor_for(index):
        def factor(periods):
            scaling = prepare(periods)
            return {"mode": SUITE_MEAN, "factor": scaling["factors"][index], "fit_factor": scaling["fit_factors"][index],
                    "suite_factor": scaling["suite_factor"]}
        return factor

    return block, factor_for


def exchanged(records):
    return {"x": records["y"], "y": records["x"]}


def larger(peaks, quantities=QUANTITIES, totals=TOTALS):
    first, *others = peaks
    if not others:
        return first
    second, = others
    return {**{quantity: [[max(pair) for pair in zip(*rows, strict=True)] for rows in zip(first[quantity], second[quantity], strict=True)]
               for quantity in quantities},
            **{total: [max(pair) for pair in zip(first[total], second[total], strict=True)] for total in totals}}


def statistic(values, names, rule):
    largest = max(range(len(values)), key=values.__getitem__)
    mean = fsum(values) / len(values)
    return {"values": values, "mean": mean, "largest": values[largest], "largest_record": names[largest],
            "design": mean if rule == "mean" else values[largest]}


def record_row(name, report, digest):
    excitation = report["excitation"]
    scaling = report.get("spectrum_scaling") or report.get("suite_scaling") or {}
    return {
        "name": name, "verified": report["verified"], "checks": report["checks"], "errors": report["errors"],
        "report_sha256": digest, "sha256": {key: value for key, value in report["sha256"].items() if key != "model"},
        "duration_s": excitation["duration_s"], "time_step_s": report["time_step_s"], "steps_per_sample": report["steps_per_sample"],
        "scale_factor": scaling.get("factor", 1.0),
        "components": {axis: {key: component[key] for key in ("format", "time_step_s", "samples", "scale", "peak_ground_acceleration_g")}
                       for axis, component in excitation["components"].items()},
    }


def record_peaks(report):
    levels = report["levels"]
    return {**{quantity: [[abs(level[quantity][axis]["signed"]) for axis in AXES] for level in levels] for quantity in QUANTITIES},
            **{total: [abs(report[total][axis]["signed"]) for axis in AXES] for total in TOTALS}}


def record_spectrum(report):
    import numpy as np

    scaling = report.get("spectrum_scaling")
    if scaling:
        return scaling["record_pseudo_acceleration_m_s2"]
    return combined_spectrum({axis: np.array(values)
                              for axis, values in report["response_spectrum"]["pseudo_acceleration_m_s2"].items()}).tolist()


def drift_check(levels, limit_pct):
    limit = float(limit_pct)
    intervals = []
    for level in levels:
        for axis in AXES:
            drift = level["peak_drift_ratio"][axis]
            design = drift["design"] * 100
            intervals.append({"id": level["id"], "axis": axis, "design_pct": design, "mean_pct": drift["mean"] * 100,
                              "largest_pct": drift["largest"] * 100, "largest_record": drift["largest_record"],
                              "utilization_pct": design / limit * 100,
                              "status": "exceeds" if design > limit else "at_limit" if design == limit else "within"})
    index = max(range(len(intervals)), key=lambda i: intervals[i]["design_pct"])
    return {"limit_pct": limit, "intervals": intervals, "governing_index": index,
            "exceeded_count": sum(row["status"] == "exceeds" for row in intervals)}


def member_peaks(reports):
    import numpy as np

    return {kind: np.maximum.reduce([np.array(report[member_forces.KEY][member_forces.PEAK][kind]) for report in reports])
            for kind in ("columns", "beams")}


def suite_gravity(model, gravity_loads):
    import openseespy.opensees as ops

    frame, _ = building_frame(model)
    try:
        return load_combinations.gravity_forces(ops, frame, gravity_loads)
    finally:
        ops.wipe()


def suite_torsion(model, levels, gravity=None, cracked=None):
    import openseespy.opensees as ops

    frame, stories = building_frame(model) if cracked is None else (cracked.frame, None)
    if ops.getNodeTags() or ops.getEleTags():
        raise ValueError("Use a fresh OpenSees interpreter for the accidental torsion of the suite")
    axes = [axis for axis in AXES if axis in model["record_scale"]]
    shears = {axis: [level["peak_story_shear_n"][axis]["design"] for level in levels] for axis in axes}
    edges = {axis: accidental_torsion.plan_edges(frame, axis, [level["peak_drift_ratio"][axis]["design"] for level in levels])
             for axis in axes}
    try:
        system = linear_model(ops, frame, reference_pattern(frame, stories), model["modes"], gravity) if cracked is None else cracked.system
        ops.wipe()
        return accidental_torsion.checked_torsion(ops, frame, system, gravity, shears, edges, static_response,
                                                  accidental_torsion.RECORDS_PART, checked_members if cracked is None else None)
    finally:
        ops.wipe()


def cracked_suite(model, first_levels, peaks, names, rule, weights, cracked):
    system = cracked.system
    levels = [{"id": level["id"], **{quantity: {axis: statistic([peak[quantity][k][d] for peak in peaks], names, rule)
                                                for d, axis in enumerate(AXES)} for quantity in CRACKED_QUANTITIES}}
              for k, level in enumerate(first_levels)]
    twists, error, _ = suite_torsion(model, levels, weights, cracked)
    for k, level in enumerate(levels):
        level["drift_ratio"] = {axis: twist.drift[k] for axis, twist in twists.items()}
    worst = max(error, system.errors.get("p_delta_relative", 0.0))
    block = {**cracked_sections.basis(), "fundamental_period_s": cracked.periods, "levels": levels,
             accidental_torsion.KEY: accidental_torsion.summary({axis: twist.block for axis, twist in twists.items()}),
             **({} if system.second_order is None else {"p_delta": system.second_order})}
    return block, worst, all(system.checks.values()) and worst <= LIMITS["solver_relative"]


def each_record_scaling(first, rows, spectra):
    import numpy as np

    return {
        "mode": EACH_RECORD, **{key: first[key] for key in ("target", "fundamental_period_s", "cracked_period_s", "period_range_s",
                                                            "periods_checked", "combination", "independent_tolerance", "period_s",
                                                            "target_pseudo_acceleration_m_s2") if key in first},
        "factors": [row["scale_factor"] for row in rows], "record_pseudo_acceleration_m_s2": spectra,
        "mean_pseudo_acceleration_m_s2": np.mean(spectra, axis=0).tolist(),
    }


def analyze_suite(model_raw: bytes, suite, drift_limit_pct=None, target=None, scaling=SUITE_MEAN, keep=None,
                  exchange=False, design=None, gravity_loads=None, beam_materials=None, column_bars=None, bar_sizes=None) -> dict:
    import numpy as np

    model = read_building(model_raw)
    names = read_suite(model, suite)
    entered, target = target, None if target is None else read_target(target)
    if design is not None:
        design = read_design(design)
        require_suite(target, len(suite))
    if gravity_loads is not None:
        if design is None:
            raise ValueError("Load combinations need the design values: choose the structural system and the seismic class")
        gravity_loads = load_combinations.read_gravity(gravity_loads)
    if beam_materials is not None:
        beam_materials = read_beam_materials(model, design, gravity_loads, beam_materials, column_bars)
    if column_bars is not None:
        column_bars = rc_columns.read_inputs(model, beam_materials, column_bars)
    bar_sizes = rc_bars.read_inputs(bar_sizes, beam_materials, column_bars)
    if scaling not in SCALING:
        raise ValueError("Scale the suite by its average spectrum or each record on its own")
    scales = model["record_scale"]
    if exchange and (set(scales) != set(AXES) or scales["x"] != scales["y"]):
        raise ValueError("Exchanging the two components needs records along X and Y with the same scale factor")
    import openseespy.opensees as ops

    frame = building_frame(model)[0]
    building = check_building(model, design, beam_materials, frame.ids)
    weights = load_combinations.sway_loads(model, frame, gravity_loads)
    cracked = None
    if design is not None and design["system"] in CONCRETE_SYSTEMS:
        with progress.scope("cracked"):
            cracked = cracked_frame(ops, model, [axis for axis in AXES if axis in model["record_scale"]], weights)
    together = target is not None and scaling == SUITE_MEAN
    block, factor_for = shared_scaling(model, names, suite, target, cracked) if together else ({}, None)
    rule = "mean" if len(suite) >= MEAN_FROM else "largest"
    turns = (False, True) if exchange else (False,)
    rows, peaks, forces, spectra, first, influence, softer = [], [], [], [], None, {}, []
    for index, (name, records) in enumerate(suite):
        runs = []
        for turned in turns:
            with progress.scope(f"record-{len(turns) * index + turned + 1}"):
                report = analyze_ground_motion(model_raw, exchanged(records) if turned else records, drift_limit_pct,
                                               None if together else entered, factor_for(index) if together else None,
                                               influence, None if gravity_loads is None else weights, cracked)
            raw = encoded(report)
            if keep is not None:
                keep(index, turned, raw)
            runs.append((report, sha256(raw).hexdigest()))
        row = record_row(name, *runs[0])
        if exchange:
            row["exchanged"] = {key: value for key, value in record_row(name, *runs[1]).items() if key in EXCHANGED_ROW}
        rows.append(row)
        peaks.append(larger([record_peaks(report) for report, _ in runs]))
        forces.append(member_peaks([report for report, _ in runs]))
        if cracked is not None:
            softer.append(larger([report[cracked_sections.KEY] for report, _ in runs], CRACKED_QUANTITIES, ()))
        spectra.append(record_spectrum(runs[0][0]))
        if first is None:
            first = runs[0][0]
    analyses = [part for row in rows for part in (row, row.get("exchanged")) if part]
    progress.report("statistics")
    levels = [{
        **{key: level[key] for key in ("id", "z_m", "height_m", "mass_kg")},
        **{quantity: {axis: statistic([peak[quantity][k][d] for peak in peaks], names, rule) for d, axis in enumerate(AXES)}
           for quantity in QUANTITIES}} for k, level in enumerate(first["levels"])]
    checks = {"records_verified": all(row["verified"] for row in analyses)}
    errors = {"largest_newmark_relative": max(row["errors"]["newmark_relative"] for row in analyses),
              "largest_peak_relative": max(row["errors"]["peak_relative"] for row in analyses),
              "member_envelope_relative": max(row["errors"]["member_envelope_relative"] for row in analyses)}
    summary = {
        "schema_version": 1, "kind": KIND, "verified": False, "checks": checks, "errors": errors,
        "statistic": {"rule": rule, "record_count": len(suite), "analysis_count": len(analyses), "mean_from": MEAN_FROM,
                      "code_minimum": CODE_MINIMUM, "components_exchanged": exchange,
                      "description": PEAK_OF_BOTH + RULE if exchange else PEAK_OF_ONE + RULE},
        "sha256": {"model": sha256(model_raw).hexdigest()}, "model": model,
        **{key: first[key] for key in COMMON}, **({"p_delta": first["p_delta"]} if "p_delta" in first else {}),
        "records": rows, "levels": levels,
        **{total: {axis: statistic([peak[total][d] for peak in peaks], names, rule) for d, axis in enumerate(AXES)} for total in TOTALS},
    }
    if drift_limit_pct is not None:
        summary["drift_check"] = drift_check(levels, drift_limit_pct)
    progress.report("torsion")
    with progress.scope("torsion"):
        twists, errors["accidental_torsion_relative"], twisted = suite_torsion(model, levels, weights)
    if cracked is not None:
        summary[cracked_sections.KEY], errors[cracked_sections.ERROR], checks[cracked_sections.CHECK] = cracked_suite(
            model, first["levels"], softer, names, rule, weights, cracked)
    checks["accidental_torsion"] = errors["accidental_torsion_relative"] <= LIMITS["solver_relative"]
    errors["member_equilibrium_relative"] = max(*(row["errors"]["member_equilibrium_relative"] for row in analyses),
                                                *(error for cases in twisted.values() for _, error in cases))
    checks["member_equilibrium"] = errors["member_equilibrium_relative"] <= LIMITS["solver_relative"]
    summary[member_forces.KEY] = member_forces.suite_summary(
        first[member_forces.KEY], forces, rule,
        {axis: {member_forces.TORSION_PART: cases[1][0],
                **({member_forces.AMPLIFIED_PART: cases[2][0]} if len(cases) > 2 else {})} for axis, cases in twisted.items()},
        errors["member_equilibrium_relative"], errors["member_envelope_relative"])
    if gravity_loads is not None:
        progress.report("loads")
        loads = suite_gravity(model, gravity_loads)
        errors["gravity_equilibrium_relative"] = loads["equilibrium_relative"]
        checks["gravity_equilibrium"] = errors["gravity_equilibrium_relative"] <= LIMITS["solver_relative"]
        summary[load_combinations.KEY] = loads
    for k, level in enumerate(levels):
        level[accidental_torsion.SUITE_DRIFT_KEY] = {axis: twist.drift[k] for axis, twist in twists.items()}
    summary[accidental_torsion.KEY] = accidental_torsion.summary({axis: twist.block for axis, twist in twists.items()})
    if together:
        errors["spectrum_scaling_relative"] = abs(block["independent_ratio"] - 1)
        checks["suite_scaling"] = errors["spectrum_scaling_relative"] <= SCALING_TOLERANCE
        summary["spectrum_scaling"] = block
    elif target is not None:
        summary["spectrum_scaling"] = each_record_scaling(first["spectrum_scaling"], rows, spectra)
    else:
        spectrum = first["response_spectrum"]
        summary["response_spectra"] = {"damping_ratio": spectrum["damping_ratio"], "period_s": spectrum["period_s"],
                                       "record_pseudo_acceleration_m_s2": spectra,
                                       "mean_pseudo_acceleration_m_s2": np.mean(spectra, axis=0).tolist()}
    if building is not None:
        summary[BUILDING_KEY] = building
    if design is not None:
        summary[DESIGN_KEY] = design_values(summary, design)
    if beam_materials is not None:
        frame_state = rc_columns.stability(ops, frame, beam_materials["concrete_strength_mpa"])
        add_beam_design(summary, model, beam_materials, load_combinations.beam_totals(frame, loads["floor_load_n_m2"]), frame_state)
        if column_bars is not None:
            add_column_design(summary, model, beam_materials, column_bars, frame_state)
        add_joint_design(summary, model, frame_state)
        add_bar_layout(summary, model, frame_state, bar_sizes, frame)
    summary["verified"] = all(checks.values())
    progress.report("report")
    return summary


def story_csv(summary: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(("story_id", "top_z_m", "quantity", "direction", "design", "mean", "largest", "largest_record",
                     *(row["name"] for row in summary["records"])))
    for level in summary["levels"]:
        for quantity in QUANTITIES:
            for axis in AXES:
                values = level[quantity][axis]
                writer.writerow((level["id"], level["z_m"], quantity, axis, values["design"], values["mean"], values["largest"],
                                 values["largest_record"], *values["values"]))
    return buffer.getvalue()
