"""Review sampled story extrema and open the complete corresponding structural load case."""

import csv
from html import escape
from io import StringIO
from urllib.parse import urlencode

from .stl_story_loads import COUPLE_KEYS, FORCE_KEYS


COMPONENTS = dict(zip((*FORCE_KEYS, *COUPLE_KEYS), ("Fx", "Fy", "Fz", "Mx", "My", "Mz"), strict=True))


def case_url(base: str, case: str) -> str:
    return base + "&" + urlencode({"case": case})


def load_value(value: float) -> str:
    scaled = value / 1000
    return f"{scaled:.2e}" if 0 < abs(scaled) < 0.0005 else f"{scaled:,.3f}"


def render_envelopes(report: dict, base: str) -> str:
    coverage = report["angular_coverage"]
    gap = coverage["widest_gap"]
    passed = sum(case["screening_status"] == "screening_checks_passed" for case in report["load_cases"])
    count = len(report["load_cases"])
    stories = []
    for index, story in enumerate(report["story_envelopes"]):
        bounds = []
        for key, symbol in COMPONENTS.items():
            cells = []
            for bound in ("min", "max"):
                point = story["components"][key][bound]
                link = escape(case_url(base, point["load_case"]))
                angle = point["wind_from_deg"]
                cells.append(f'<td>{load_value(point["value"])}</td><td><a href="{link}">{angle:g}° · {escape(point["load_case"])}</a></td>')
            unit = "kN" if key in FORCE_KEYS else "kN·m"
            bounds.append(f'<tr><th scope="row">{symbol} ({unit})</th>{"".join(cells)}</tr>')
        name = escape(story["id"])
        node = ", ".join(f"{v:g}" for v in story["node_xyz_m"])
        stories.append(f'''<details class="case-inputs panel"{" open" if index == 0 else ""}><summary>{name}
          · Node ({node}) m</summary><div class="table-scroll" role="region" aria-label="{name} signed extrema" tabindex="0">
          <table><thead><tr><th scope="col">Component</th><th scope="col">Minimum</th><th scope="col">Governing minimum case</th>
          <th scope="col">Maximum</th><th scope="col">Governing maximum case</th></tr></thead><tbody>{"".join(bounds)}</tbody></table></div></details>''')
    return f'''<section class="diagnostics" aria-labelledby="governing-heading"><h2 id="governing-heading">Governing winds by story</h2>
      <dl class="metrics"><div><dt>Sampled winds</dt><dd>{count}</dd></div>
      <div><dt>Widest unsampled arc</dt><dd>{gap["gap_deg"]:g}°</dd></div>
      <div><dt>Passed numerical screening</dt><dd>{passed} / {count}</dd></div></dl>
      <p>Choose a minimum or maximum load case to inspect all simultaneous forces and couples across the building.</p>
      {"".join(stories)}</section>'''


def selected_csv(data: bytes, name: str) -> tuple[list[dict], bytes]:
    table = csv.DictReader(StringIO(data.decode("utf-8"), newline=""))
    rows = [row for row in table if row["load_case"] == name]
    if not rows:
        raise ValueError("The load case is absent from the structural CSV")
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=table.fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return rows, output.getvalue().encode("utf-8")


def render_direction(case: dict, rows: list[dict], base: str) -> str:
    name = escape(case["id"])
    status = case["screening_status"] == "screening_checks_passed"
    parts = []
    for row in rows:
        values = "".join(f"<td>{load_value(float(row[key]))}</td>" for key in COMPONENTS)
        parts.append(f'<tr><th scope="row">{escape(row["story_id"])}</th><td>{float(row["node_z_m"]):g}</td>{values}</tr>')
    headings = "".join(f'<th scope="col">{label} ({"kN" if key in FORCE_KEYS else "kN·m"})</th>' for key, label in COMPONENTS.items())
    download = escape(case_url(base, case["id"]) + "&format=csv")
    return f'''<nav class="case-nav" aria-label="Study navigation"><a href="{escape(base)}">← Governing winds by story</a></nav>
      <div class="intro detail-intro"><div><h1>Wind from {case["wind_from_deg"]:g}°</h1><p class="path">{name} · {len(rows)} structural nodes</p></div>
      <span class="status {"passed" if status else "review"}">{"Numerical checks passed" if status else "Review numerical checks"}</span></div>
      <section class="diagnostics" aria-labelledby="actions-heading"><h2 id="actions-heading">Simultaneous story loads</h2>
      <p>Apply all rows together. The forces use the global axes, and each couple acts about its attachment node.</p>
      <div class="panel table-scroll" role="region" aria-label="Node actions in global coordinates" tabindex="0"><table><thead>
      <tr><th scope="col">Story</th><th scope="col">Node Z (m)</th>{headings}</tr></thead><tbody>{"".join(parts)}</tbody></table></div>
      <p><a class="primary" href="{download}">Download this load case CSV</a></p></section>'''
