"""Render the edition-specific wind design worksheet in the local workspace."""

from hashlib import sha256
from html import escape
from importlib.resources import files
import tomllib

from .workspace_roof import render_roof_report
from .wind_design import ASCE, KDS, STANDARDS, calculate_wind_design


TITLE = "Wind design"
DESIGN_LIMIT = 64 * 1024
CLADDING_SETUP_PATH = "/wind-design/setup"
ROOF_SETUP_PATH = "/wind-design/roof/setup"
TEMPLATES = {KDS: "design-kds.toml", ASCE: "design-asce.toml"}
CLADDING_TEMPLATES = {KDS: "cladding-kds.toml", ASCE: "cladding-asce.toml"}


def design_template(standard: str, *, cladding=False, roof=False) -> str:
    templates = CLADDING_TEMPLATES if cladding else TEMPLATES
    filename = "roof-kds.toml" if roof and standard == KDS else templates[standard]
    return files("windforma").joinpath("workspace_assets", filename).read_text(encoding="utf-8")


def calculate_worksheet(text: str) -> dict:
    raw = text.encode("utf-8")
    if not 0 < len(raw) <= DESIGN_LIMIT:
        raise ValueError("Enter a design worksheet of up to 64 KiB.")
    report = calculate_wind_design(tomllib.loads(text.removeprefix("\ufeff")))
    return {**report, "inputs_sha256": sha256(raw).hexdigest()}


def cladding_design_cell(result: dict) -> str:
    basis = '<small> · Code minimum</small>' if result["governing"] == "minimum_pressure" else ""
    return (f'<td><strong>{result["design_pressure_pa"] / 1000:+.3f}</strong>{basis}</td>'
            f'<td>{result["signed_force_n"] / 1000:+.3f}</td>')


