"""Edition-specific velocity pressures and enclosed-building wall strip loads."""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite
from pathlib import Path
import tomllib


KDS = "kds-41-12-00-2022"
ASCE = "asce-7-22"
STANDARDS = {
    KDS: {
        "title": "KDS 41 12 00:2022",
        "speed_basis": "10-minute mean at 10 m, terrain C, 500-year basic wind",
        "sections": ("§5.5 and Tables 5.5-2, 5.5-3 and 5.5-5", "§5.2.1 Eq. (5.2-1)"),
        "url": "https://www.kcsc.re.kr/",
    },
    ASCE: {
        "title": "ASCE/SEI 7-22",
        "speed_basis": "3-second gust at 10 m, Exposure C, strength-level mapped wind for the selected risk category",
        "sections": ("Chapter 26, Eq. (26.10-1)", "Chapter 27 directional procedure, enclosed walls"),
        "url": "https://www.asce.org/publications-and-news/asce-7",
    },
}
# Boundary-layer start height, gradient height, exponent, constant below start, power-law coefficient.
KDS_TERRAIN = {
    "A": (20, 550, 0.33, 0.58, 0.22),
    "B": (15, 450, 0.22, 0.81, 0.45),
    "C": (10, 350, 0.15, 1.00, 0.71),
    "D": (5, 250, 0.10, 1.13, 0.98),
}
KDS_IMPORTANCE = {"super_tall": 1.05, "special": 1.0, "1": 1.0, "2": 0.95, "3": 0.90}
WALL_ROLES = ("windward", "leeward", "side")
LEVEL_LIMIT = 200
WALL_LIMIT = 1000


def required_number(mapping, key, lower=None, upper=None) -> float:
    value = mapping.get(key)
    if (type(value) not in (int, float) or not isfinite(value)
            or (lower is not None and value < lower) or (upper is not None and value > upper)):
        raise ValueError(f"invalid {key}")
    return value


def positive_number(mapping, key) -> float:
    value = required_number(mapping, key)
    if value <= 0:
        raise ValueError(f"{key} must be positive")
    return value


def required_text(mapping, key, limit=280) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"enter {key} using 1 to {limit} characters")
    return value.strip()


def check_keys(mapping, keys, table):
    if not isinstance(mapping, dict):
        raise ValueError(f"{table} must be a table")
    extra = mapping.keys() - set(keys)
    if extra:
        raise ValueError(f"unsupported {table} fields: {', '.join(sorted(extra))}")


def velocity_pressures(data, settings, levels):
    speed = positive_number(data, "basic_speed_m_s")
    if data["standard"] == KDS:
        check_keys(settings, ("terrain", "importance_class", "directionality_speed_factor", "topographic_speed_factor"), "factors")
        terrain = required_text(settings, "terrain", 1)
        importance = required_text(settings, "importance_class", 16)
        if terrain not in KDS_TERRAIN or importance not in KDS_IMPORTANCE:
            raise ValueError("choose valid KDS terrain and importance classes")
        kd = required_number(settings, "directionality_speed_factor", 0.85)
        kzt = required_number(settings, "topographic_speed_factor", 1.0)
        iw = KDS_IMPORTANCE[importance]
        zb, zg, alpha, constant, power = KDS_TERRAIN[terrain]
        rows = []
        for level in levels:
            check_keys(level, ("height_m",), "level")
            z = required_number(level, "height_m", 0, zg)
            kzr = constant if z <= zb else power * z**alpha
            velocity = speed * kd * kzr * kzt * iw
            rows.append({"height_m": z, "kzr": kzr, "design_speed_m_s": velocity,
                         "velocity_pressure_pa": 0.5 * 1.225 * velocity**2})
        return rows, {"terrain": terrain, "importance_class": importance,
                      "directionality_speed_factor": kd, "topographic_speed_factor": kzt,
                      "importance_speed_factor": iw, "air_density_kg_m3": 1.225,
                      "boundary_layer_start_m": zb, "gradient_height_m": zg, "terrain_alpha": alpha}
    check_keys(settings, ("exposure", "risk_category", "topographic_factor", "ground_elevation_factor", "directionality_factor"), "factors")
    exposure = required_text(settings, "exposure", 1)
    risk = required_text(settings, "risk_category", 3)
    if exposure not in ("B", "C", "D") or risk not in ("I", "II", "III", "IV"):
        raise ValueError("choose valid ASCE exposure and risk categories")
    kzt = required_number(settings, "topographic_factor", 1.0)
    ke = positive_number(settings, "ground_elevation_factor")
    factors = {"exposure": exposure, "risk_category": risk, "topographic_factor": kzt, "ground_elevation_factor": ke}
    if "directionality_factor" in settings:
        factors["directionality_factor"] = positive_number(settings, "directionality_factor")
        if factors["directionality_factor"] > 1:
            raise ValueError("directionality_factor must be in (0, 1]")
    rows = []
    for level in levels:
        check_keys(level, ("height_m", "kz"), "level")
        z = required_number(level, "height_m", 0)
        kz = positive_number(level, "kz")
        rows.append({"height_m": z, "kz": kz, "velocity_pressure_pa": 0.613 * kz * kzt * ke * speed**2})
    return rows, factors


