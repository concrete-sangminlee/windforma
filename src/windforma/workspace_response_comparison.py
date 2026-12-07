"""Show matched model inputs and signed response changes in the workbench."""

from html import escape
from urllib.parse import urlencode

from .building_response import story_history
from .workspace_drift import drift_panel
from .workspace_project_response import response_url
from .workspace_response import QUANTITIES, trace_plot


def comparison_url(name, baseline, candidate, **options):
    return "/compare-building-responses?" + urlencode({"name": name, "baseline": baseline, "candidate": candidate, **options})


def model_input_rows(a, b):
    fields = (("Young’s modulus (GPa)", "youngs_modulus_pa", 1e-9), ("Iₓ (m⁴)", "inertia_about_x_m4", 1),
              ("Iᵧ (m⁴)", "inertia_about_y_m4", 1), ("First-mode damping (%)", "first_mode_damping_ratio", 100),
              ("Ramp (s)", "ramp_s", 1), ("Duration (s)", "duration_s", 1), ("Coarse time steps", "coarse_steps", 1))
    rows = [(label, a[k] * scale, b[k] * scale) for label, k, scale in fields]
    ma, mb = a["mass_kg_by_story"], b["mass_kg_by_story"]
    for name in dict.fromkeys([*ma, *mb]):
        rows.append((f"{name} mass (t)", ma[name] / 1000 if name in ma else None, mb[name] / 1000 if name in mb else None))

    return rows


def cell(value):
    return "—" if value is None else f"{value:.8g}"


def input_table(rows):
    values = "".join(f'<tr><th scope="row">{escape(label)}</th><td>{cell(x)}</td><td>{cell(y)}</td>'
                     f'<td>{"Changed" if x != y else "Same"}</td></tr>' for label, x, y in rows)
    return ('<details class="case-inputs panel"><summary>Model inputs</summary><div class="table-scroll" '
            'tabindex="0" role="region" aria-label="Model inputs"><table><thead><tr><th>Input</th><th>Baseline</th>'
            f'<th>Candidate</th><th>Comparison</th></tr></thead><tbody>{values}</tbody></table></div></details>')


def comparison_selection(report, options):
    if set(options) - {"axis", "quantity", "story"}:
        raise ValueError("Unknown comparison control.")
    axis, quantity = options.get("axis", "y"), options.get("quantity", "displacement")
    if axis not in ("x", "y") or quantity not in QUANTITIES:
        raise ValueError("Choose a response axis and quantity.")
    if not report["comparable"]:
        return axis, quantity, None
    stories = report["axes"][axis]["stories"]
    selected = options.get("story", stories[-1]["id"])
    index = next((i for i, s in enumerate(stories) if s["id"] == selected), None)
    if index is None:
        raise ValueError("Choose an attachment in these records.")
    return axis, quantity, index


def comparison_chart(records, axis, quantity, index):
    a, b = records
    _, unit, scale = QUANTITIES[quantity]
    series = {k: [u * scale for u in story_history(r["axes"][axis]["stories"], index, quantity, method="opensees")]
              for k, r in (("baseline", a), ("candidate", b))}
    args = (a["time_s"], series, unit, a["model"]["ramp_s"])
    return (f'<div class="chart-wide">{trace_plot(*args)}</div>'
            f'<div class="chart-compact">{trace_plot(*args, columns=276)}</div>')


