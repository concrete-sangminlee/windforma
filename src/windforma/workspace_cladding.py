from html import escape
import json
from math import isfinite
import re
import tomllib

from .wind_design import KDS, STANDARDS
from .workspace_design import CLADDING_SETUP_PATH as SETUP_PATH, ROOF_SETUP_PATH, calculate_worksheet, design_template


SETUP_TITLE = "Create wall cladding worksheet"
COMPONENT_LIMIT = 12
FIELD_LIMIT = 24 + 8 * COMPONENT_LIMIT
ROOF_TITLE = "Create roof uplift worksheet"
ROW_FIELD = re.compile(r"component\.([0-9]{1,2})\.([a-z_][a-z0-9_]*)")
SITE_FIELDS = (
    ("basic_speed_m_s", "Basic wind speed (m/s)", "number"),
    ("wind_from_deg", "Wind from north (°)", "number"),
    ("mean_roof_height_m", "Mean roof height (m)", "number"),
    ("speed_source", "Wind speed source", "text"),
)
CASE_FIELDS = (("least_horizontal_dimension_m", "Least horizontal dimension (m)", "number"),)
KDS_FACTORS = (
    ("terrain", "Site terrain", ("A", "B", "C", "D")),
    ("importance_class", "Importance class", ("super_tall", "special", "1", "2", "3")),
    ("directionality_speed_factor", "Site reference directionality factor KD", "number"),
    ("topographic_speed_factor", "Site reference topographic speed factor Kzt", "number"),
)
KDS_PRESSURE_FIELDS = (
    ("topographic_speed_factor", "Cladding topographic speed factor Kzt", "number"),
    ("internal_pressure", "Internal pressure pattern", {
        "all_surfaces_sealed": "All surfaces sealed",
        "one_wall_leaky": "One leaky wall",
        "opposite_walls_leaky": "Two opposite leaky walls",
        "adjacent_walls_leaky": "Two adjacent leaky walls",
        "three_walls_or_all_surfaces_leaky": "Three leaky walls or all surfaces leaky",
        "all_walls_leaky_roof_sealed": "All walls leaky with a sealed roof",
        "specified": "Project-supplied coefficients",
    }),
)
KDS_CUSTOM = (
    ("internal_positive", "Positive internal coefficient", "number"),
    ("internal_negative", "Negative internal coefficient", "number"),
    ("internal_coefficient_source", "Internal coefficient source", "text"),
)
KDS_CASE = CASE_FIELDS + (("roof_type", "Roof type", ("flat", "gable")),) + KDS_PRESSURE_FIELDS
ROOF_CASE = (
    ("length_x_m", "Roof length along X (m)", "number"), ("length_y_m", "Roof length along Y (m)", "number"),
    *KDS_PRESSURE_FIELDS,
)
ROOF_ROW = (
    ("id", "Panel ID", "text"), ("x_min_m", "Minimum X (m)", "number"), ("x_max_m", "Maximum X (m)", "number"),
    ("y_min_m", "Minimum Y (m)", "number"), ("y_max_m", "Maximum Y (m)", "number"),
    ("effective_area_m2", "Effective wind area (m²)", "number"),
)
ROOF_EXTERNAL = (
    ("external_negative", "Reviewed exterior suction coefficient", "number"),
    ("external_coefficient_source", "Exterior coefficient source", "text"),
)
ASCE_FACTORS = (
    ("exposure", "Exposure", ("B", "C", "D")),
    ("risk_category", "Risk category", ("I", "II", "III", "IV")),
    ("topographic_factor", "Topographic factor Kzt", "number"),
    ("ground_elevation_factor", "Ground elevation factor Ke", "number"),
)
ASCE_LEVEL = (("kz", "Roof velocity pressure exposure coefficient Kz", "number"),)
ASCE_CASE = CASE_FIELDS + (("directionality_factor", "Cladding directionality factor Kd", "number"),)
ROW_FIELDS = (
    ("id", "Component ID", "text"),
    ("height_m", "Component height (m)", "number"),
    ("effective_area_m2", "Effective wind area (m²)", "number"),
)
KDS_ROW = ROW_FIELDS + (("corner_distance_m", "Distance to nearest corner (m)", "number"),)
ASCE_ROW = ROW_FIELDS + (
    ("zone", "Wall zone", {"4": "4 · Field", "5": "5 · Corner"}),
    ("loaded_area_m2", "Loaded area (m²)", "number"),
    ("external_positive", "Positive exterior coefficient", "number"),
    ("external_negative", "Negative exterior coefficient", "number"),
    ("external_coefficient_source", "Exterior coefficient source", "text"),
)


