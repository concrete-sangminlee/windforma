"""Compare signed OpenSees results from two recorded cantilever models."""

from hashlib import sha256
import json
from math import isfinite
import re

from .building_response import read_model, story_history

SOURCES = {
    "case_inputs": "CFD case inputs", "source_summary": "Solver summary", "pressure_vtp": "Pressure surface",
    "pressure_table": "Pressure table", "structural_csv": "Simultaneous loads", "schedule_csv": "Node schedule",
}
CHECKS = {"frequencies", "static", "displacement_time_history", "drift_time_history"}


def finite(value):
    return type(value) in (float, int) and isfinite(value)


def read_record(raw):
    r = json.loads(raw)
    try:
        if r["kind"] != "cantilever_pressure_response" or (type(r["schema_version"]) is not int or r["schema_version"] != 1):
            raise ValueError("Supply a version 1 building-response JSON record.")
        if r["numerical_screening"] != "screening_checks_passed" or not r["pressure_transfer_checks"] or any(
                ok is not True for ok in r["pressure_transfer_checks"].values()):
            raise ValueError("Expected a screened pressure case with verified load transfer.")
        if any(not re.fullmatch("[0-9a-f]{64}", r["sha256"][k]) for k in (*SOURCES, "model")):
            raise ValueError("A response source fingerprint is missing or invalid.")
        times = r["time_s"]
        if not times or not all(map(finite, times)) or times[0] != 0 or any(a >= b for a, b in zip(times, times[1:])):
            raise ValueError("Response sample times must increase from zero.")
        stories = r["axes"]["x"]["stories"]
        ids = [s["id"] for s in stories]
        if not ids or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Expected distinct attachment IDs.")
        model = read_model(json.dumps(r["model"]), ids)
        if len(times) != 2 * model["coarse_steps"] + 1 or times[-1] != model["duration_s"]:
            raise ValueError("The response sampling differs from its model.")
        if not finite(r["wind_from_deg"]) or len(r["base_xyz_m"]) != 3 or not all(map(finite, r["base_xyz_m"])):
            raise ValueError("Invalid response wind or base coordinates.")
        if not isinstance(r["load_case"], str) or not isinstance(r["load_history"], str):
            raise ValueError("Invalid recorded load case or loading history.")
        for axis in ("x", "y"):
            data = r["axes"][axis]
            if set(data["checks"]) != CHECKS or any(type(ok) is not bool for ok in data["checks"].values()):
                raise ValueError("Invalid axis verification checks.")
            frequencies = data["frequencies_hz"]["opensees"]
            if len(frequencies) != len(ids) or any(not finite(f) or f <= 0 for f in frequencies):
                raise ValueError("Invalid modal frequencies.")
            if [s["id"] for s in data["stories"]] != ids:
                raise ValueError("The bending planes have different attachment IDs.")
            lower = 0
            for i, s in enumerate(data["stories"]):
                u = s["displacement_m"]["opensees"]
                z = s["z_m"]
                if (not finite(z) or z <= lower or z != stories[i]["z_m"] or len(u) != len(times) or not all(map(finite, u))
                        or not all(map(finite, (s["static_m"]["opensees"], s["force_n"], s["bending_couple_nm"])))):
                    raise ValueError("Invalid attachment elevations, load or displacement values.")
                lower = z
        verified = all(all(r["axes"][a]["checks"].values()) for a in ("x", "y"))
        if r["verified"] is not verified:
            raise ValueError("Verification status differs from the axis checks.")
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError("Incomplete building-response JSON record.") from error
    return r


def signed_peak(series, times):
    i = max(range(len(series)), key=lambda k: abs(series[k]))
    return {"signed": series[i], "time_s": times[i]}


def demand_change(a, b):
    return None if a == 0 else 100 * (abs(b) - abs(a)) / abs(a)


def read_comparison(baseline_raw, candidate_raw):
    records = read_record(baseline_raw), read_record(candidate_raw)
    result = compare_responses(*records, sha256(baseline_raw).hexdigest(), sha256(candidate_raw).hexdigest())
    return result, records


def compare_records(baseline_raw, candidate_raw):
    result, _ = read_comparison(baseline_raw, candidate_raw)
    return result


def compare_responses(a, b, baseline_key, candidate_key):
    differences = [label for k, label in SOURCES.items() if a["sha256"][k] != b["sha256"][k]]
    for k, label in (("load_case", "Load case"), ("wind_from_deg", "Wind bearing"), ("base_xyz_m", "Base coordinates"),
                     ("load_history", "Loading history"), ("time_s", "Sample times"), ("opensees_version", "OpenSees version"),
                     ("openfoam_build", "OpenFOAM build"), ("tolerances", "Verification tolerances")):
        if a[k] != b[k]:
            differences.append(label)
    for k, label in (("ramp_s", "Load ramp"), ("duration_s", "Record duration"), ("coarse_steps", "Coarse step count")):
        if a["model"][k] != b["model"][k]:
            differences.append(label)

    def attachments(record):
        return [(s["id"], s["z_m"], s["force_n"], s["bending_couple_nm"])
                for axis in ("x", "y") for s in record["axes"][axis]["stories"]]

    if attachments(a) != attachments(b):
        differences.append("Attachment layout or applied nodal actions")
    checks = [label for label, record in (("Baseline", a), ("Candidate", b)) if not record["verified"]]
    result = {"schema_version": 1, "kind": "building_response_comparison",
              "baseline_sha256": baseline_key, "candidate_sha256": candidate_key,
              "baseline_sources": a["sha256"], "candidate_sources": b["sha256"],
              "baseline_load_case": a["load_case"], "candidate_load_case": b["load_case"],
              "baseline_wind_from_deg": a["wind_from_deg"], "candidate_wind_from_deg": b["wind_from_deg"],
              "baseline_model": a["model"], "candidate_model": b["model"], "differences": differences,
              "unverified": checks, "comparable": not differences and not checks, "axes": {}}
    if not result["comparable"]:
        return result
    for axis in ("x", "y"):
        left, right = a["axes"][axis], b["axes"][axis]
        rows = []
        for i, (sa, sb) in enumerate(zip(left["stories"], right["stories"], strict=True)):
            row = {"id": sa["id"], "z_m": sa["z_m"], "static_m": {"baseline": sa["static_m"]["opensees"],
                   "candidate": sb["static_m"]["opensees"], "delta": sb["static_m"]["opensees"] - sa["static_m"]["opensees"]}}
            for quantity, unit in (("displacement", "m"), ("drift", "ratio")):
                pa, pb = (signed_peak(story_history(data["stories"], i, quantity, method="opensees"), r["time_s"])
                          for data, r in ((left, a), (right, b)))
                row[f"peak_{quantity}_{unit}"] = {"baseline": pa, "candidate": pb,
                                                 "magnitude_change_pct": demand_change(pa["signed"], pb["signed"])}
            rows.append(row)
        fa, fb = (d["frequencies_hz"]["opensees"][0] for d in (left, right))
        result["axes"][axis] = {"first_mode_hz": {"baseline": fa, "candidate": fb, "delta": fb - fa}, "stories": rows}
    return result
