"""Present matched imported-case comparisons using native solve evidence."""

from html import escape
from urllib.parse import urlencode


MODES = {"loads": "Loads and mesh", "context": "Effect of surroundings"}


def comparison_form(baseline: str, cases: list[str], selected: str, mode: str, back: str,
                    report: dict | None = None, error: str = "") -> str:
    options = "".join(f'<option value="{escape(name)}"{" selected" if name == selected else ""}>{escape(name)}</option>'
                      for name in cases)
    modes = "".join(f'<option value="{key}"{" selected" if key == mode else ""}>{label}</option>'
                    for key, label in MODES.items())
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    controls = f'''
    <form action="/compare-cases" method="get" class="panel setup">
      <input type="hidden" name="name" value="{escape(baseline)}">
      {alert}
      <fieldset><legend>Comparison settings</legend>
        <div class="setup-fields">
          <label>Candidate case<select name="candidate" required><option value="">Select</option>{options}</select></label>
          <label>Comparison type<select name="mode">{modes}</select></label>
        </div>
        <p class="path">To isolate the effect of surroundings, use the same target STL, wind direction, domain, and mesh and solver settings.</p>
      </fieldset>
      <button class="primary" type="submit">Compare results</button>
    </form>''' if cases else '<p class="path">Add a solved STL case to the workspace directory to compare it.</p>'
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← Baseline case</a></nav>
    <div class="intro detail-intro"><div><h1>Compare STL cases</h1><p class="path">Baseline case · {escape(baseline)}</p></div></div>
    {controls}
    {comparison_results(report, baseline, selected, mode) if report is not None else ""}'''


def comparison_results(report: dict, baseline: str, candidate: str, mode: str) -> str:
    values = (
        ("Mesh cells", "mesh_cells", 1, 0, ""),
        ("Mean target-wall y⁺", "building_mean_y_plus", 1, 2, ""),
        ("Along-wind force", "along_wind_force_n", 1000, 3, "kN"),
        ("Overturning moment", "overturning_moment_nm", 1000, 3, "kN·m"),
    )
    rows = []
    for label, key, factor, precision, unit in values:
        change = report["changes"][key]
        if change is None:
            continue
        data = difference_cells(change, factor, precision)
        relative = change["percent_change"]
        shown = f'{relative:+.2f}%' if relative is not None else '—'
        name = f'{label} ({unit})' if unit else label
        rows.append(f'<tr><th scope="row">{name}</th>{data}<td>{shown}</td></tr>')
    states = {"screening_checks_passed": "Numerical checks passed", "review_required": "Review numerical checks"}
    status = report["screening_status"]
    query = urlencode({"name": baseline, "candidate": candidate, "mode": mode, "format": "json"})
    components = component_table(report["component_changes"]) if "component_changes" in report else ""
    return f'''
    <section class="diagnostics" aria-labelledby="comparison-result">
      <h2 id="comparison-result">{MODES[mode]}</h2>
      <p class="path">{escape(baseline)} · {states.get(status["baseline"], "Review status")}<br>
        {escape(candidate)} · {states.get(status["candidate"], "Review status")}</p>
      <div class="panel table-scroll" tabindex="0" role="region" aria-label="STL load and mesh comparison">
        <table><thead><tr><th scope="col">Metric</th><th scope="col">Baseline</th><th scope="col">Candidate</th>
          <th scope="col">Candidate − baseline</th><th scope="col">Change</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
      {components}
      <p><a class="secondary" href="/compare-cases?{escape(query)}">Comparison JSON</a></p>
    </section>'''


def difference_cells(change: dict, factor: float, precision: int) -> str:
    return "".join(f'<td>{change[column] / factor:,.{precision}f}</td>'
                   for column in ("baseline", "candidate", "difference"))


def component_table(components: dict) -> str:
    rows = []
    for quantity, name, units in (("force_n", "force", "kN"), ("base_moment_nm", "Base moment", "kN·m")):
        for key, part in (("xyz", "Total"), ("pressure_xyz", "Pressure"), ("viscous_xyz", "Viscous")):
            for axis in "xyz":
                cells = difference_cells(components[quantity][key][axis], 1000, 3)
                rows.append(f'<tr><th scope="row">{part} {name} {axis.upper()} ({units})</th>{cells}</tr>')
    return f'''
    <details class="case-inputs panel">
      <summary>Target building force and moment components</summary>
      <div class="table-scroll" tabindex="0" role="region" aria-label="Total, pressure and viscous components by axis">
        <table><thead><tr><th scope="col">Component</th><th scope="col">Baseline</th>
          <th scope="col">Candidate</th><th scope="col">Candidate − baseline</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </details>'''
