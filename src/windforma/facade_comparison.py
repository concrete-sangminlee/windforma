"""Combine area-mean reports for the same conditions and observation evidence."""

from hashlib import sha256
from math import isclose, isfinite

from .facade_stl_benchmark import INLET_CP_DEFINITION
from .mesh import FACADES
from .observation_stats import DATASET_KINDS, error_statistics
from .stl_observations import CP_DEFINITION


COMPARISON_FILE = "facade-validation.json"
MAX_MODELS = 12
MAX_REPORT_SIZE = 1024 * 1024


def number(value) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("facade validation requires finite numbers")
    return value


def digest(value: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(digit not in "0123456789abcdef" for digit in value):
        raise ValueError("facade reports must contain valid SHA-256 fingerprints")
    return value


def matching_conditions(first: dict, other: dict) -> bool:
    tolerance = {"rel_tol": 1e-6, "abs_tol": 1e-9}
    for key in ("reference_speed_m_s", "reference_height_m"):
        if not isclose(number(first[key]), number(other[key]), **tolerance):
            return False
    for key in ("width_m", "depth_m", "height_m"):
        if not isclose(number(first["building"][key]), number(other["building"][key]), **tolerance):
            return False
    angles = [number(conditions["wind_from_deg"]) for conditions in (first, other)]
    return all(0 <= angle < 360 for angle in angles) and abs((angles[0] - angles[1] + 180) % 360 - 180) <= 1e-6


def source_record(report: dict) -> dict:
    values = {
        "citation": report["observation_source"], "dataset_kind": report["observation_dataset_kind"],
        "sha256": digest(report["observations_sha256"]),
        "averaging": report["observation_averaging"], "cp_definition": report["cp_definition"],
    }
    if (not isinstance(values["citation"], str) or not values["citation"].strip()
            or values["dataset_kind"] not in DATASET_KINDS
            or values["averaging"] != "reported_area_mean_per_facade" or values["cp_definition"] not in (CP_DEFINITION, INLET_CP_DEFINITION)):
        raise ValueError("provide a named area-mean dataset with a supported pressure reference")
    return values


def report_values(report: dict) -> dict:
    if report.get("schema_version") != 1 or report.get("kind") != "steady_rans_facade_mean_benchmark":
        raise ValueError("each input must be from benchmark-facade-means")
    rows = {}
    for row in report["facades"]:
        facade = row["facade"]
        if facade not in FACADES or facade in rows:
            raise ValueError("benchmark facades must be known and distinct")
        rows[facade] = (number(row["observed_area_mean_cp"]), number(row["modeled_area_mean_cp"]))
    if not rows:
        raise ValueError("each benchmark must contain at least one facade")
    return rows


def assemble_facade_comparison(reports: list[tuple[str, dict, bytes]]) -> dict:
    if not 1 <= len(reports) <= MAX_MODELS:
        raise ValueError(f"compare between 1 and {MAX_MODELS} facade benchmark reports")
    first = reports[0][1]
    source = source_record(first)
    conditions = first["conditions"]
    initial = report_values(first)
    observations = {key: initial[key][0] for key in FACADES if key in initial}
    models = []
    labels = set()
    for label, report, raw in reports:
        if not label.strip() or len(label) > 72 or label.casefold() in labels:
            raise ValueError("model labels must be distinct and use 1 to 72 characters")
        labels.add(label.casefold())
        if source_record(report) != source or not matching_conditions(conditions, report["conditions"]):
            raise ValueError(f"{label} has different observation provenance or experimental conditions")
        rows = report_values(report)
        if {key: values[0] for key, values in rows.items()} != observations:
            raise ValueError(f"{label} has different facade coverage or observed values")
        values = {key: rows[key][1] for key in observations}
        errors = [number(values[key] - value) for key, value in observations.items()]
        bias, mae, rmse = error_statistics(errors)
        models.append({
            "label": label, "modeled_area_mean_cp": values,
            "metrics": {"bias_cp": bias, "mae_cp": mae, "rmse_cp": rmse,
                        "max_absolute_error_cp": max(map(abs, errors))},
            "screening_status": report.get("screening_status"), "model": report.get("model", {}),
            "report_sha256": sha256(raw).hexdigest(),
            "solver_summary_sha256": digest(report["solver_summary_sha256"]),
            "inputs_sha256": digest(report["inputs_sha256"]),
        })
    return {
        "schema_version": 1, "kind": "facade_mean_validation_comparison",
        "observation": source, "conditions": conditions,
        "observed_area_mean_cp": observations, "models": models,
    }
