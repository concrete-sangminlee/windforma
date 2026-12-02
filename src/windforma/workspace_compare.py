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
    taps_query = urlencode({"name": baseline, "candidate": candidate})
    taps_link = (f'<a class="secondary" href="/compare-pressure?{escape(taps_query)}">Compare pressure taps</a>'
                 if mode == "context" else "")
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
      <div class="intro-actions"><a class="secondary" href="/compare-cases?{escape(query)}">Comparison JSON</a>{taps_link}</div>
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


def context_pressure_form(baseline: str, candidate: str, token: str, *, distance: str = "",
                          report: dict | None = None, error: str = "") -> str:
    back = urlencode({"name": baseline, "candidate": candidate, "mode": "context"})
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="/compare-cases?{escape(back)}">← Effect of surroundings</a></nav>
    <div class="intro detail-intro"><div><h1>Compare pressure taps</h1>
      <p class="path">Baseline · {escape(baseline)}<br>Candidate · {escape(candidate)}</p></div></div>
    <form action="/compare-pressure" method="post" enctype="multipart/form-data" class="panel setup">
      <input type="hidden" name="token" value="{escape(token)}">
      <input type="hidden" name="name" value="{escape(baseline)}">
      <input type="hidden" name="candidate" value="{escape(candidate)}">
      {alert}
      <p class="path" id="context-tap-columns">Use one coordinate CSV for both cases, with <code>id,x_m,y_m,z_m</code> in metres
        from the centre of the target building base. Each tap must be within the distance limit in both meshes. Up to 1 MiB.</p>
      <div class="setup-fields">
        <label>Pressure taps CSV<input name="taps" type="file" accept=".csv,text/csv" required aria-describedby="context-tap-columns"></label>
        <label>Maximum distance to wall (m)<input name="distance" type="number" step="any" min="0" required value="{escape(distance)}"></label>
      </div>
      <div class="intro-actions">
        <button class="primary" type="submit" name="format" value="view">Compare tap pressures</button>
        <button class="secondary" type="submit" name="format" value="json">Download tap comparison JSON</button>
      </div>
    </form>
    {context_pressure_results(report) if report is not None else ""}'''


def context_pressure_results(report: dict) -> str:
    samples = report["samples"]
    rows = []
    for sample in samples[:40]:
        distances = " / ".join(f'{sample[key]["wall_distance_m"]:.5g}' for key in ("baseline", "candidate"))
        rows.append(f'<tr><th scope="row">{escape(sample["id"])}</th>{difference_cells(sample["cp"], 1, 5)}'
                    f'<td>{sample["pressure_pa"]["difference"]:+.5g}</td><td>{distances}</td></tr>')
    count = f'{len(samples):,} taps' + (" · showing the first 40" if len(samples) > 40 else "")
    status = "Both cases passed numerical checks" if report["both_screening_passed"] else "Review numerical checks"
    return f'''
    <section class="diagnostics" aria-labelledby="context-tap-output">
      <h2 id="context-tap-output">Matched tap pressures</h2>
      <p class="path">{count} · {status} · Wind from {report["wind_from_deg"]:g}°</p>
      <div class="panel table-scroll" tabindex="0" role="region" aria-label="Matched pressure tap comparison">
        <table><thead><tr><th scope="col">Tap ID</th><th scope="col">Baseline Cp</th><th scope="col">Candidate Cp</th>
          <th scope="col">ΔCp</th><th scope="col">ΔPressure (Pa)</th><th scope="col">Wall distances (m), baseline / candidate</th>
        </tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
      <p class="path">Changes are candidate minus baseline.</p>
    </section>'''
