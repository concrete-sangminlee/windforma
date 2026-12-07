"""Render a portable review of two archived structural response records."""

from base64 import b64encode
from html import escape
from importlib.resources import files
import json
from shlex import join

from .response_comparison import SOURCES
from .workspace_drift import drift_panel
from .workspace_response import QUANTITIES
from .workspace_response_comparison import cell, comparison_chart, comparison_selection, model_input_rows


def table(title, headings, rows, *, css="", region=None):
    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in headings)
    body = []
    for label, *values in rows:
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in values)
        body.append(f'<tr><th scope="row">{escape(label)}</th>{cells}</tr>')
    return (f'<div class="table-wrap {css}" tabindex="0" role="region" aria-label="{escape(region or title)}">'
            f'<table><caption>{escape(title)}</caption><thead><tr>{head}</tr></thead><tbody>'
            + "".join(body) + "</tbody></table></div>")


def percent(change):
    return "—" if change is None else f"{change:+.2f}%"


def selected_history(result, records, axis, quantity, index):
    story = result["axes"][axis]["stories"][index]
    label, unit, scale = QUANTITIES[quantity]
    key = "peak_displacement_m" if quantity == "displacement" else "peak_drift_ratio"
    peak = story[key]
    metrics = []
    for role in ("baseline", "candidate"):
        value = peak[role]
        metrics.append(f'<div class="{role}"><dt>{role.title()} peak</dt>'
                       f'<dd>{value["signed"] * scale:+.5g} <small>{unit}</small></dd>'
                       f'<dd class="detail">at {value["time_s"]:.5g} s</dd></div>')
    metrics.append(f'<div><dt>Peak magnitude change</dt><dd>{percent(peak["magnitude_change_pct"])}</dd>'
                   '<dd class="detail">relative to baseline</dd></div>')
    plotted = comparison_chart(records, axis, quantity, index)
    return f'''<section class="history" id="history"><h2>{label} · {escape(story["id"])} · {axis.upper()}</h2>
    <p class="meta">Global {axis.upper()} · Attachment elevation {story["z_m"]:g} m · {len(records[0]["time_s"]):,} samples per model</p>
    <dl class="metrics">{"".join(metrics)}</dl><figure><figcaption><span class="line baseline">Baseline</span>
    <span class="line candidate">Candidate</span></figcaption>{plotted}</figure></section>'''


def axis_tables(axis, data):
    hz = data["first_mode_hz"]
    tables = []
    for label, key, unit, scale in (("Signed displacement peaks", "peak_displacement_m", "mm", 1000),
                                    ("Signed drift peaks", "peak_drift_ratio", "%", 100)):
        rows = []
        for story in data["stories"]:
            peak = story[key]
            values = []
            for role in ("baseline", "candidate"):
                values.extend([f'{peak[role]["signed"] * scale:+.5g}', f'{peak[role]["time_s"]:.5g}'])
            rows.append((story["id"], *values, percent(peak["magnitude_change_pct"])))
        tables.append(table(label, ("Attachment", f"Baseline ({unit})", "Time (s)", f"Candidate ({unit})",
                                    "Time (s)", "Δ magnitude"), rows, region=f"Global {axis.upper()} {label.lower()}"))
    rows = [(story["id"], cell(story["z_m"]), *(f'{story["static_m"][k] * 1000:+.5g}' for k in ("baseline", "candidate", "delta")))
            for story in data["stories"]]
    tables.append(table("Static displacement", ("Attachment", "Elevation (m)", "Baseline (mm)", "Candidate (mm)", "Δ (mm)"),
                        rows, region=f"Global {axis.upper()} static displacement"))
    return (f'<section class="appendix" id="axis-{axis}"><h2>Global {axis.upper()} results</h2>'
            f'<p>First bending frequency · Baseline <strong>{hz["baseline"]:.5g} Hz</strong> · '
            f'Candidate <strong>{hz["candidate"]:.5g} Hz</strong></p>' + "".join(tables) + '</section>')


