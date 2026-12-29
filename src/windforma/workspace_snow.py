"""Ask for the snow on the roof and explain how large it is."""

from html import escape
from math import isfinite

from . import snow_load
from .seismic_design import KEY as SEISMIC_KEY
from .load_combinations import KEY as GRAVITY_KEY
from .snow_load import FLAT, FLAT_WITH_RAIN, KEY, LEAST_GROUND_KN_M2, LIGHT_GROUND_KN_M2, SEISMIC_WEIGHT_FROM_KN_M2, SEISMIC_WEIGHT_SHARE


GROUND, EXPOSURE, HEATING, IMPORTANCE = "ground_snow", "snow_exposure", "snow_heating", "snow_importance"
NAMES = (GROUND, EXPOSURE, HEATING, IMPORTANCE)
CHOICES = (
    (EXPOSURE, "Wind on the roof", (("c", "C · wind does not blow the snow off"), ("a", "A · bare on all sides, strong wind"),
                                    ("b", "B · some shelter, strong wind"), ("d", "D · little wind or sheltered"),
                                    ("e", "E · among dense conifers"))),
    (HEATING, "Building below the roof", (("yes", "Heated"), ("no", "Not heated"))),
    (IMPORTANCE, "Importance of the building", (("", "Choose the importance"), ("special", "Special"), ("1", "1"), ("2", "2"), ("3", "3"))),
)


def fields(values: dict, importance: bool = True) -> str:
    selects = []
    for name, label, choices in CHOICES if importance else CHOICES[:-1]:
        chosen = values.get(name, choices[0][0])
        shown = "".join(f'<option value="{key}"{" selected" if key == chosen else ""}>{text}</option>' for key, text in choices)
        selects.append(f'<label>{label}<select name="{name}">{shown}</select></label>')
    return f'''<p class="path"><strong>Snow (optional).</strong> Enter the ground snow load of your town from the map in KDS 41 12 00,
      Figure 4.2-1, at least {LEAST_GROUND_KN_M2:g} kN/m². In mountains and highlands the code asks for 1.5 times the map value. Windforma works out the
      snow on the flat roof and adds the combinations with it. Snow and the roof live load never act together. Needs the live load
      above. Leave the ground snow load empty to skip.</p>
      <div class="setup-fields"><label>Ground snow load (kN/m², optional)<input name="{GROUND}" type="number" step="any" min="{LEAST_GROUND_KN_M2:g}"
        value="{escape(values.get(GROUND, ""))}"></label>{"".join(selects)}</div>'''


def options(values: dict, loads: bool) -> list:
    entered = values.get(GROUND, "").strip()
    if not entered:
        return []
    if not loads:
        raise ValueError("The snow is part of the load combinations: enter the live load of the floors as well, or clear the ground snow load.")
    try:
        ground = float(entered)
    except ValueError as error:
        raise ValueError("The ground snow load must be a number, in kN/m².") from error
    if not isfinite(ground) or ground < LEAST_GROUND_KN_M2:
        raise ValueError(f"The ground snow load must be at least {LEAST_GROUND_KN_M2:g} kN/m² (KDS 41 12 00, 4.2.1 (3)).")
    picked = {}
    for name, label, choices in CHOICES:
        picked[name] = values.get(name, choices[0][0])
        if picked[name] not in [key for key, _ in choices if key]:
            raise ValueError(f"{label}: choose one from the list for the snow load.")
    return ["--ground-snow", str(ground), "--snow-exposure", picked[EXPOSURE], "--importance", picked[IMPORTANCE],
            *(["--unheated"] if picked[HEATING] == "no" else [])]


def seismic_weight_kn_m2(values: dict) -> float:
    given = options(values, True)
    if not given:
        return 0.0
    return snow_load.seismic_weight_kn_m2(snow_load.flat_roof(snow_load.read_inputs({
        "ground_snow_kn_m2": float(values[GROUND]), "exposure": values.get(EXPOSURE, CHOICES[0][2][0][0]),
        "heated": values.get(HEATING, CHOICES[1][2][0][0]) == "yes", "importance": values[IMPORTANCE]})))


def block(report: dict):
    return report.get(GRAVITY_KEY, {}).get("snow_load")


def present(report: dict) -> bool:
    return block(report) is not None


def sentence(report: dict) -> str:
    if not present(report):
        return ""
    found, ground = block(report), report[GRAVITY_KEY]["inputs"][KEY]["ground_snow_kn_m2"]
    text = (f' Snow S is <strong>{found["roof_snow_kn_m2"]:.2f} kN/m²</strong> on the roof, from {ground:g} kN/m² on the ground: '
            f'{found["roof_factor"]:g} × {found["exposure_factor"]:g} × {found["thermal_factor"]:g} × {found["importance_factor"]:g} × {ground:g} = '
            f'{found["flat_roof_kn_m2"]:.2f} kN/m² (Eq. 4.3-1)')
    if found["governed_by"] == FLAT_WITH_RAIN:
        text += f', plus {found["rain_kn_m2"]:g} kN/m² for rain on the snow, because the ground snow is at most {LIGHT_GROUND_KN_M2:g} kN/m² (4.7.1)'
    elif found["governed_by"] != FLAT:
        text += f', raised to the least load of a flat roof, {found["least_kn_m2"]:.2f} kN/m² (4.3.5)'
    text += ". A combination holds either the snow or the roof live load."
    if found["part_of_seismic_weight"] and SEISMIC_KEY in report:
        weight = report[GRAVITY_KEY].get("seismic_weight")
        text += (f' <strong>The snow is above {SEISMIC_WEIGHT_FROM_KN_M2:g} kN/m², so KDS 41 17 00, 7.2.1 counts {SEISMIC_WEIGHT_SHARE * 100:g} % of it, '
                 f'{SEISMIC_WEIGHT_SHARE * found["flat_roof_kn_m2"] * 1000 / 9.80665:.0f} kg/m², as mass of the roof in an earthquake.</strong> '
                 + ("The mass of the roof contains it; the dead load does not." if weight and weight["met"] else
                    "The mass of this model does not contain it: add it to the roof mass and give the permanent masses as well."))
    return text


def left_out(report: dict) -> str:
    return "rain" if present(report) else "snow, rain"


def scope(report: dict) -> str:
    if not present(report):
        return ""
    return (" The snow lies evenly on the whole flat roof, and a second time with half of it removed from every second bay or outside two bays side by "
            "side (KDS 41 12 00, 4.5.4). Snow that drifts against a parapet, a stair tower or a higher building beside it (KDS 41 "
            "12 00, 4.6) and water that ponds on the roof (4.7.2) are not included.")


def fact(report: dict) -> str:
    return f' · S {block(report)["roof_snow_kn_m2"]:.2f} kN/m²' if present(report) else ""