def render_cladding_report(record: dict, kds: bool) -> str:
    factors = record["factors"]
    method = {
        "kds_below_20_m": "KDS below 20 m",
        "kds_at_least_20_m": "KDS 20 m and above",
        "asce_low_rise_part_1": "ASCE low-rise · Chapter 30 Part 1",
    }[record["method"]]
    if kds:
        site = (f'Terrain {factors["terrain"]} for cladding · Kᴅ {factors["directionality_speed_factor"]:g}'
                f' · Kzt {factors["topographic_speed_factor"]:g} · Corner width {record["edge_width_m"]:g} m')
    else:
        site = f'Exposure {factors["exposure"]} · Kd {factors["directionality_factor"]:g} · Supplied zones and peak wall coefficients'
    components = record["components"]
    inward = max(components, key=lambda component: component["envelope"]["inward"]["design_pressure_pa"])
    outward = min(components, key=lambda component: component["envelope"]["outward"]["design_pressure_pa"])
    rows = []
    trace = []
    for component in components:
        identifier = escape(component["id"])
        zone_name = "Corner" if component["zone"] == "5" else "Field"
        rows.append(
            f'<tr><th scope="row">{identifier}</th><td>{zone_name} {component["zone"]}</td>'
            f'<td>{component["effective_area_m2"]:.4g}</td><td>{component["loaded_area_m2"]:.4g}</td>'
            f'{cladding_design_cell(component["envelope"]["inward"])}'
            f'{cladding_design_cell(component["envelope"]["outward"])}</tr>'
        )
        raw_cells = "".join(f'<td>{case["net_pressure_pa"] / 1000:+.3f}</td>' for case in component["coefficient_cases"])
        trace.append(
            f'<tr><th scope="row">{identifier}</th><td>{component["height_m"]:g}</td>'
            f'<td>{component["external_positive"]:+.3f}</td><td>{component["external_negative"]:+.3f}</td>'
            f'<td>{component["positive_external_height_factor"]:.4f}</td>{raw_cells}'
            f'<td>{escape(component["external_coefficient_source"])}</td></tr>'
        )
    return f'''
      <section class="diagnostics" aria-labelledby="wind-cladding-heading">
        <h2 id="wind-cladding-heading">Wall cladding design envelope</h2>
        <p class="path">{method} · {site}</p>
        <dl class="metrics">
          <div><dt>Peak inward pressure</dt>
            <dd>{inward["envelope"]["inward"]["design_pressure_pa"] / 1000:+.3f}<small>kPa</small></dd></div>
          <div><dt>Peak outward pressure</dt>
            <dd>{outward["envelope"]["outward"]["design_pressure_pa"] / 1000:+.3f}<small>kPa</small></dd></div>
          <div><dt>Cladding roof velocity pressure</dt><dd>{record["roof_velocity_pressure_pa"] / 1000:.3f}<small>kPa</small></dd></div>
          <div><dt>Minimum pressure magnitude</dt><dd>{record["minimum_pressure_pa"] / 1000:.3f}<small>kPa</small></dd></div>
        </dl>
        <div class="panel table-scroll" role="region" aria-label="Wall cladding design pressures and forces" tabindex="0">
          <table><thead><tr><th scope="col">Component</th><th scope="col">Zone</th>
            <th scope="col">Effective area (m²)</th><th scope="col">Loaded area (m²)</th>
            <th scope="col">Inward (kPa)</th><th scope="col">Inward (kN)</th>
            <th scope="col">Outward (kPa)</th><th scope="col">Outward (kN)</th></tr></thead>
            <tbody>{"".join(rows)}</tbody></table>
        </div>
        <details class="panel case-inputs cladding-trace">
          <summary>Inspect peak coefficients and raw pressures</summary>
          <p class="path">{escape(" · ".join(record["equations"]))} · {escape(record["external_coefficient_reference"])}.</p>
          <p class="path">Internal coefficients {record["internal_positive"]:+.2f} and {record["internal_negative"]:+.2f}
             · {escape(record["internal_coefficient_source"])}. Raw columns list signed external and internal cases before the code minimum.</p>
          <p class="path">Minimum pressure reference · {escape(record["minimum_pressure_reference"])}.</p>
          <div class="table-scroll" role="region" aria-label="Cladding coefficient and raw pressure trace" tabindex="0">
            <table><thead><tr><th scope="col">Component</th><th scope="col">Height (m)</th>
              <th scope="col">Positive exterior</th><th scope="col">Negative exterior</th><th scope="col">Positive height factor</th>
              <th scope="col">Ext+ / Int+ (kPa)</th><th scope="col">Ext+ / Int− (kPa)</th>
              <th scope="col">Ext− / Int+ (kPa)</th><th scope="col">Ext− / Int− (kPa)</th><th scope="col">Exterior source</th>
              </tr></thead><tbody>{"".join(trace)}</tbody></table>
          </div>
        </details>
        <div class="intro-actions">
          <button class="secondary" type="submit" form="design-input" name="format" value="cladding-csv">Wall cladding CSV</button>
        </div>
      </section>'''