def comparison_view(name, report, records, options, source_changed, *, limit="", error=""):
    base, candidate = report["baseline_sha256"], report["candidate_sha256"]
    axis, quantity, index = comparison_selection(report, options)
    a, b = records

    def link(key):
        return escape(response_url(name, key))

    params = {"drift_limit_pct": limit} if limit else {}
    swap = escape(comparison_url(name, candidate, base, **options, **params))
    offline = escape(comparison_url(name, base, candidate, file="html", **options, **params))
    export = escape(comparison_url(name, base, candidate, file="json", **params))
    body = f'''<nav class="case-nav" aria-label="Case navigation"><a href="/case?{escape(urlencode({"name": name}))}">← {escape(name)}</a></nav>
    <header class="intro"><div><h1>Compare building responses</h1><p>
    <a href="{link(base)}">Baseline {escape(base[:10])}</a> · {a["wind_from_deg"]:g}° &nbsp;
    <a href="{link(candidate)}">Candidate {escape(candidate[:10])}</a> · {b["wind_from_deg"]:g}°</p></div></header>'''
    if not error:
        body += f'''<p class="intro-actions"><a class="primary" href="{offline}">Download offline report</a>
        <a class="secondary" href="{swap}">Swap models</a><a class="secondary" href="#drift-check">Project drift check</a>
        <a class="secondary" href="{export}">Download comparison JSON</a></p>'''

    def hidden_fields(fields):
        return "".join(f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in fields.items())

    identity = {"name": name, "baseline": base, "candidate": candidate}
    clear = escape(comparison_url(name, base, candidate, **options) + "#drift-check")
    clear_link = f'<a href="{clear}">Clear limit</a>' if limit else ""
    error_message = f'<p id="drift-error" role="alert" class="form-error">{escape(error)}</p>' if error else ""
    description = 'aria-invalid="true" aria-describedby="drift-error drift-hint"' if error else 'aria-describedby="drift-hint"'
    form = f'''<p id="drift-hint">Enter your project criterion in percent. For a limit of 1/500, enter 0.2.</p>
    {error_message}<form class="filters" method="get" action="/compare-building-responses#drift-check">
    {hidden_fields({**identity, **options})}<label>Drift limit (%)<input type="text" inputmode="decimal"
    name="drift_limit_pct" value="{escape(limit)}" {description}></label>
    <button type="submit">Check drift</button>{clear_link}</form>'''

    def history_url(row):
        return comparison_url(name, base, candidate, axis=row["axis"], story=row["attachment"], quantity="drift",
                              **params) + "#comparison-history"

    drift = drift_panel(report.get("drift_check"), form=form, history_url=history_url)
    if source_changed:
        body += '<p role="status" class="form-error">The current case summary differs from a saved source. This comparison uses the archived results.</p>'
    inputs = model_input_rows(a["model"], b["model"])
    changes = [f"{escape(label)} {cell(x)} → {cell(y)}" for label, x, y in inputs if x != y]
    change_text = " · ".join(changes[:3])
    if len(changes) > 3:
        change_text += f" · {len(changes) - 3} more in the input table"
    body += f'<p><strong>Model changes</strong> · {change_text or "Identical structural inputs"}</p>'
    models = input_table(inputs)
    if not report["comparable"]:
        reasons = [*report["differences"], *(f"{item} requires verification review" for item in report["unverified"])]
        items = "".join(f"<li>{escape(reason)}</li>" for reason in reasons)
        return body + f'<section class="panel"><h2>Comparison requires review</h2><ul>{items}</ul></section>' + drift + models
    data = report["axes"][axis]
    stories = data["stories"]
    selected = stories[index]["id"]
    label, unit, scale = QUANTITIES[quantity]
    key = "peak_displacement_m" if quantity == "displacement" else "peak_drift_ratio"

    def select(field, title, choices, picked):
        opts = "".join(f'<option value="{escape(k)}"{" selected" if picked == k else ""}>{escape(v)}</option>' for k, v in choices)
        return f'<label><span id="cmp-{field}">{title}</span><select name="{field}" aria-labelledby="cmp-{field}">{opts}</select></label>'

    hidden = hidden_fields({**identity, **params})
    controls = (select("axis", "Axis", (("x", "Global X"), ("y", "Global Y")), axis)
                + select("story", "Attachment", ((s["id"], f'{s["id"]} · {s["z_m"]:g} m') for s in stories), selected)
                + select("quantity", "Quantity", ((k, v[0]) for k, v in QUANTITIES.items()), quantity))
    chart = comparison_chart(records, axis, quantity, index)
    rows = []
    for s in stories:
        peak = s[key]
        change = peak["magnitude_change_pct"]
        pct = "—" if change is None else f"{change:+.2f}%"
        rows.append(f'<tr><th scope="row">{escape(s["id"])}</th><td>{peak["baseline"]["signed"] * scale:+.5g}</td>'
                    f'<td>{peak["baseline"]["time_s"]:.5g}</td><td>{peak["candidate"]["signed"] * scale:+.5g}</td>'
                    f'<td>{peak["candidate"]["time_s"]:.5g}</td><td>{pct}</td></tr>')
    hz = data["first_mode_hz"]
    static = stories[index]["static_m"]
    selected_peak = stories[index][key]
    peak_pct = selected_peak["magnitude_change_pct"]
    change = f' ({peak_pct:+.2f}% in magnitude)' if peak_pct is not None else ""
    return body + f'''<form class="filters" method="get" action="/compare-building-responses">{hidden}{controls}
    <button type="submit">Update comparison</button></form>
    <section id="comparison-history" class="panel bench-panel"><h2>{label} · {escape(selected)} · {axis.upper()}</h2>
    <div class="bench-key"><span>━ Baseline</span><span>┄ Candidate</span></div>{chart}
    <p><strong>Signed peak</strong> {selected_peak["baseline"]["signed"]*scale:+.5g} → {selected_peak["candidate"]["signed"]*scale:+.5g} {unit}{change}.</p>
    <p>First bending frequency {hz["baseline"]:.5g} → {hz["candidate"]:.5g} Hz.
    Static displacement at this attachment {static["baseline"]*1000:+.5g} → {static["candidate"]*1000:+.5g} mm.</p></section>
    {drift}<section class="diagnostics"><h2>Signed peaks by attachment</h2><p>Each peak retains its own time and sign.
    Change compares peak magnitudes against the baseline. A zero baseline has no percentage change.</p>
    <div class="panel table-scroll" tabindex="0" role="region" aria-label="Signed comparison peaks"><table><thead><tr>
    <th>Attachment</th><th>Baseline ({unit})</th><th>Time (s)</th><th>Candidate ({unit})</th><th>Time (s)</th><th>Magnitude change</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div></section>''' + models