def source_section(result, raw_records, options):
    keys = [("Response record", result["baseline_sha256"], result["candidate_sha256"])]
    keys += [(label, result["baseline_sources"][key], result["candidate_sources"][key])
             for key, label in (*SOURCES.items(), ("model", "Structural model"))]
    content = (*raw_records, (json.dumps(result, indent=2, allow_nan=False) + "\n").encode())
    links = []
    for name, raw in zip(("baseline", "candidate", "comparison"), content, strict=True):
        data = b64encode(raw).decode("ascii")
        links.append(f'<a download="{name}.json" href="data:application/json;base64,{data}">{name.title()} JSON</a>')
    command = ["windforma", "compare-building-responses", "baseline.json", "candidate.json"]
    if "drift_check" in result:
        command.extend(["--drift-limit-pct", str(result["drift_check"]["limit_pct"])])
    chart = [f"--{key}={options[key]}" for key in ("axis", "quantity", "story") if key in options]
    replay = escape(join(command) + " > comparison.json\n" + join([*command, "--format", "html", *chart]) + " > report.html")
    fingerprints = table("SHA-256 fingerprints", ("Source", "Baseline", "Candidate"), keys, css="digests")
    return (f'<section class="appendix" id="sources"><h2>Source records</h2><p>Save the two original response files '
            f'to reproduce the comparison. Each fingerprint identifies the exact file bytes.</p><div class="downloads">'
            + "".join(links) + f'</div><pre>{replay}</pre>'
            + fingerprints + '</section>')


def comparison_report(result, records, raw_records, options, *, source_changed=False):
    axis, quantity, index = comparison_selection(result, options)
    inputs = model_input_rows(*(r["model"] for r in records))
    rows = [(label, cell(a), cell(b), "Changed" if a != b else "Same") for label, a, b in inputs]
    case_rows = [(role, r["load_case"], f'{r["wind_from_deg"]:g}°', r["load_history"])
                 for role, r in zip(("Baseline", "Candidate"), records, strict=True)]
    models = ('<section class="appendix" id="inputs"><h2>Model inputs</h2>'
              + table("Recorded loading", ("Record", "Case", "Wind from", "Load history"), case_rows)
              + table("Structural inputs", ("Property", "Baseline", "Candidate", "Comparison"), rows) + '</section>')
    status = "Matched loads" if result["comparable"] else "Review required"
    nav = []
    sections = []
    if source_changed:
        sections.append('<p class="notice">The current case summary differed from a saved source at export. '
                        'This report uses the archived results.</p>')
    check = result.get("drift_check")
    if result["comparable"]:
        nav.append(("history", "Selected history"))
        changes = [f'{escape(label)} <strong>{cell(a)} → {cell(b)}</strong>' for label, a, b in inputs if a != b]
        summary = " · ".join(changes[:3]) or "Identical structural inputs"
        if len(changes) > 3:
            summary += f' · <a href="#inputs">{len(changes) - 3} more</a>'
        sections.extend([f'<p class="changes">{summary}</p>', selected_history(result, records, axis, quantity, index),
                         '<p class="reading">Each peak retains the sign and time of its largest absolute sample. '
                         'Drift is relative displacement divided by attachment spacing. A dash indicates an undefined '
                         'percentage for a zero baseline. The histories use a prescribed load ramp on one simultaneous pressure field.</p>'])

    else:
        reasons = [*result["differences"], *(f"{r} requires verification review" for r in result["unverified"])]
        sections.append('<section class="notice"><h2>Comparison requires review</h2><p>Resolve these differences '
                        'before comparing response values.</p><ul>'
                        + "".join(f'<li>{escape(reason)}</li>' for reason in reasons) + '</ul></section>')
    if check:
        nav.append(("drift-check", "Project drift check"))
        sections.append(drift_panel(check))
    if result["comparable"]:
        nav.extend([("axis-x", "Global X"), ("axis-y", "Global Y")])
        sections.extend(axis_tables(key, result["axes"][key]) for key in ("x", "y"))
    nav.extend([("inputs", "Model inputs"), ("sources", "Source records")])
    links = "".join(f'<a href="#{target}">{label}</a>' for target, label in nav)
    sections.extend([models, source_section(result, raw_records, options)])
    css = files("windforma").joinpath("workspace_assets/comparison-report.css").read_text(encoding="utf-8")
    if check:
        css += files("windforma").joinpath("workspace_assets/drift-check.css").read_text(encoding="utf-8")
    a = records[0]
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Building response comparison · {escape(a["load_case"])} · Windforma</title><style>{css}</style></head>
<body><header class="mast"><div class="wrap"><div class="brand">Windforma</div><div class="mast-text">
<h1>Building response comparison</h1><p>{escape(a["load_case"])} · Wind from {a["wind_from_deg"]:g}°</p>
</div><strong class="status">{status}</strong></div></header><nav aria-label="In this report"><div class="wrap">{links}</div></nav>
<main class="wrap">{"".join(sections)}</main><footer class="wrap">Windforma · Structural response report · Use your browser’s Print command to save a PDF.</footer></body></html>
'''
