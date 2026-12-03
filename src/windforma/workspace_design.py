"""Render the edition-specific wind design worksheet in the local workspace."""

from hashlib import sha256
from html import escape
from importlib.resources import files
import tomllib

from .wind_design import ASCE, KDS, STANDARDS, calculate_wind_design


TITLE = "Wind design"
DESIGN_LIMIT = 64 * 1024
TEMPLATES = {KDS: "design-kds.toml", ASCE: "design-asce.toml"}


def design_template(standard: str) -> str:
    return files("windforma").joinpath("workspace_assets", TEMPLATES[standard]).read_text(encoding="utf-8")


def calculate_worksheet(text: str) -> dict:
    raw = text.encode("utf-8")
    if not 0 < len(raw) <= DESIGN_LIMIT:
        raise ValueError("Enter a design worksheet of up to 64 KiB.")
    report = calculate_wind_design(tomllib.loads(text.removeprefix("\ufeff")))
    return {**report, "inputs_sha256": sha256(raw).hexdigest()}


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
        formula = "q = ½ρ(V₀ Kᴅ Kzr Kzt Iw)². Wall-strip pressures use q at the mean roof height."
    else:
        site = f'Exposure {factors["exposure"]} · Risk Category {factors["risk_category"]}'
        formula = "q = 0.613 Kz Kzt Ke V². Apply Kd to the net wall pressure."
    selected_factors = (("Kᴅ", "directionality_speed_factor"), ("Kzt", "topographic_speed_factor"),
                        ("Iw", "importance_speed_factor")) if kds else (
                        ("Kzt", "topographic_factor"), ("Ke", "ground_elevation_factor"), ("Kd", "directionality_factor"))
    factor_text = " · ".join(f"{name} {factors[key]:g}" for name, key in selected_factors if key in factors)
    downloads = (
        '<button class="secondary" type="submit" form="design-input" name="format" value="wall-csv">Wall strips CSV</button>'
        if wall_rows else ""
    )
    return f'''
      <p class="path">{escape(shape["speed_basis"])}</p>
      <dl class="metrics">
        <div><dt>Roof velocity pressure</dt><dd>{report["roof_velocity_pressure_pa"] / 1000:.3f}<small>kPa</small></dd></div>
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
        <p class="path">The record covers the supplied direction, levels and wall strips. Site hazard, minimum loads and load combinations require project review.</p>
        <div class="intro-actions">
          <button class="secondary" type="submit" form="design-input" name="format" value="json">Calculation JSON</button>
          <button class="secondary" type="submit" form="design-input" name="format" value="profile-csv">Pressure profile CSV</button>
          {downloads}
        </div>
      </section>'''


def render_design(standard: str, text: str, token: str, report=None, error="", *, demo=False) -> str:
    links = []
    for key, value in STANDARDS.items():
        current = ' aria-current="page"' if key == standard else ""
        links.append(f'<a href="/wind-design?standard={key}"{current}>{value["title"]}</a>')
    status = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    result = render_design_report(report) if report else ""
    open_attr = "" if report else " open"
    context = "Demonstration worksheet" if demo else "Velocity pressure and enclosed wall strip loads"
    return f'''
      <nav class="case-nav" aria-label="Wind design navigation"><a href="/">← Cases</a></nav>
      <div class="intro detail-intro"><div><p class="path">{context}</p><h1>{TITLE}</h1></div></div>
      <nav class="setup-types" aria-label="Example design standard">{"".join(links)}</nav>
      {status}
      <form class="design-form" id="design-input" action="/wind-design" method="post">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="standard" value="{escape(standard)}">
        <details class="panel case-inputs"{open_attr}>
          <summary>Edit design inputs</summary>
          <div class="design-editor">
            <label for="design-toml">Design worksheet (TOML)</label>
            <p class="path" id="design-editor-hint">Enter the site wind speed, pressure factors and evaluation heights. Include a wall case and strips to calculate signed loads.</p>
            <textarea name="worksheet" id="design-toml" spellcheck="false" rows="12" maxlength="{DESIGN_LIMIT}"
              aria-describedby="design-editor-hint">{escape(text)}</textarea>
            <button class="primary" type="submit" name="format" value="html">Calculate wind design</button>
          </div>
        </details>
      </form>
      {result}'''
