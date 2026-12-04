"""Browse the packaged joint-holdout pressure scores."""

from html import escape
import json
from math import ceil, floor
from urllib.parse import parse_qs

from .pressure_benchmark import DATA, TARGETS, evaluate, read_split


LABELS = {"cp_area_weighted": "Area-weighted mean", "cp_min": "Spatial minimum", "cp_max": "Spatial maximum"}


def pressure_plot(rows, surface_rows, target):
    values = [r[k][target] for r in rows for k in ("native", "predicted")]
    low, high = min(0, floor(2 * min(values)) / 2), max(0, ceil(2 * max(values)) / 2)
    span = max(0.5, high - low)

    def x(value):
        return 80 + 420 * (value - low) / span

    marks = []
    for tick in range(round(low * 2), round(high * 2) + 1):
        loc = x(tick / 2)
        marks.append(f'<path d="M{loc:.2f} 12v152" class="bench-grid"/><text x="{loc:.2f}" y="184" '
                     f'text-anchor="middle">{tick/2:g}</text>')
    for i, row in enumerate(surface_rows):
        y = 28 + 29 * i
        ref, pred = x(row["native"][target]), x(row["predicted"][target])
        marks.append(f'<text x="4" y="{y+4}">{escape(row["facade"].title())}</text>'
                     f'<path class="bench-gap" d="M{ref:.2f} {y}H{pred:.2f}"/>'
                     f'<circle class="bench-native" cx="{ref:.2f}" cy="{y}" r="4.5"/>'
                     f'<path class="bench-predicted" d="M{pred:.2f} {y-6}l6 6 -6 6 -6 -6Z"/>')
    return (f'<svg viewBox="0 0 530 206" class="bench-chart" role="img" '
            f'aria-label="{LABELS[target]} Cp for native and predicted surfaces. Exact values follow in the table.">'
            + "".join(marks) + '<text x="290" y="204" text-anchor="middle">Pressure coefficient Cp</text></svg>')


def benchmark_view(query_string):
    spec = read_split()
    report = evaluate()
    cost = json.loads((DATA / "cost.json").read_bytes())
    native = json.loads((DATA / "native.json").read_bytes())
    query = parse_qs(query_string, max_num_fields=2, keep_blank_values=True)
    if set(query) - {"case", "metric"} or any(len(v) != 1 for v in query.values()):
        raise ValueError("Choose one held-out case and pressure metric")
    name = query.get("case", [report["test_ids"][0]])[0]
    target = query.get("metric", [TARGETS[0]])[0]
    if name not in report["test_ids"] or target not in LABELS:
        raise ValueError("Unknown benchmark case or pressure metric")
    case_options = []
    for case in spec["cases"]:
        if case["split"] == "test":
            geometry = spec["geometries"][case["geometry"]]
            text = f'{case["id"]} · {geometry["width_m"]} × {geometry["depth_m"]} m · {case["from_deg"]}°'
            selected = " selected" if case["id"] == name else ""
            case_options.append(f'<option value="{case["id"]}"{selected}>{text}</option>')
    options = "".join(f'<option value="{k}"{" selected" if k == target else ""}>{v} Cp</option>' for k, v in LABELS.items())
    case_rows = [r for r in report["rows"] if r["case_id"] == name]
    table = []
    for row in case_rows:
        ref, estimate = row["native"][target], row["predicted"][target]
        table.append(f'<tr><th scope="row">{row["facade"].title()}</th><td>{ref:+.4f}</td>'
                     f'<td>{estimate:+.4f}</td><td>{estimate-ref:+.4f}</td></tr>')
    cfd, baseline = cost["native"][name], cost["baseline"][name]
    checks = native["cases"][name]["screening_status"].replace("_", " ")
    return f'''<nav class="case-nav" aria-label="Workspace"><a href="/">← Workspace</a></nav>
    <header class="intro"><div><h1>Facade pressure benchmark</h1>
      <p>Compare a reference surrogate with native OpenFOAM on previously unseen rectangular buildings and wind directions.</p></div></header>
    <form method="get" action="/pressure-benchmark" class="filters">
      <label>Held-out case<select name="case">{"".join(case_options)}</select></label>
      <label>Pressure metric<select name="metric">{options}</select></label><button type="submit">Compare</button></form>
    <section class="panel bench-panel"><h2>{LABELS[target]} Cp · {name}</h2>
      <div class="bench-key"><span>● Native CFD</span><span>◇ Surrogate</span></div>
      {pressure_plot(report["rows"], case_rows, target)}
      <table><caption>Steady surface pressures. Error equals surrogate minus native CFD.</caption>
      <thead><tr><th>Surface</th><th>Native Cp</th><th>Surrogate Cp</th><th>Error</th></tr></thead>
      <tbody>{"".join(table)}</tbody></table></section>
    <section class="diagnostics"><h2>Held-out accuracy and cost</h2>
      <p>Across {len(report["test_ids"])} held-out cases and {len(report["rows"])} surfaces, the mean absolute error
      for {LABELS[target].lower()} Cp is <strong>{report["metrics"][target]["mae"]:.4f}</strong>.
      Using the training mean for each surface gives {report["training_mean_metrics"][target]["mae"]:.4f}.
      Minimum and maximum refer to the spatial range of the final steady field.</p>
      <p>For {name}, native mesh, solve and VTK export took {cfd["wall_s"]:.2f} s with {cfd["peak_rss_kib"]/1024:.1f} MiB peak RSS.
      A fresh Python process loaded training data and predicted all surfaces in {1000*baseline["median_wall_s"]:.1f} ms with
      {baseline["median_peak_rss_kib"]/1024:.1f} MiB peak RSS (medians of five runs on the same logical CPU).
      Native solver screening returned “{escape(checks)}”.</p>
      <p><a class="secondary" href="/pressure-native.csv?case={name}">Download native face CSV</a>
      <a class="secondary" href="/pressure-benchmark.csv">Download predictions CSV</a>
      <a class="secondary" href="/pressure-benchmark.json">Download scores and native targets</a></p></section>'''
