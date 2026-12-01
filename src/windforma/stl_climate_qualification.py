"""Check a site wind-climate report against explicit point-specific limits."""

from hashlib import sha256
import json
from pathlib import Path
import tomllib

from .stl_qualification import assessment, check_number


def read_limits(raw: bytes) -> dict:
    document = tomllib.loads(raw.decode("utf-8"))
    if document.keys() != {"limits"} or not isinstance(document["limits"], list) or not document["limits"]:
        raise ValueError("wind climate criteria require at least one [[limits]] entry")
    limits = {}
    for row in document["limits"]:
        if not isinstance(row, dict) or row.keys() != {"id", "threshold_m_s", "max_exceedance_percent"}:
            raise ValueError("each wind climate limit needs id, threshold_m_s, and max_exceedance_percent")
        identifier = row["id"]
        threshold = check_number("limits.threshold_m_s", row["threshold_m_s"])
        percent = check_number("limits.max_exceedance_percent", row["max_exceedance_percent"], 100)
        if not isinstance(identifier, str) or not identifier.strip() or threshold == 0:
            raise ValueError("each wind climate limit needs a point ID and a positive speed threshold")
        key = (identifier, threshold)
        if key in limits:
            raise ValueError(f"duplicate wind climate limit for {identifier!r} at {threshold:g} m/s")
        limits[key] = percent
    return limits


def qualify_stl_wind_climate(report_path: Path, criteria: Path) -> dict:
    raw = report_path.read_bytes()
    report = json.loads(raw)
    if (not isinstance(report, dict) or report.get("schema_version") != 1
            or report.get("kind") != "stl_wind_climate_mean_speed"):
        raise ValueError("wind climate qualification requires an stl-wind-climate report")
    criteria_bytes = criteria.read_bytes()
    limits = read_limits(criteria_bytes)
    hours = check_number("recorded_hours", report.get("recorded_hours"))
    if hours == 0:
        raise ValueError("wind climate report requires positive recorded hours")
    measured = {}
    try:
        for point in report["points"]:
            for row in point["exceedances"]:
                key = (point["id"], row["threshold_m_s"])
                if key in measured:
                    raise ValueError("wind climate report contains duplicate exceedance results")
                measured[key] = check_number("percent_of_recorded_hours", row["percent_of_recorded_hours"], 100)
    except (TypeError, KeyError) as error:
        raise ValueError("wind climate report contains incomplete exceedance results") from error

    checks = []
    for (identifier, threshold), maximum in limits.items():
        actual = measured.get((identifier, threshold))
        check = assessment("percent_of_recorded_hours", actual, "<=", maximum)
        checks.append({"id": identifier, "threshold_m_s": threshold, **check,
                       "evidence_status": "missing_probe_or_threshold" if actual is None else "available"})
    return {
        "schema_version": 1, "kind": "stl_wind_climate_qualification",
        "wind_climate_sha256": sha256(raw).hexdigest(), "criteria_sha256": sha256(criteria_bytes).hexdigest(),
        "recorded_hours": hours,
        "checks": checks, "passed": all(check["passed"] for check in checks),
    }