def render_design_report(report: dict) -> str:
    kds = report["standard"] == KDS
    label = "Kzr" if kds else "Kz"
    key = label.lower()
    levels = report["levels"]
    maximum = max(row["velocity_pressure_pa"] for row in levels) or 1
    level_rows = "".join(
        f'<tr><th scope="row">{row["height_m"]:g}</th><td>{row[key]:.4f}</td>'
        f'<td>{row["velocity_pressure_pa"] / 1000:.3f}</td>'
        f'<td><meter aria-hidden="true" min="0" max="{maximum:.12g}" value="{row["velocity_pressure_pa"]:.12g}"></meter></td></tr>'
        for row in levels
    )
    wall_rows = "".join(
        f'<tr><th scope="row">{escape(row["id"])}</th><td>{row["role"].title()}</td>'
        f'<td>{row["load_case"].replace("_", " ").title()}</td>'
        f'<td>{row["external_pressure_reference_height_m"]:g}</td>'
        f'<td>{row["net_pressure_pa"] / 1000:+.3f}</td><td>{row["signed_strip_load_n"] / 1000:+.3f}</td></tr>'
        for row in report["wall_strip_loads"]
    )
    walls = ""
    if wall_rows:
        walls = f'''
        <section class="diagnostics" aria-labelledby="wind-strip-heading">
          <h2 id="wind-strip-heading">Enclosed wall strips</h2>
          <p class="path">Positive pressure acts inward. Keep each internal pressure sign consistent across the building.</p>
          <div class="panel table-scroll" role="region" aria-label="Wall strip pressures and loads" tabindex="0">
            <table><thead><tr><th scope="col">Strip</th><th scope="col">Wall</th><th scope="col">Load case</th>
              <th scope="col">External reference height (m)</th><th scope="col">Net pressure (kPa)</th>
              <th scope="col">Signed strip load (kN)</th></tr></thead>
              <tbody>{wall_rows}</tbody>
            </table>
          </div>
        </section>'''
    shape = report["basis"]
    factors = report["factors"]
    if kds:
        site = f'Terrain {factors["terrain"]} · Importance {factors["importance_class"].replace("_", " ")}'
        formula = "q = ½ρ(V₀ Kᴅ Kzr Kzt Iw)²."
        if wall_rows:
            formula += " Wall-strip pressures use q at the mean roof height."
    else:
        site = f'Exposure {factors["exposure"]} · Risk Category {factors["risk_category"]}'
        formula = "q = 0.613 Kz Kzt Ke V²."
        if wall_rows:
            formula += " Apply Kd to the net wall pressure."
    selected_factors = (("Kᴅ", "directionality_speed_factor"), ("Kzt", "topographic_speed_factor"),
                        ("Iw", "importance_speed_factor")) if kds else (
                        ("Kzt", "topographic_factor"), ("Ke", "ground_elevation_factor"), ("Kd", "directionality_factor"))
    factor_text = " · ".join(f"{name} {factors[key]:g}" for name, key in selected_factors if key in factors)
    downloads = (
        '<button class="secondary" type="submit" form="design-input" name="format" value="wall-csv">Wall strips CSV</button>'
        if wall_rows else ""
    )
    cladding = render_cladding_report(report["wall_cladding"], kds) if report.get("wall_cladding") else ""
    uplift = render_roof_report(report["roof_uplift"]) if report.get("roof_uplift") else ""
    roof_label = "Site roof velocity pressure" if cladding or uplift else "Roof velocity pressure"
    return f'''
      <p class="path">{escape(shape["speed_basis"])}</p>
      {uplift}
      {cladding}
      <dl class="metrics">
        <div><dt>{roof_label}</dt><dd>{report["roof_velocity_pressure_pa"] / 1000:.3f}<small>kPa</small></dd></div>
        <div><dt>Basic wind speed</dt><dd>{report["basic_speed_m_s"]:g}<small>m/s</small></dd></div>
        <div><dt>Mean roof height</dt><dd>{report["mean_roof_height_m"]:g}<small>m</small></dd></div>
        <div><dt>Wind from north</dt><dd>{report["wind_from_deg"]:g}<small>°</small></dd></div>
      </dl>
      <section class="diagnostics" aria-labelledby="wind-profile-heading">
        <h2 id="wind-profile-heading">Velocity pressure by height</h2>
        <p class="path wind-equation">{escape(site)} · {formula}</p>
        <div class="panel table-scroll force-table-compact" role="region" aria-label="Velocity pressure profile" tabindex="0">
          <table><thead><tr><th scope="col">Height (m)</th><th scope="col">{label}</th><th scope="col">q (kPa)</th>
             <th scope="col">Relative pressure</th></tr></thead><tbody>{level_rows}</tbody></table>
        </div>
      </section>
      {walls}
      <section class="diagnostics" aria-labelledby="wind-trace-heading">
        <h2 id="wind-trace-heading">Calculation record</h2>
        <p class="path wind-equation">{escape(report["speed_source"])} · {escape(" · ".join(shape["sections"]))}</p>
        <p class="path">{factor_text} · <a rel="noreferrer" href="{escape(shape["url"])}">Standard reference</a></p>
        <p class="path">Review the site hazard, other wind directions and applicable load combinations for the project.</p>
        <div class="intro-actions">
          <button class="secondary" type="submit" form="design-input" name="format" value="toml">Worksheet TOML</button>
          <button class="secondary" type="submit" form="design-input" name="format" value="json">Calculation JSON</button>
          <button class="secondary" type="submit" form="design-input" name="format" value="profile-csv">Pressure profile CSV</button>
          {downloads}
        </div>
      </section>'''


