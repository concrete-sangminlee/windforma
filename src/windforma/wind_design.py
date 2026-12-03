"""Edition-specific velocity pressures, wall strip loads and wall cladding pressures."""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite, log10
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
KDS_CLADDING_INTERNAL = {
    "one_wall_leaky": (1.4, -0.8),
    "opposite_walls_leaky": (0.4, -0.8),
    "adjacent_walls_leaky": (0.4, -0.6),
    "three_walls_or_all_surfaces_leaky": (0.0, -1.2),
    "all_walls_leaky_roof_sealed": (0.0, -0.8),
    "all_surfaces_sealed": (0.0, -0.4),
}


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


def kds_wall_cladding_coefficients(area, corner, low_rise):
    if low_rise:
        lower, positive, field, edge = 1.0, (2.0, 1.4), (-2.2, -1.6), (-2.8, -1.6)
    else:
        lower, positive, field, edge = 2.0, (1.8, 1.2), (-1.8, -1.4), (-3.6, -2.0)
    # Tables 5.8-1 and 5.8-2① have straight segments on a logarithmic area axis.
    fraction = log10(min(max(area, lower), 50.0) / lower) / log10(50.0 / lower)
    return tuple(start + fraction * (end - start) for start, end in (positive, edge if corner else field))


def wall_cladding_loads(data, pressures, factors, roof_height):
    components = data.get("cladding", [])
    if not isinstance(components, list) or len(components) > WALL_LIMIT:
        raise ValueError(f"use up to {WALL_LIMIT} wall cladding components")
    if not components:
        if "cladding_case" in data:
            raise ValueError("cladding_case requires at least one wall cladding component")
        return None
    case = data.get("cladding_case")
    common_case = ("enclosure", "scope_confirmed", "least_horizontal_dimension_m")
    kds = data["standard"] == KDS
    low_rise = roof_height < 20 if kds else True
    if kds:
        check_keys(case, (*common_case, "roof_type", "topographic_speed_factor", "internal_pressure",
                          "internal_positive", "internal_negative", "internal_coefficient_source"), "cladding_case")
    else:
        check_keys(case, (*common_case, "directionality_factor"), "cladding_case")
    if case.get("enclosure") != "enclosed" or case.get("scope_confirmed") is not True:
        raise ValueError("wall cladding requires an enclosed building and scope_confirmed = true")
    width = positive_number(case, "least_horizontal_dimension_m")
    if kds:
        if case.get("roof_type") not in ("flat", "gable"):
            raise ValueError("KDS wall cladding requires roof_type flat or gable")
        terrain = "C" if low_rise and factors["terrain"] != "D" else factors["terrain"]
        cladding_factors = {**data["factors"], "terrain": terrain, "directionality_speed_factor": 1.0,
                            "topographic_speed_factor": required_number(case, "topographic_speed_factor", 1.0)}
        levels, applied = velocity_pressures(data, cladding_factors, [{"height_m": roof_height}])
        qh = levels[0]["velocity_pressure_pa"]
        directionality, minimum = 1.0, 675.0
        minimum_reference = "KDS §5.4(2)"
        width_factor = 0.1 * width
        edge_width = max(min(width_factor, 0.4 * roof_height), 0.04 * width, 1.0) if low_rise else max(width_factor, 1.0)
        table = "KDS Table 5.8-2①" if low_rise else "KDS Table 5.8-1 (walls)"
        equations = ("Eq. (5.4-3)",) if low_rise else ("Eqs. (5.4-1) and (5.4-2)", "Table 5.7-1①")
        internal_pattern = required_text(case, "internal_pressure", 40)
        supplied = ("internal_positive", "internal_negative", "internal_coefficient_source")
        if internal_pattern == "specified":
            internal = (required_number(case, "internal_positive", 0), required_number(case, "internal_negative", upper=0))
            internal_source = required_text(case, "internal_coefficient_source")
        elif internal_pattern in KDS_CLADDING_INTERNAL:
            if any(key in case for key in supplied):
                raise ValueError("use internal_pressure = 'specified' with supplied internal coefficients")
            internal = KDS_CLADDING_INTERNAL[internal_pattern]
            internal_source = "KDS Table 5.8-9"
        else:
            raise ValueError("choose a KDS enclosed internal_pressure pattern")
    else:
        if roof_height > 18.3 or roof_height > width:
            raise ValueError("ASCE low-rise cladding requires mean roof height ≤18.3 m and ≤ least horizontal dimension")
        qh = pressures[roof_height]
        directionality = required_number(case, "directionality_factor", upper=1.0)
        if directionality <= 0:
            raise ValueError("cladding directionality_factor must be in (0, 1]")
        applied = {**factors, "directionality_factor": directionality}
        minimum = 770.0
        minimum_reference = "ASCE/SEI 7-22 §30.2.2"
        edge_width = None
        table = "ASCE/SEI 7-22 Fig. 30.3-1"
        equations = ("Eq. (30.3-1)",)
        internal = (0.18, -0.18)
        internal_pattern = "enclosed"
        internal_source = "ASCE/SEI 7-22 Table 26.13-1"
    if not isfinite(qh):
        raise ValueError("calculated cladding velocity pressure exceeds the numeric range")
    ids = set()
    rows = []
    for component in components:
        common_row = ("id", "height_m", "effective_area_m2")
        fields = ("corner_distance_m",) if kds else (
            "zone", "loaded_area_m2", "external_positive", "external_negative", "external_coefficient_source")
        check_keys(component, (*common_row, *fields), "wall cladding component")
        identifier = required_text(component, "id", 64)
        if identifier in ids:
            raise ValueError("wall cladding component IDs must be unique")
        ids.add(identifier)
        height = required_number(component, "height_m", 0, roof_height)
        effective_area = positive_number(component, "effective_area_m2")
        height_factor = 1.0
        if kds:
            distance = required_number(component, "corner_distance_m", 0)
            corner = distance <= edge_width
            zone = "5" if corner else "4"
            external = kds_wall_cladding_coefficients(effective_area, corner, low_rise)
            loaded_area = effective_area
            external_source = table
            zb, alpha = applied["boundary_layer_start_m"], applied["terrain_alpha"]
            if not low_rise and roof_height > zb:
                height_factor = (max(zb, min(height, 0.8 * roof_height)) / roof_height) ** (2 * alpha)
        else:
            distance = None
            zone = component.get("zone")
            if zone not in ("4", "5"):
                raise ValueError("choose ASCE wall cladding zone '4' or '5'")
            external = (required_number(component, "external_positive", 0),
                        required_number(component, "external_negative", upper=0))
            loaded_area = positive_number(component, "loaded_area_m2")
            external_source = required_text(component, "external_coefficient_source")
        cases = [
            {"external_case": external_sign, "internal_case": internal_sign,
             "net_pressure_pa": directionality * qh * (height_modifier * external_cp - internal_cp)}
            for external_sign, external_cp, height_modifier in (
                ("positive", external[0], height_factor), ("negative", external[1], 1.0))
            for internal_sign, internal_cp in zip(("positive", "negative"), internal)
        ]
        if any(not isfinite(pair["net_pressure_pa"]) for pair in cases):
            raise ValueError("calculated cladding pressure exceeds the numeric range")
        envelope = {}
        for name, pick, floor in (("inward", max, minimum), ("outward", min, -minimum)):
            governing = pick(cases, key=lambda pair: pair["net_pressure_pa"])
            raw = governing["net_pressure_pa"]
            pressure = pick(raw, floor)
            force = pressure * loaded_area
            if not isfinite(force):
                raise ValueError("calculated cladding force exceeds the numeric range")
            envelope[name] = {**governing, "design_pressure_pa": pressure, "signed_force_n": force,
                              "governing": "minimum_pressure" if pressure != raw else "peak_coefficients"}
        rows.append({
            "id": identifier, "zone": zone, "height_m": height, "corner_distance_m": distance,
            "effective_area_m2": effective_area, "loaded_area_m2": loaded_area,
            "external_positive": external[0], "external_negative": external[1],
            "positive_external_height_factor": height_factor, "external_coefficient_source": external_source,
            "coefficient_cases": cases, "envelope": envelope,
        })
    return {
        "method": ("kds_below_20_m" if low_rise else "kds_at_least_20_m") if kds else "asce_low_rise_part_1",
        "enclosure": "enclosed", "scope_confirmed": True,
        "roof_type": case.get("roof_type"),
        "equations": equations, "external_coefficient_reference": table, "internal_coefficient_source": internal_source,
        "internal_pressure": internal_pattern, "internal_positive": internal[0], "internal_negative": internal[1],
        "least_horizontal_dimension_m": width, "edge_width_m": edge_width, "roof_velocity_pressure_pa": qh,
        "factors": applied, "minimum_pressure_pa": minimum, "minimum_pressure_reference": minimum_reference,
        "components": rows,
    }


