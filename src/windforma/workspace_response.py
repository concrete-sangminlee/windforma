"""Inspect a saved tower response without loading a solver."""

from html import escape
from urllib.parse import parse_qs

from .building_response import story_history


QUANTITIES = {"displacement": ("Lateral displacement", "mm", 1000), "drift": ("Node-to-node drift", "%", 100)}


def trace_plot(times, series, unit, ramp):
    lower = min(0., min(min(v) for v in series.values()))
    upper = max(0., max(max(v) for v in series.values()))
    pad = 0.08 * (upper - lower) or 1.
    minimum, maximum = lower - pad, upper + pad
    xs = [65 + 610 * t / times[-1] for t in times]

    def y(value):
        return 180 - 150 * (value - minimum) / (maximum - minimum)

    lines = []
    for i in range(5):
        v = minimum + i * (maximum - minimum) / 4
        height = y(v)
        lines.append(f'<path class="bench-grid" d="M65 {height:.2f}h610"/>'
                     f'<text x="57" y="{height+4:.2f}" text-anchor="end">{v:.3g}</text>')
    for i in range(5):
        x = 65 + 610 * i / 4
        lines.append(f'<text x="{x:.1f}" y="199" text-anchor="middle">{times[-1]*i/4:g}</text>')
    anchor = 65 + 610 * ramp / times[-1]
    lines.append(f'<path d="M{anchor:.2f} 25v155" stroke="#947750" stroke-dasharray="4 4"/>'
                 f'<text x="{anchor:.2f}" y="17" text-anchor="middle">Full load</text>')
    points = " ".join(f"{x:.2f},{y(v):.2f}" for x, v in zip(xs, series["analytical"], strict=True))
    lines.append(f'<polyline points="{points}" fill="none" stroke="#07585d" stroke-width="2.7"/>')
    indices = sorted({round(i * (len(times)-1) / 32) for i in range(33)})
    for i in indices:
        lines.append(f'<circle cx="{xs[i]:.2f}" cy="{y(series["opensees"][i]):.2f}" r="2.7" '
                     'fill="white" stroke="#9b4717" stroke-width="1.5"/>')
    return (f'<svg class="response-chart" viewBox="0 0 704 225" role="img" aria-label="Time history in {unit}. '
            'Analytical line and OpenSees samples. All time steps are available in the CSV.">'
            + "".join(lines) + f'<text x="9" y="17">{unit}</text><text x="370" y="222" text-anchor="middle">'
            'Time (s)</text></svg>')


def response_view(report, query_string):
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
    mark = "Verified" if report["verified"] else "Review required"
    source = "/download?name=tower&amp;example=1&amp;file="
    return f"""<nav class="case-nav" aria-label="Tower navigation"><a href="/example">← Tower and surroundings</a></nav>
    <header class="intro"><div><h1>Building response</h1><p>Simultaneous 45° tower pressure loads on a fixed-base cantilever.
    The prescribed {model["ramp_s"]:g} s ramp lets you check transient response under a known load history.</p></div></header>
    <form class="filters" action="/example/building-response" method="get">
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
    First-mode damping {100*model["first_mode_damping_ratio"]:g}%. The 40 m tower has its highest attachment at {stories[-1]["z_m"]:g} m.</p>
    <div class="response-tables"><table><caption>Modal frequency (Hz)</caption><thead><tr><th>Mode</th><th>Analytical</th><th>OpenSees</th></tr></thead>
    <tbody>{modes}</tbody></table><table><caption>Maximum time-history error over all nodes</caption><thead>
    <tr><th>Step (s)</th><th>Displacement (mm)</th><th>Drift (% points)</th><th>Check</th></tr></thead><tbody>{errors}</tbody></table></div>
    <p>The fine-step verification tests every node against 0.5% of its analytical peak plus an absolute floor.
    Stiffness and mass are example assumptions. The ramp scales the steady pressure field for this verification.</p>
    <p class="intro-actions"><a class="secondary" href="/example/building-response.csv">Download time histories</a>
    <a class="secondary" href="{source}building-response.json">Verification JSON</a>
    <a class="secondary" href="{source}response-model.json">Model inputs</a>
    <a class="secondary" href="{source}story-loads.csv">Simultaneous loads</a></p></section>"""
