"""Work out the design spectral accelerations of KDS 41 17 00:2022 from the seismic zone and the site class."""

from math import isfinite


KIND = "kds_site_design_spectrum"
CODE = "KDS 41 17 00:2022"
ZONE_CODE = "KDS 17 10 00:2024"
ZONE_FACTORS_G = {"1": 0.11, "2": 0.07}
RETURN_PERIOD_YEARS = 2400
RISK_FACTOR = 2.0
MAP_FLOOR = 0.8
TABLE_ACCELERATIONS_G = (0.1, 0.2, 0.3)
SHORT_PERIOD_FACTORS = {"s1": (1.12, 1.12, 1.12), "s2": (1.4, 1.4, 1.3), "s3": (1.7, 1.5, 1.3), "s4": (1.6, 1.4, 1.2),
                        "s5": (1.8, 1.3, 1.3)}
ONE_SECOND_FACTORS = {"s1": (0.84, 0.84, 0.84), "s2": (1.5, 1.4, 1.3), "s3": (1.7, 1.6, 1.5), "s4": (2.2, 2.0, 1.8),
                      "s5": (3.0, 2.7, 2.4)}
SITE_SPECIFIC_CLASS = "s6"
SHORT_PERIOD_AMPLIFICATION = 2.5
DESIGN_SHARE = 2 / 3
LONG_PERIOD_S = 5.0
STIFF_DEEP_CLASS, STIFF_DEEP_FACTOR = "s4", 0.8
UNCLEAR_DEPTH_CLASS, UNCLEAR_DEPTH_FACTOR = "s5", 1.1
STIFF_DEEP, UNCLEAR_DEPTH = "stiff_deep_soil", "bedrock_depth_unclear"
SITE_KEYS = ("seismic_zone", "site_class", "map_acceleration_g", STIFF_DEEP, UNCLEAR_DEPTH)
SITE_KEY = "site"
SPECTRUM_KEYS = ("sds_g", "sd1_g", "long_period_s")


def stable(value: float) -> float:
    return float(f"{value:.6g}")


def table_factor(row, acceleration_g: float) -> float:
    if acceleration_g <= TABLE_ACCELERATIONS_G[0]:
        return row[0]
    for index in range(1, len(TABLE_ACCELERATIONS_G)):
        lower, upper = TABLE_ACCELERATIONS_G[index - 1], TABLE_ACCELERATIONS_G[index]
        if acceleration_g <= upper:
            return stable(row[index - 1] + (row[index] - row[index - 1]) * (acceleration_g - lower) / (upper - lower))
    raise ValueError(f"Tables 4.2-1 and 4.2-2 of {CODE} end at an effective ground acceleration of "
                     f"{TABLE_ACCELERATIONS_G[-1]:g} g. A larger value needs a site-specific evaluation: enter SDS and SD1 from it.")


def read_site(values) -> dict:
    if not isinstance(values, dict) or not {"seismic_zone", "site_class"} <= set(values) or not set(values) <= set(SITE_KEYS):
        raise ValueError("Give the site as seismic_zone and site_class, with map_acceleration_g, stiff_deep_soil and "
                         "bedrock_depth_unclear as options")
    zone, site_class = values["seismic_zone"], values["site_class"]
    if zone not in ZONE_FACTORS_G:
        raise ValueError("Choose seismic zone 1 or 2")
    if site_class == SITE_SPECIFIC_CLASS:
        raise ValueError(f"Site class S6 needs a site-specific evaluation and a ground response analysis ({ZONE_CODE} Table 4.2-4). "
                         "Enter SDS and SD1 from that study.")
    if site_class not in SHORT_PERIOD_FACTORS:
        raise ValueError("Choose a site class from s1 to s5")
    mapped = values.get("map_acceleration_g")
    if mapped is not None and (isinstance(mapped, bool) or not isinstance(mapped, (int, float)) or not isfinite(mapped) or mapped <= 0):
        raise ValueError("Enter the effective ground acceleration of the hazard map as a number greater than zero, in g")
    options = {key: values.get(key, False) for key in (STIFF_DEEP, UNCLEAR_DEPTH)}
    if not all(isinstance(option, bool) for option in options.values()):
        raise ValueError("stiff_deep_soil and bedrock_depth_unclear are true or false")
    if options[STIFF_DEEP] and site_class != STIFF_DEEP_CLASS:
        raise ValueError("Only site class S4 has bedrock deeper than 20 m together with a shear wave velocity of 360 m/s or more")
    if options[UNCLEAR_DEPTH] and site_class != UNCLEAR_DEPTH_CLASS:
        raise ValueError("The increase for an unclear bedrock depth applies to site class S5 only")
    return {"seismic_zone": zone, "site_class": site_class, "map_acceleration_g": None if mapped is None else float(mapped), **options}


def site_spectrum(values) -> dict:
    site = read_site(values)
    zone_factor = ZONE_FACTORS_G[site["seismic_zone"]]
    zone_acceleration = stable(zone_factor * RISK_FACTOR)
    floor = stable(MAP_FLOOR * zone_acceleration)
    mapped = site["map_acceleration_g"]
    acceleration = zone_acceleration if mapped is None else max(mapped, floor)
    short_table = table_factor(SHORT_PERIOD_FACTORS[site["site_class"]], acceleration)
    one_second_table = table_factor(ONE_SECOND_FACTORS[site["site_class"]], acceleration)
    short_adjustment = UNCLEAR_DEPTH_FACTOR if site[UNCLEAR_DEPTH] else 1.0
    one_second_adjustment = STIFF_DEEP_FACTOR if site[STIFF_DEEP] else UNCLEAR_DEPTH_FACTOR if site[UNCLEAR_DEPTH] else 1.0
    short_factor = stable(short_table * short_adjustment)
    one_second_factor = stable(one_second_table * one_second_adjustment)
    sds = stable(acceleration * SHORT_PERIOD_AMPLIFICATION * short_factor * DESIGN_SHARE)
    sd1 = stable(acceleration * one_second_factor * DESIGN_SHARE)
    return {
        "schema_version": 1, "kind": KIND, "code": CODE, "zone_code": ZONE_CODE, "site": site,
        "zone_factor_g": zone_factor, "return_period_years": RETURN_PERIOD_YEARS, "risk_factor": RISK_FACTOR,
        "zone_acceleration_g": zone_acceleration, "map_floor_g": floor,
        "map_floor_governs": mapped is not None and mapped < floor, "effective_acceleration_g": acceleration,
        "table_short_period_factor": short_table, "table_one_second_factor": one_second_table,
        "short_period_adjustment": short_adjustment, "one_second_adjustment": one_second_adjustment,
        "short_period_factor": short_factor, "one_second_factor": one_second_factor,
        "sds_g": sds, "sd1_g": sd1, "long_period_s": LONG_PERIOD_S,
        "rising_period_s": stable(0.2 * sd1 / sds), "corner_period_s": stable(sd1 / sds),
    }


def from_site(values):
    if not isinstance(values, dict) or SITE_KEY not in values:
        return values, None
    if any(key in values for key in SPECTRUM_KEYS):
        raise ValueError("Give the design spectrum either as SDS, SD1 and TL or as a site, not as both")
    worked = site_spectrum(values[SITE_KEY])
    rest = {key: value for key, value in values.items() if key != SITE_KEY}
    return {**{key: worked[key] for key in SPECTRUM_KEYS}, **rest}, worked