def render_design(standard: str, text: str, token: str, report=None, error="", *, demo=False, cladding=False,
                  guided=False, roof=False) -> str:
    links = []
    view_query = "&amp;view=cladding" if cladding else ""
    for key, value in STANDARDS.items():
        if roof and key != KDS:
            continue
        current = ' aria-current="page"' if key == standard else ""
        edition_query = "&amp;view=roof" if roof else view_query
        links.append(f'<a href="/wind-design?standard={key}{edition_query}"{current}>{value["title"]}</a>')
    status = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    result = render_design_report(report) if report else ""
    open_attr = "" if report else " open"
    context = "Demonstration worksheet" if demo else (
        "Exterior wall components and cladding" if cladding else "Velocity pressure and enclosed wall strip loads")
    view = "roof" if roof else "cladding" if cladding else "strips"
    if roof and not demo:
        context = "KDS low-rise roof cladding"
    selected = ' aria-current="page"'
    hint = ("Enter component dimensions, effective areas and the applicable peak pressure inputs."
            if cladding else "Enter wind speed, pressure factors and evaluation heights. Add wall strips to calculate signed loads.")
    action = ""
    setup_path = ROOF_SETUP_PATH if roof else CLADDING_SETUP_PATH
    roof_link = ""
    if standard == KDS:
        active = selected if roof else ""
        roof_link = f'<a href="/wind-design?standard={KDS}&amp;view=roof"{active}>Flat-roof uplift</a>'
    if roof:
        hint = "Enter the roof plan dimensions, panel footprints, effective areas and reviewed coefficients."
    if guided:
        action = (f'<button class="secondary" type="submit" form="design-input" formaction="{setup_path}" '
                  'name="format" value="edit">Edit in form</button>')
    elif roof:
        action = f'<a class="primary" href="{ROOF_SETUP_PATH}">Create roof uplift worksheet</a>'
    elif cladding:
        action = (f'<a class="primary" href="{CLADDING_SETUP_PATH}?standard={standard}">'
                  'Create wall cladding worksheet</a>')
    actions = f'<div class="intro-actions design-actions">{action}</div>' if action else ""
    return f'''
      <nav class="case-nav" aria-label="Wind design navigation"><a href="/">← Cases</a></nav>
      <div class="intro detail-intro"><div><p class="path">{context}</p><h1>{TITLE}</h1></div></div>
      <nav class="setup-types" aria-label="Wind design examples">
        <a href="/wind-design?standard={standard}"{selected if view == "strips" else ""}>Wall strips</a>
        <a href="/wind-design?standard={standard}&amp;view=cladding"{selected if cladding else ""}>Wall cladding</a>
        {roof_link}
      </nav>
      <nav class="setup-types" aria-label="Example design standard">{"".join(links)}</nav>
      {actions}
      {status}
      <form class="design-form" id="design-input" action="/wind-design" method="post">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="standard" value="{escape(standard)}">
        <input type="hidden" name="view" value="{view}">
        <details class="panel case-inputs"{open_attr}>
          <summary>Edit design inputs</summary>
          <div class="design-editor">
            <label for="design-toml">Design worksheet (TOML)</label>
            <p class="path" id="design-editor-hint">{hint}</p>
            <textarea name="worksheet" id="design-toml" spellcheck="false" rows="12" maxlength="{DESIGN_LIMIT}"
              aria-describedby="design-editor-hint">{escape(text)}</textarea>
            <button class="primary" type="submit" name="format" value="html">Calculate wind design</button>
          </div>
        </details>
      </form>
      {result}'''
