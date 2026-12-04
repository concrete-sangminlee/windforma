"""Reproduce a joint geometry and wind-direction holdout on native facade pressures."""

import csv
from hashlib import sha256
from io import StringIO
import json
from math import cos, dist, fsum, isfinite, log, radians, sin, sqrt
from pathlib import Path
import re
from statistics import fmean

from .config import Job
from .mesh import FACADES


DATA = Path(__file__).with_name("benchmark_assets") / "pressure-v1"
TARGETS = ("cp_area_weighted", "cp_min", "cp_max")
COLUMNS = ("case_id", "facade", *TARGETS)


def read_split(root=DATA):
    spec = json.loads((root / "split.json").read_bytes())
    cases = spec["cases"]
    ids = [c["id"] for c in cases]
    if (spec.get("schema_version") != 1 or len(set(ids)) != len(ids)
            or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name) for name in ids)):
        raise ValueError("Invalid or duplicate benchmark case IDs")
    seen = set()
    groups = {"train": [set(), set()], "test": [set(), set()]}
    for case in cases:
        shape = spec["geometries"][case["geometry"]]
        dims = (shape["width_m"], shape["depth_m"])
        angle = case["from_deg"]
        if (case["split"] not in groups or any(not isfinite(v) or v <= 0 for v in dims)
                or not isfinite(angle) or not 0 <= angle < 360 or (dims, angle) in seen):
            raise ValueError("Invalid benchmark geometry, direction or split")
        seen.add((dims, angle))
        groups[case["split"]][0].add(tuple(sorted(dims)))
        groups[case["split"]][1].add(angle)
    for train, test in zip(groups["train"], groups["test"], strict=True):
        if not train or not test or not train.isdisjoint(test):
            raise ValueError("Training and test sets must hold out whole geometries and directions")
    return spec


def surface_targets(root, case_id, receipt):
    raw = (root / "faces" / f"{case_id}.csv").read_bytes()
    if sha256(raw).hexdigest() != receipt["faces_sha256"]:
        raise ValueError(f"Native face table differs from the receipt for {case_id}")
    groups = {name: [] for name in FACADES}
    for row in csv.DictReader(StringIO(raw.decode("ascii"))):
        patch = row["facade"]
        a, cp = float(row["area_m2"]), float(row["cp"])
        if patch not in groups or not isfinite(a) or a <= 0 or not isfinite(cp):
            raise ValueError(f"Invalid native face in {case_id}")
        groups[patch].append((a, cp))
    outputs = {}
    for patch, rows in groups.items():
        if not rows:
            raise ValueError(f"Missing {patch} faces in {case_id}")
        areas, values = zip(*rows)
        outputs[patch] = dict(zip(TARGETS, (fsum(a * v for a, v in rows) / fsum(areas), min(values), max(values)), strict=True))
    return outputs


def case_job(spec, case):
    return Job.from_mapping({"building": {"height_m": spec["building_height_m"], **spec["geometries"][case["geometry"]]},
                             "wind": {**spec["wind"], "from_deg": case["from_deg"]}, "solver": spec["solver"]})


def features(spec, case):
    geometry = spec["geometries"][case["geometry"]]
    height = spec["building_height_m"]
    angle = radians(case["from_deg"])
    return (log(geometry["width_m"] / height), log(geometry["depth_m"] / height), sin(angle), cos(angle))


def fit_baseline(spec, root, receipts):
    return [(case["id"], features(spec, case), surface_targets(root, case["id"], receipts[case["id"]]))
            for case in spec["cases"] if case["split"] == "train"]


def predict_case(model, spec, case):
    point = features(spec, case)
    nearest = sorted((dist(point, coords), name, labels) for name, coords, labels in model)[:4]
    if nearest[0][0] == 0:
        return nearest[0][2]
    weights = [1 / d**2 for d, _, _ in nearest]
    denominator = fsum(weights)
    return {patch: {key: fsum(w * row[2][patch][key] for w, row in zip(weights, nearest, strict=True)) / denominator
                    for key in TARGETS} for patch in FACADES}


def read_predictions(path, test_ids):
    outputs = {name: {} for name in test_ids}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"Prediction CSV requires {', '.join(COLUMNS)}")
        for row in reader:
            name, patch = row["case_id"], row["facade"]
            if name not in outputs or patch not in FACADES or patch in outputs[name] or None in row or None in row.values():
                raise ValueError("Unknown, incomplete or duplicate prediction row")
            values = {key: float(row[key]) for key in TARGETS}
            if not all(map(isfinite, values.values())) or not values["cp_min"] <= values["cp_area_weighted"] <= values["cp_max"]:
                raise ValueError("Predictions require finite Cp values with minimum ≤ mean ≤ maximum")
            outputs[name][patch] = values
    if any(set(rows) != set(FACADES) for rows in outputs.values()):
        raise ValueError("Provide all five surfaces for each held-out case")
    return outputs


def prediction_csv(predictions):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for name, surfaces in predictions.items():
        for patch, values in surfaces.items():
            writer.writerow((name, patch, *(values[k] for k in TARGETS)))
    return buffer.getvalue()


def errors(rows):
    scores = {}
    for key in TARGETS:
        diffs = [r["predicted"][key] - r["native"][key] for r in rows]
        scores[key] = {"mae": fmean(map(abs, diffs)), "rmse": sqrt(fmean(d*d for d in diffs)),
                       "bias": fmean(diffs), "max_abs": max(map(abs, diffs))}
    return scores


def native_receipt(root):
    native = json.loads((root / "native.json").read_bytes())
    if native["split_sha256"] != sha256((root / "split.json").read_bytes()).hexdigest():
        raise ValueError("Native benchmark receipt and split differ")
    return native


def baseline_predictions(root=DATA, case_id=None):
    spec = read_split(root)
    receipts = native_receipt(root)["cases"]
    test = [c for c in spec["cases"] if c["split"] == "test" and case_id in (None, c["id"])]
    if not test:
        raise ValueError("Choose a case ID from the frozen test split")
    model = fit_baseline(spec, root, receipts)
    return {c["id"]: predict_case(model, spec, c) for c in test}


def evaluate(root=DATA, predictions=None):
    spec = read_split(root)
    native = native_receipt(root)
    train = [c["id"] for c in spec["cases"] if c["split"] == "train"]
    test = [c for c in spec["cases"] if c["split"] == "test"]
    model = fit_baseline(spec, root, native["cases"])
    constant = {patch: {key: fmean(labels[patch][key] for _, _, labels in model) for key in TARGETS} for patch in FACADES}
    if predictions is None:
        predicted = {c["id"]: predict_case(model, spec, c) for c in test}
    else:
        predicted = read_predictions(predictions, [c["id"] for c in test])
    rows = []
    for case in test:
        name = case["id"]
        labels = surface_targets(root, name, native["cases"][name])
        for patch in FACADES:
            rows.append({"case_id": name, "facade": patch, "native": labels[patch], "predicted": predicted[name][patch]})
    return {"schema_version": 1, "benchmark": spec["name"], "split_sha256": native["split_sha256"],
            "model": "four-neighbor inverse-square distance" if predictions is None else "submitted predictions",
            "train_ids": train, "test_ids": [c["id"] for c in test], "metrics": errors(rows),
            "training_mean_metrics": errors([{**r, "predicted": constant[r["facade"]]} for r in rows]),
            "by_case": {c["id"]: errors([r for r in rows if r["case_id"] == c["id"]]) for c in test},
            "rows": rows}
