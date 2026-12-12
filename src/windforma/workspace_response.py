"""Inspect a recorded response without loading a structural solver."""

from html import escape
from urllib.parse import parse_qs, urlencode

from . import workspace_project_response as workspace
from .building_response import story_history


QUANTITIES = {"displacement": ("Lateral displacement", "mm", 1000), "drift": ("Node-to-node drift", "%", 100)}


def plot_indices(values, columns=610):
    if len(values) <= 2 * columns:
        return range(len(values))
    selected = {0, len(values) - 1}
    for col in range(columns):
        group = range(col * len(values) // columns, (col + 1) * len(values) // columns)
        selected.add(min(group, key=values.__getitem__))
        selected.add(max(group, key=values.__getitem__))
    return sorted(selected)


def trace_plot(times, series, unit, ramp, *, columns=610):
    lower = min(0., min(min(v) for v in series.values()))
    upper = max(0., max(max(v) for v in series.values()))
    pad = 0.08 * (upper - lower) or 1.
    minimum, maximum = lower - pad, upper + pad
    xs = [65 + columns * t / times[-1] for t in times]

    def y(value):
        return 180 - 150 * (value - minimum) / (maximum - minimum)

    lines = []
    for i in range(5):
        v = minimum + i * (maximum - minimum) / 4
        height = y(v)
        lines.append(f'<path class="bench-grid" d="M65 {height:.2f}h{columns}"/>'
                     f'<text x="57" y="{height+4:.2f}" text-anchor="end">{v:.3g}</text>')
    for i in range(5):
        x = 65 + columns * i / 4
        lines.append(f'<text x="{x:.1f}" y="199" text-anchor="middle">{times[-1]*i/4:g}</text>')
    anchor = 65 + columns * ramp / times[-1]
    lines.append(f'<path class="chart-reference" d="M{anchor:.2f} 25v155" stroke="#947750" stroke-dasharray="4 4"/>'
                 f'<text x="{anchor:.2f}" y="17" text-anchor="middle">Full load</text>')
    def curve(values, style):
        points = " ".join(f"{xs[i]:.2f},{y(values[i]):.2f}" for i in plot_indices(values, columns))
        return f'<polyline points="{points}" fill="none" {style}/>'

    solid = 'class="chart-line-1" stroke="#07585d" stroke-width="2.7"'
    if "baseline" in series:
        lines.append(curve(series["baseline"], solid))
        lines.append(curve(series["candidate"], 'class="chart-line-2" stroke="#9b4717" stroke-width="2.2" stroke-dasharray="7 4"'))
        description = "Solid baseline and dashed candidate OpenSees histories."
    else:
        lines.append(curve(series["analytical"], solid))
        indices = sorted({round(i * (len(times)-1) / 32) for i in range(33)})
        for i in indices:
            lines.append(f'<circle cx="{xs[i]:.2f}" cy="{y(series["opensees"][i]):.2f}" r="3.2" '
                         'class="chart-point-2" fill="white" stroke="#9b4717" stroke-width="1.5"/>')
        description = "Analytical line and OpenSees samples. All time steps are available in the CSV."
    return (f'<svg class="response-chart" viewBox="0 0 {columns + 94} 225" role="img" aria-label="Time history in {unit}. {description}">'
            + "".join(lines) + f'<text x="9" y="17">{unit}</text><text x="{65 + columns / 2:g}" y="222" text-anchor="middle">'
            'Time (s)</text></svg>')


def response_view(report, query_string, *, project=None, source_changed=False):
    query = parse_qs(query_string, max_num_fields=3, keep_blank_values=True)
    if set(query) - {"axis", "story", "quantity"} or any(len(v) != 1 for v in query.values()):
        raise ValueError("Choose one axis, story and response quantity")
    axis = query.get("axis", ["x"])[0]
    quantity = query.get("quantity", ["drift"])[0]
    if axis not in ("x", "y") or quantity not in QUANTITIES:
        raise ValueError("Unknown response axis or quantity")
    data = report["axes"][axis]
    stories = data["stories"]
    selected = query.get("story", [stories[-1]["id"]])[0]
    index = next((i for i, row in enumerate(stories) if row["id"] == selected), None)
    if index is None:
        raise ValueError("Unknown structural attachment node")
    story = stories[index]
    title, unit, scale = QUANTITIES[quantity]
    history = story_history(stories, index, quantity)
    series = {method: [v * scale for v in raw] for method, raw in history.items()}
    peak_index = max(range(len(report["time_s"])), key=lambda i: abs(series["opensees"][i]))
    model = report["model"]

    def options(choices, selection):
        return "".join(f'<option value="{escape(key)}"{" selected" if key == selection else ""}>{escape(label)}</option>'
                       for key, label in choices)

    modes = "".join(f'<tr><th scope="row">{i}</th><td>{a:.5f}</td><td>{b:.5f}</td></tr>'
                    for i, (a, b) in enumerate(zip(data["frequencies_hz"]["analytical"], data["frequencies_hz"]["opensees"], strict=True), 1))
    errors = "".join(f'<tr><th scope="row">{row["step_s"]:g}</th><td>{1000*row["displacement_m"]["max_absolute_error"]:.4g}</td>'
                     f'<td>{100*row["drift_ratio"]["max_absolute_error"]:.4g}</td>'
                     f'<td>{"Pass" if row["drift_ratio"]["passed"] and row["displacement_m"]["passed"] else "Review"}</td></tr>' for row in data["time_step_comparison"].values())
    mark = "Verified" if all(data["checks"].values()) else "Review required"
    overall = "" if report["verified"] else '<p class="form-error">The response exceeds a verification limit. Inspect both bending planes.</p>'
    variant = ""
    hidden = ""
    if project is None:
        back, back_label, action = "/example", "Tower and surroundings", "/example/building-response"
        source = "/download?name=tower&example=1&file="
        urls = {k: source + k for k in (workspace.RECORD, workspace.MODEL, workspace.LOADS)}
        urls[workspace.HISTORY] = "/example/building-response.csv"
        scope = "Stiffness and mass are example assumptions."
    else:
        name, key = project
        back, back_label, action = "/case?" + urlencode({"name": name}), name, "/building-response"
        hidden = (f'<input type="hidden" name="name" value="{escape(name)}">'
                  f'<input type="hidden" name="result" value="{escape(key)}">')
        urls = {k: workspace.response_url(name, key, file=k)
                for k in (workspace.RECORD, workspace.MODEL, workspace.LOADS, workspace.SCHEDULE, workspace.HISTORY)}
        variant = f'<a class="secondary" href="{escape(workspace.response_url(name, key, edit="1"))}">Edit a model copy</a>'
        scope = "Stiffness and mass are the submitted project assumptions."
    labels = {workspace.HISTORY: "Download time histories", workspace.RECORD: "Verification JSON",
              workspace.MODEL: "Model inputs", workspace.LOADS: "Simultaneous loads", workspace.SCHEDULE: "Node schedule"}
    downloads = "".join(f'<a class="secondary" href="{escape(urls[k])}">{label}</a>'
                        for k, label in labels.items() if k in urls)
    warning = ('<p class="form-error" role="alert">The current case summary differs from the one used for this saved response.</p>'
               if source_changed else "")
    return f"""<nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← {escape(back_label)}</a></nav>
    <header class="intro"><div><h1>Building response</h1><p>{escape(report["load_case"])} · Wind from {report["wind_from_deg"]:g}°.
    All pressure loads act together on a fixed-base cantilever. The prescribed ramp lasts {model["ramp_s"]:g} s.</p>{variant}</div></header>{warning}{overall}
    <form class="filters" action="{action}" method="get">{hidden}
    <label><span id="response-axis">Axis</span><select aria-labelledby="response-axis" name="axis">{options((("x","Global X"),("y","Global Y")), axis)}</select></label>
    <label><span id="response-story">Attachment node</span><select aria-labelledby="response-story" name="story">{options(((s["id"], f'{s["id"]} · {s["z_m"]:g} m') for s in stories), selected)}</select></label>
    <label><span id="response-quantity">Quantity</span><select aria-labelledby="response-quantity" name="quantity">{options(((k,v[0]) for k,v in QUANTITIES.items()), quantity)}</select></label>
    <button type="submit">Show response</button></form>
    <section class="panel bench-panel"><h2>{title} · {escape(selected)} · {axis.upper()}</h2>
    <div class="bench-key"><span>━ Analytical</span><span>○ OpenSees</span></div>
    {trace_plot(report["time_s"], series, unit, model["ramp_s"])}
    <p>Peak by absolute value in OpenSees <strong>{series["opensees"][peak_index]:+.5g} {unit}</strong> at
    {report["time_s"][peak_index]:.3f} s. Static node displacement is {1000*story["static_m"]["opensees"]:+.3f} mm.
    Drift uses the separation between this attachment and the one below it.</p></section>
    <section class="diagnostics"><h2>{mark} · {axis.upper()} bending</h2>
    <p>Total lumped mass {sum(model["mass_kg_by_story"].values())/1000:g} tonnes. Bending rigidity {data["rigidity_nm2"]:.3g} N·m².
    First-mode damping {100*model["first_mode_damping_ratio"]:g}%. Highest attachment at {stories[-1]["z_m"]:g} m.</p>
    <div class="response-tables"><table><caption>Modal frequency (Hz)</caption><thead><tr><th>Mode</th><th>Analytical</th><th>OpenSees</th></tr></thead>
    <tbody>{modes}</tbody></table><table><caption>Maximum time-history error over all nodes</caption><thead>
    <tr><th>Step (s)</th><th>Displacement (mm)</th><th>Drift (% points)</th><th>Check</th></tr></thead><tbody>{errors}</tbody></table></div>
    <p>The fine-step verification tests every node against 0.5% of its analytical peak plus an absolute floor.
    {scope} The ramp scales the steady pressure field for this verification.</p>
    <p class="intro-actions">{downloads}</p></section>"""