def calculate_wind_design(data) -> dict:
    check_keys(data, ("schema_version", "standard", "wind_speed_basis", "speed_source", "basic_speed_m_s",
                      "wind_from_deg", "mean_roof_height_m", "factors", "levels", "wall_case", "walls",
                      "cladding_case", "cladding"), "design inputs")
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
    cladding = wall_cladding_loads(data, pressures, factors, roof_height)
    if any(not isfinite(row["velocity_pressure_pa"]) for row in rows) or any(
        not isfinite(row["signed_strip_load_n"]) for row in walls
    ):
        raise ValueError("calculated pressure or force exceeds the numeric range")
    return {
        "schema_version": 1, "kind": "wind_design_conditions", "standard": standard,
        "basis": dict(STANDARDS[standard]), "speed_source": source, "basic_speed_m_s": data["basic_speed_m_s"],
        "wind_from_deg": direction, "mean_roof_height_m": roof_height, "roof_velocity_pressure_pa": pressures[roof_height],
        "factors": factors, "levels": rows, "wall_strip_loads": walls, "wall_cladding": cladding,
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


def wind_design_csv(report, *, wall_loads=False, cladding_loads=False) -> bytes:
    output = StringIO(newline="")
    if cladding_loads:
        cladding = report["wall_cladding"]
        if not cladding:
            raise ValueError("the worksheet has no wall cladding components")
        fields = ("id", "zone", "height_m", "effective_area_m2", "loaded_area_m2", "direction",
                  "external_case", "internal_case", "net_pressure_pa", "design_pressure_pa", "signed_force_n",
                  "governing", "external_coefficient_source")
        rows = ({**component, **envelope, "direction": direction} for component in cladding["components"]
                for direction, envelope in component["envelope"].items())
    elif wall_loads:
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
        for key in ("id", "external_coefficient_source"):
            if key in fields:
                index = fields.index(key)
                if values[index][0] in "=+-@":
                    values[index] = "'" + values[index]
        writer.writerow((report["standard"], report["wind_from_deg"], *values))
    return output.getvalue().encode("utf-8")
