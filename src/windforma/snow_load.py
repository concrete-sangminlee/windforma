"""Snow load on a flat roof by KDS 41 12 00, 4."""

from math import isfinite


KEY = "snow"
CODE = "KDS 41 12 00"
INPUTS = ("ground_snow_kn_m2", "exposure", "heated", "importance")
ROOF_FACTOR = 0.7
EXPOSURES = {"a": 0.8, "b": 0.9, "c": 1.0, "d": 1.1, "e": 1.2}
THERMAL = {True: 1.0, False: 1.2}
IMPORTANCES = {"special": 1.2, "1": 1.1, "2": 1.0, "3": 0.8}
LEAST_GROUND_KN_M2 = 0.5
LIGHT_GROUND_KN_M2 = 1.0
LEAST_ROOF_KN_M2 = 1.0
RAIN_KN_M2 = 0.25
SEISMIC_WEIGHT_FROM_KN_M2, SEISMIC_WEIGHT_SHARE = 1.5, 0.2
FLAT, FLAT_WITH_RAIN, LEAST = "flat_roof_snow", "flat_roof_snow_with_rain", "least_flat_roof_snow"


def read_inputs(values) -> dict:
    if not isinstance(values, dict) or set(values) != set(INPUTS):
        raise ValueError("The snow load needs the ground snow load, the exposure of the roof, whether the building is heated and "
                         "its importance")
    ground = values["ground_snow_kn_m2"]
    if type(ground) not in (int, float) or not isfinite(ground) or ground < LEAST_GROUND_KN_M2:
        raise ValueError(f"The ground snow load must be at least {LEAST_GROUND_KN_M2:g} kN/m² (KDS 41 12 00, 4.2.1 (3))")
    if values["exposure"] not in EXPOSURES:
        raise ValueError(f"Choose the exposure of the roof from: {', '.join(EXPOSURES)}")
    if type(values["heated"]) is not bool:
        raise ValueError("State whether the building is heated as true or false")
    if values["importance"] not in IMPORTANCES:
        raise ValueError(f"Choose the importance of the building from: {', '.join(IMPORTANCES)}")
    return {**values, "ground_snow_kn_m2": float(ground)}


def flat_roof(inputs: dict) -> dict:
    ground, importance = inputs["ground_snow_kn_m2"], IMPORTANCES[inputs["importance"]]
    exposure, thermal = EXPOSURES[inputs["exposure"]], THERMAL[inputs["heated"]]
    light = ground <= LIGHT_GROUND_KN_M2
    flat, rain = ROOF_FACTOR * exposure * thermal * importance * ground, RAIN_KN_M2 if light else 0.0
    least = max(importance * ground, LEAST_ROOF_KN_M2) if light else LEAST_ROOF_KN_M2 * importance
    load = max(flat + rain, least)
    return {"code": CODE, "roof_factor": ROOF_FACTOR, "exposure_factor": exposure, "thermal_factor": thermal,
            "importance_factor": importance, "flat_roof_kn_m2": flat, "rain_kn_m2": rain, "least_kn_m2": least,
            "roof_snow_kn_m2": load, "governed_by": LEAST if load > flat + rain else FLAT_WITH_RAIN if light else FLAT,
            "part_of_seismic_weight": flat > SEISMIC_WEIGHT_FROM_KN_M2}


def seismic_weight_kn_m2(found: dict) -> float:
    return SEISMIC_WEIGHT_SHARE * found["flat_roof_kn_m2"] if found["part_of_seismic_weight"] else 0.0
