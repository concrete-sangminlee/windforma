"""Apply binned reference wind observations to CFD mean-speed ratios."""

from bisect import bisect_right
import csv
from hashlib import sha256
from io import StringIO
import json
from math import fsum, isclose, isfinite
from pathlib import Path
from typing import NamedTuple

from .directional import validate_study_angles


class ClimateBin(NamedTuple):
    angle: float | None
    speed: float
    hours: float


class DirectionBracket(NamedTuple):
    start: float
    end: float
    end_weight: float

    def blend(self, factors: dict) -> float:
        return (1 - self.end_weight) * factors[self.start] + self.end_weight * factors[self.end]


def parse_climate(raw: bytes) -> list[ClimateBin]:
    table = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = {"wind_from_deg", "reference_speed_m_s", "hours"}
    if not table.fieldnames or not columns.issubset(table.fieldnames) or len(set(table.fieldnames)) != len(table.fieldnames):
        raise ValueError("wind climate CSV must contain unique wind_from_deg, reference_speed_m_s and hours columns")
    bins = []
    for row in table:
        try:
            speed, hours = float(row["reference_speed_m_s"]), float(row["hours"])
            angle_text = row["wind_from_deg"].strip()
            angle = float(angle_text) if angle_text else None
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError(f"invalid wind climate record at line {table.line_num}") from error
        if (not isfinite(speed) or speed < 0 or not isfinite(hours) or hours <= 0
                or (angle is None and speed > 0) or (angle is not None and not 0 <= angle < 360)):
            raise ValueError(f"invalid wind climate speed, direction, or hours at line {table.line_num}")
        bins.append(ClimateBin(angle, speed, hours))
    if not bins:
        raise ValueError("wind climate CSV has no bins")
    return bins


def direction_brackets(solved: list[float], used: set[float], maximum_gap_deg: float | None) -> dict:
    if maximum_gap_deg is not None and (not isfinite(maximum_gap_deg) or not 0 < maximum_gap_deg <= 360):
        raise ValueError("maximum climate interpolation gap must be in (0, 360] degrees")
    missing = sorted(used - set(solved))
    brackets = {angle: DirectionBracket(angle, angle, 0.0) for angle in sorted(used & set(solved))}
    if missing and maximum_gap_deg is None:
        raise ValueError(f"wind climate has unsampled positive-speed directions: {missing}")
    if missing and len(solved) < 2:
        raise ValueError("wind climate interpolation requires at least two solved directions")
    solved = sorted(solved)
    for angle in missing:
        index = bisect_right(solved, angle)
        start, end = solved[index - 1], solved[index % len(solved)]
        gap = (end - start) % 360
        if gap > maximum_gap_deg:
            raise ValueError(f"wind climate direction {angle:g} degrees lies in a {gap:g}-degree interval, "
                             f"exceeding the interpolation limit of {maximum_gap_deg:g} degrees")
        brackets[angle] = DirectionBracket(start, end, ((angle - start) % 360) / gap)
    return brackets


def evaluate_stl_wind_climate(envelope: Path, climate: Path, reference_height_m: float,
                              thresholds_m_s: list[float], maximum_gap_deg: float | None = None) -> dict:
    if (not thresholds_m_s or any(not isfinite(value) or value <= 0 for value in thresholds_m_s)
            or len(set(thresholds_m_s)) != len(thresholds_m_s)):
        raise ValueError("wind climate speed thresholds must be distinct, finite, and positive")
    raw = envelope.read_bytes()
    report = json.loads(raw)
    if not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("kind") != "stl_flow_envelope":
        raise ValueError("wind climate evaluation requires a stl-flow-envelope report")
    source_height = report.get("reference_height_m")
    if (not isfinite(reference_height_m) or reference_height_m <= 0
            or type(source_height) not in (float, int) or not isfinite(source_height)
            or not isclose(source_height, reference_height_m, rel_tol=1e-6)):
        raise ValueError("wind climate reference height must match the CFD reference height")
    direction_rows = report.get("directions")
    points = report.get("points")
    if not isinstance(direction_rows, list) or not isinstance(points, list) or not points:
        raise ValueError("flow envelope requires directions and probe points")
    angles = [row.get("wind_from_deg") for row in direction_rows if isinstance(row, dict)]
    if len(angles) != len(direction_rows) or any(type(angle) not in (int, float) for angle in angles):
        raise ValueError("invalid wind angles in flow envelope")
    validate_study_angles(angles)

    climate_bytes = climate.read_bytes()
    bins = parse_climate(climate_bytes)
    brackets = direction_brackets(angles, {item.angle for item in bins if item.speed > 0}, maximum_gap_deg)
    total_hours = fsum(item.hours for item in bins)
    results = []
    point_ids = set()
    for point in points:
        try:
            samples = point["samples"]
            factors = {sample["wind_from_deg"]: sample["speed_ratio"] for sample in samples}
            identifier, coords = point["id"], point["xyz_m"]
        except (TypeError, KeyError) as error:
            raise ValueError("flow envelope contains an incomplete probe point") from error
        if (not isinstance(identifier, str) or not identifier or identifier in point_ids
                or not isinstance(coords, list) or len(coords) != 3
                or any(type(value) not in (float, int) or not isfinite(value) for value in coords)):
            raise ValueError("flow envelope requires distinct point IDs and finite xyz coordinates")
        point_ids.add(identifier)
        if (set(factors) != set(angles) or len(samples) != len(angles)
                or any(type(value) not in (float, int) or not isfinite(value) or value < 0 for value in factors.values())):
            raise ValueError(f"incomplete or invalid mean-speed ratios at {identifier!r}")
        local = [item.speed * brackets[item.angle].blend(factors) if item.speed else 0.0 for item in bins]
        if not all(map(isfinite, local)):
            raise ValueError(f"local wind climate speeds are outside the numeric range at {identifier!r}")
        maximum_bin = max(range(len(bins)), key=local.__getitem__)
        exceedances = []
        for threshold in sorted(thresholds_m_s):
            exceeded = fsum(item.hours for speed, item in zip(local, bins, strict=True) if speed > threshold)
            exceedances.append({"threshold_m_s": threshold, "hours_above_threshold": exceeded,
                                "percent_of_recorded_hours": 100 * (exceeded / total_hours)})
        results.append({
            "id": identifier, "xyz_m": coords,
            "weighted_mean_speed_m_s": fsum(speed * (item.hours / total_hours) for speed, item in zip(local, bins, strict=True)),
            "maximum_bin_mean_speed_m_s": local[maximum_bin], "maximum_bin_wind_from_deg": bins[maximum_bin].angle,
            "exceedances": exceedances,
        })
    screened = sum(row.get("screening_status") == "screening_checks_passed" for row in direction_rows)
    return {
        "schema_version": 1, "kind": "stl_wind_climate_mean_speed", "model": "steady_mean_speed_ratio_scaling",
        "flow_envelope_sha256": sha256(raw).hexdigest(), "climate_sha256": sha256(climate_bytes).hexdigest(),
        "reference_height_m": reference_height_m, "recorded_hours": total_hours, "climate_bins": len(bins),
        "solved_directions": sorted(angles), "screening_pass_count": screened, "points": results,
        "maximum_interpolation_gap_deg": maximum_gap_deg,
        "direction_brackets": [{"wind_from_deg": angle, "start_deg": bracket.start, "end_deg": bracket.end,
                                "end_weight": bracket.end_weight} for angle, bracket in sorted(brackets.items())],
    }