def component_indices(values: dict) -> tuple[int, ...]:
    indices = set()
    for name in values:
        if name.startswith("component."):
            match = ROW_FIELD.fullmatch(name)
            if match is None or str(int(match[1])) != match[1] or int(match[1]) >= COMPONENT_LIMIT:
                raise ValueError("Invalid wall component field.")
            indices.add(int(match[1]))
    return tuple(sorted(indices))


def field_values(values: dict, prefix: str, fields: tuple) -> dict:
    table = {}
    for key, label, kind in fields:
        value = values.get(prefix + key, "").strip()
        if kind == "number":
            try:
                number = float(value)
            except ValueError:
                raise ValueError(f"Enter a number for {label}.") from None
            if not isfinite(number):
                raise ValueError(f"Enter a finite number for {label}.")
            value = int(value) if value.lstrip("+-").isdecimal() else number
        elif kind != "text" and value not in kind:
            raise ValueError(f"Choose {label}.")
        elif not value:
            raise ValueError(f"Enter {label}.")
        table[key] = value
    return table


def setup_worksheet(standard: str, values: dict, *, roof=False) -> str:
    if values.get("scope_confirmed") != "yes":
        raise ValueError("Confirm the building and wind speed basis meet the selected procedure.")
    kds = standard == KDS
    site = {"schema_version": 1, "standard": standard, "wind_speed_basis": standard,
            **field_values(values, "", SITE_FIELDS)}
    factors = field_values(values, "site.", KDS_FACTORS if kds else ASCE_FACTORS)
    level = {"height_m": site["mean_roof_height_m"]}
    if not kds:
        level.update(field_values(values, "site.", ASCE_LEVEL))
    case = {"enclosure": "enclosed", "scope_confirmed": True,
            **field_values(values, "case.", ROOF_CASE if roof else KDS_CASE if kds else ASCE_CASE)}
    if roof:
        case["roof_type"] = "flat"
    if kds and case["internal_pressure"] == "specified":
        case.update(field_values(values, "case.", KDS_CUSTOM))
    indices = component_indices(values)
    if not indices:
        raise ValueError("Enter at least one component.")
    rows = []
    fields = ROOF_ROW if roof else KDS_ROW if kds else ASCE_ROW
    for index in indices:
        prefix = f"component.{index}."
        row = field_values(values, prefix, fields)
        if roof and any(values.get(prefix + key, "").strip() for key, _, _ in ROOF_EXTERNAL):
            row.update(field_values(values, prefix, ROOF_EXTERNAL))
        rows.append(row)
    case_key, row_key = ("[roof_case]", "[[roof_panels]]") if roof else ("[cladding_case]", "[[cladding]]")
    tables = (("", site), ("[factors]", factors), ("[[levels]]", level), (case_key, case),
              *((row_key, row) for row in rows))
    blocks = []
    for heading, table in tables:
        lines = [heading] if heading else []
        for key, value in table.items():
            literal = json.dumps(value, ensure_ascii=False, allow_nan=False).replace("\x7f", "\\u007f")
            lines.append(f"{key} = {literal}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def worksheet_fields(text: str, *, standard: str | None = None, example=False, roof=False) -> dict:
    report = calculate_worksheet(text)
    if standard is not None and report["standard"] != standard:
        raise ValueError("The worksheet edition changed. Open it in the TOML editor.")
    config = tomllib.loads(text.removeprefix("\ufeff"))
    rows, levels = config.get("roof_panels" if roof else "cladding", []), config["levels"]
    asce_profile_kd = config["standard"] != KDS and "directionality_factor" in config["factors"]
    mixed = bool(report["wall_cladding"]) if roof else bool(report.get("roof_uplift"))
    if not rows or mixed or report["wall_strip_loads"] or len(levels) != 1 or len(rows) > COMPONENT_LIMIT or asce_profile_kd:
        raise ValueError("This worksheet can be edited in the TOML editor.")
    values = {key: str(config[key]) for key, *_ in SITE_FIELDS}
    values.update({f"site.{key}": str(value) for key, value in config["factors"].items()})
    if config["standard"] != KDS:
        values["site.kz"] = str(levels[0]["kz"])
    values.update({f"case.{key}": str(value) for key, value in config["roof_case" if roof else "cladding_case"].items()})
    for index, row in enumerate(rows):
        values.update({f"component.{index}.{key}": str(value) for key, value in row.items()})
    if not example:
        values["scope_confirmed"] = "yes"
    return values


def example_setup(standard: str, *, roof=False) -> dict:
    return worksheet_fields(design_template(standard, cladding=True, roof=roof), example=True, roof=roof)


def field_controls(values: dict, prefix: str, fields: tuple, *, required=True) -> str:
    controls = []
    for key, label, kind in fields:
        name = prefix + key
        value = values.get(name, "")
        needed = " required" if required else ""
        label_style = ""
        if kind == "number":
            control = f'<input type="number" name="{name}" value="{escape(value)}" step="any"{needed}>'
        elif kind == "text":
            if key.endswith("_source"):
                label_style = ' class="cladding-source"'
                control = f'<textarea name="{name}" rows="2" maxlength="280"{needed}>{escape(value)}</textarea>'
            else:
                control = f'<input type="text" name="{name}" value="{escape(value)}" maxlength="64"{needed}>'
        else:
            entries = kind.items() if isinstance(kind, dict) else ((item, item.replace("_", " ").title()) for item in kind)
            options = ['<option value="">Select</option>']
            for option, title in entries:
                selected = " selected" if value == option else ""
                options.append(f'<option value="{escape(option)}"{selected}>{escape(title)}</option>')
            control = f'<select name="{name}"{needed}>{"".join(options)}</select>'
        controls.append(f"<label{label_style}>{label}{control}</label>")
    return f'<div class="setup-fields">{"".join(controls)}</div>'


def render_cladding_setup(standard: str, token: str, values: dict, error: str = "", *, roof=False) -> str:
    kds = standard == KDS
    path = ROOF_SETUP_PATH if roof else SETUP_PATH
    route = f"{path}?standard={standard}"
    scope = ("Regular enclosed flat or gable buildings within KDS §5.4." if kds else
             "Enclosed ASCE Chapter 30 Part 1 buildings with mean roof height at most 18.3 m and at most the least horizontal dimension.")
    if roof:
        scope = ("KDS §5.4 exterior suction on flat rectangular roofs below 20 m. Confirm the regular enclosed building "
                 "meets the vibration and upstream interference conditions in §5.4 and the enclosure and opening limits in §5.8.2.")
    factor_fields = KDS_FACTORS if kds else ASCE_FACTORS + ASCE_LEVEL
    factor_help = ("Use the cladding terrain when evaluating its topographic factor. Below 20 m, KDS uses terrain C for sites in A, B or C."
                   if kds else "Use Kz at the mean roof height. Verify Kd for the cladding procedure.")
    navigation = []
    for key, item in STANDARDS.items():
        if roof and key != KDS:
            continue
        current = ' aria-current="page"' if key == standard else ""
        navigation.append(f'<a href="{path}?standard={key}"{current}>{item["title"]}</a>')
    indices = component_indices(values) or (0,)
    components = []
    for count, index in enumerate(indices, start=1):
        prefix = f"component.{index}."
        fields = field_controls(values, prefix, ROOF_ROW if roof else KDS_ROW if kds else ASCE_ROW)
        if roof:
            opened = " open" if any(values.get(prefix + key) for key, _, _ in ROOF_EXTERNAL) else ""
            fields += (f'<details{opened}><summary>Reviewed exterior coefficient</summary>'
                       f'{field_controls(values, prefix, ROOF_EXTERNAL, required=False)}</details>')
        remove = (f'<button class="secondary" name="remove_component" value="{index}" formnovalidate '
                  f'aria-label="Remove component {count}" formaction="{path}#cladding-components">Remove</button>'
                  if len(indices) > 1 else "")
        components.append(f'<fieldset><legend>Component {count}</legend>{fields}{remove}</fieldset>')
    add = (f'<button class="secondary" name="format" value="add" formnovalidate '
           f'formaction="{path}#cladding-components">Add component</button>'
           if len(indices) < COMPONENT_LIMIT else "")
    checked = " checked" if values.get("scope_confirmed") == "yes" else ""
    custom = ""
    if kds:
        opened = " open" if values.get("case.internal_pressure") == "specified" else ""
        custom = f'''<details{opened}><summary>Project-supplied internal coefficients</summary>
          <p class="path">Complete these fields when the internal pressure pattern uses project-supplied coefficients.</p>
          {field_controls(values, "case.", KDS_CUSTOM, required=False)}</details>'''
    status = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    component_help = ("Measure to the closest component edge from the nearest vertical building corner." if kds else
                      "Select the project zone and signed peak exterior coefficients for the effective wind area.")
    if roof:
        component_help = ("Enter the full rectangular footprint from one roof corner. For field panels with effective area "
                          "between 1 and 20 m², enter the reviewed exterior coefficient and its source.")
    label, view = ("Flat-roof uplift", "roof") if roof else ("Wall cladding", "cladding")
    speed_basis = STANDARDS[standard]["speed_basis"]
    return f'''
      <nav class="case-nav" aria-label="Wind design navigation"><a href="/wind-design?standard={standard}&amp;view={view}">← {label}</a></nav>
      <div class="intro detail-intro"><div><h1>{ROOF_TITLE if roof else SETUP_TITLE}</h1><p class="path">{scope}</p></div></div>
      <nav class="setup-types" aria-label="Design standard">{"".join(navigation)}</nav>
      <p><a href="{route}&amp;example=1">Load example inputs</a></p>
      {status}
      <form class="panel setup cladding-setup" method="post" action="{path}">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="standard" value="{standard}">
        <fieldset><legend>Wind and building</legend>
          <p class="path">{escape(speed_basis)}</p>{field_controls(values, "", SITE_FIELDS)}
          {field_controls(values, "site.", factor_fields)}
          <p class="path">{factor_help}</p>
        </fieldset>
        <fieldset><legend>Cladding procedure</legend>
          {field_controls(values, "case.", ROOF_CASE if roof else KDS_CASE if kds else ASCE_CASE)}{custom}
          <label class="cladding-confirm"><input type="checkbox" name="scope_confirmed" value="yes" required{checked}>
            I verified the enclosure, procedure applicability and wind speed basis.</label>
        </fieldset>
        <section id="cladding-components" aria-labelledby="cladding-components-heading">
          <h2 id="cladding-components-heading">{"Roof panels" if roof else "Wall components"}</h2><p class="path">{component_help}</p>
          {"".join(components)}
          <div class="intro-actions">
            <button class="primary" type="submit" name="format" value="html">{"Calculate roof uplift" if roof else "Calculate cladding pressures"}</button>
            {add}
          </div>
        </section>
      </form>'''
