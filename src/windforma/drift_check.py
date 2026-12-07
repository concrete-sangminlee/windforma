"""Evaluate recorded component drift peaks against a project-supplied percent limit."""

from math import isfinite


class DriftLimitError(ValueError):
    pass


def with_drift_check(comparison, limit_pct):
    if limit_pct is None:
        return comparison
    try:
        limit = float(limit_pct)
    except (ValueError, TypeError, OverflowError):
        limit = 0.0
    if not isfinite(limit) or limit <= 0 or isinstance(limit_pct, bool):
        raise DriftLimitError("Enter a finite drift limit greater than zero, in percent.")
    check = {"limit_pct": limit, "status": "not_evaluated", "intervals": [], "models": {}}
    result = {**comparison, "drift_check": check}
    if not comparison["comparable"]:
        return result
    intervals = check["intervals"]
    for axis, data in comparison["axes"].items():
        lower = 0.0
        for story in data["stories"]:
            row = {"axis": axis, "attachment": story["id"], "lower_z_m": lower, "upper_z_m": story["z_m"]}
            for role in ("baseline", "candidate"):
                peak = story["peak_drift_ratio"][role]
                signed = peak["signed"] * 100
                magnitude = abs(signed)
                used = magnitude / limit * 100
                if not isfinite(used):
                    raise DriftLimitError("The drift utilization exceeds the numeric range. Check the limit and drift units.")
                status = "exceeds" if magnitude > limit else "at_limit" if magnitude == limit else "within"
                row[role] = {"signed_peak_pct": signed, "time_s": peak["time_s"], "utilization_pct": used, "status": status}
            intervals.append(row)
            lower = story["z_m"]
    for role in ("baseline", "candidate"):
        governing = max(range(len(intervals)), key=lambda i: abs(intervals[i][role]["signed_peak_pct"]))
        magnitude = abs(intervals[governing][role]["signed_peak_pct"])
        check["models"][role] = {"governing_index": governing,
                                 "tied_count": sum(abs(row[role]["signed_peak_pct"]) == magnitude for row in intervals),
                                 "exceeded_count": sum(row[role]["status"] == "exceeds" for row in intervals)}
    check["status"] = "evaluated"
    return result