def wall_strip_loads(data, pressures, factors, roof_height):
    wall_rows = data.get("walls", [])
    if not isinstance(wall_rows, list) or len(wall_rows) > WALL_LIMIT:
        raise ValueError(f"use up to {WALL_LIMIT} wall strips")
    if not wall_rows:
        if "wall_case" in data:
            raise ValueError("wall_case requires at least one wall strip")
        return []
    wall_case = data.get("wall_case")
    check_keys(wall_case, ("enclosure", "gust_effect_factor", "internal_positive", "internal_negative", "coefficient_source"),
               "wall_case")
    if wall_case.get("enclosure") != "enclosed":
        raise ValueError("wall-strip loads require an enclosed building")
    source = required_text(wall_case, "coefficient_source")
    gust = positive_number(wall_case, "gust_effect_factor")
    coefficients = {"positive_internal": required_number(wall_case, "internal_positive", 0),
                    "negative_internal": required_number(wall_case, "internal_negative", upper=0)}
    standard = data["standard"]
    directionality = positive_number(factors, "directionality_factor") if standard == ASCE else 1.0
    qh = pressures[roof_height]
    ids = set()
    rows = []
    for wall in wall_rows:
        check_keys(wall, ("id", "role", "height_m", "tributary_area_m2", "external_cp"), "wall strip")
        identifier = required_text(wall, "id", 64)
        if identifier in ids:
            raise ValueError("wall strip IDs must be unique")
        ids.add(identifier)
        role = wall.get("role")
        if role not in WALL_ROLES:
            raise ValueError("wall role must be windward, leeward or side")
        height = required_number(wall, "height_m", 0, roof_height)
        area = positive_number(wall, "tributary_area_m2")
        cp = required_number(wall, "external_cp")
        external_height = height if standard == ASCE and role == "windward" else roof_height
        if external_height not in pressures:
            raise ValueError(f"add a velocity pressure level at {external_height:g} m for {identifier}")
        external = gust * pressures[external_height] * cp
        for name, internal_cp in coefficients.items():
            internal = qh * internal_cp * (gust if standard == KDS else 1.0)
            net = directionality * (external - internal)
            rows.append({
                "id": identifier, "role": role, "assessment_height_m": height,
                "external_pressure_reference_height_m": external_height, "internal_pressure_reference_height_m": roof_height,
                "external_cp": cp, "internal_coefficient": internal_cp, "gust_effect_factor": gust,
                "tributary_area_m2": area, "load_case": name, "coefficient_source": source,
                "external_pressure_pa": directionality * external, "internal_pressure_pa": directionality * internal,
                "net_pressure_pa": net, "signed_strip_load_n": net * area,
            })
    return rows


def calculate_wind_design(data) -> dict:
    check_keys(data, ("schema_version", "standard", "wind_speed_basis", "speed_source", "basic_speed_m_s",
                      "wind_from_deg", "mean_roof_height_m", "factors", "levels", "wall_case", "walls"), "design inputs")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("use wind design input schema version 1")
    standard = required_text(data, "standard", 24)
    if standard not in STANDARDS:
        raise ValueError("choose KDS 41 12 00:2022 or ASCE/SEI 7-22")
    if data.get("wind_speed_basis") != standard:
        raise ValueError("confirm the basic wind speed basis for the selected edition")
    source = required_text(data, "speed_source")
    direction = required_number(data, "wind_from_deg", 0)
    if direction >= 360:
        raise ValueError("wind_from_deg must be in [0, 360)")
    roof_height = positive_number(data, "mean_roof_height_m")
    levels = data.get("levels")
    if not isinstance(levels, list) or not 1 <= len(levels) <= LEVEL_LIMIT:
        raise ValueError(f"define 1 to {LEVEL_LIMIT} evaluation levels")
    rows, factors = velocity_pressures(data, data.get("factors"), levels)
    rows.sort(key=lambda row: row["height_m"])
    pressures = {row["height_m"]: row["velocity_pressure_pa"] for row in rows}
    if len(pressures) != len(rows) or roof_height not in pressures:
        raise ValueError("evaluation heights must be unique and include the mean roof height")
    walls = wall_strip_loads(data, pressures, factors, roof_height)
    if any(not isfinite(row["velocity_pressure_pa"]) for row in rows) or any(
        not isfinite(row["signed_strip_load_n"]) for row in walls
    ):
        raise ValueError("calculated pressure or force exceeds the numeric range")
    return {
        "schema_version": 1, "kind": "wind_design_conditions", "standard": standard,
        "basis": dict(STANDARDS[standard]), "speed_source": source, "basic_speed_m_s": data["basic_speed_m_s"],
        "wind_from_deg": direction, "mean_roof_height_m": roof_height, "roof_velocity_pressure_pa": pressures[roof_height],
        "factors": factors, "levels": rows, "wall_strip_loads": walls,
        "pressure_sign": "positive_inward",
        "wall_case_basis": "strength_level_enclosed_directional_wall_strips" if walls else None,
        "review_scope": ["site hazard selection", "terrain and topography applicability", "coefficient provenance",
                         "minimum loads", "other wind directions and load cases", "load combinations"],
    }


def read_wind_design(path: Path) -> dict:
    raw = path.read_bytes()
    report = calculate_wind_design(tomllib.loads(raw.decode("utf-8-sig")))
    report["inputs_sha256"] = sha256(raw).hexdigest()
    return report


def wind_design_csv(report, *, wall_loads=False) -> bytes:
    output = StringIO(newline="")
    if wall_loads:
        fields = ("id", "role", "assessment_height_m", "load_case", "tributary_area_m2", "net_pressure_pa", "signed_strip_load_n")
        rows = report["wall_strip_loads"]
        if not rows:
            raise ValueError("the worksheet has no wall strips")
    else:
        factor = "kzr" if report["standard"] == KDS else "kz"
        fields = ("height_m", factor, "velocity_pressure_pa")
        rows = report["levels"]
    writer = csv.writer(output)
    writer.writerow(("standard", "wind_from_deg", *fields))
    for row in rows:
        values = [row[key] for key in fields]
        if wall_loads and values[0][0] in "=+-@":
            values[0] = "'" + values[0]
        writer.writerow((report["standard"], report["wind_from_deg"], *values))
    return output.getvalue().encode("utf-8")
