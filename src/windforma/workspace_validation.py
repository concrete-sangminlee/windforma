"""Render and export matched facade-pressure comparisons in the workspace."""

import csv
from html import escape
from io import StringIO
from math import ceil
from urllib.parse import urlencode

from .facade_comparison import MAX_MODELS, number
from .facade_stl_benchmark import INLET_CP_DEFINITION
from .mesh import FACADES
from .observation_stats import error_statistics
from .workspace_static import static_url


TITLE = "Pressure validation"
STATUS = {"screening_checks_passed": ("passed", "Passed"), "review_required": ("review", "Review")}
GEOMETRY = {"rectangular_block_mesh": "Oblique box", "rotated_rectangular_stl": "Wind-aligned STL"}
MODEL_NAMES = {"kEpsilon": "k–ε", "kOmegaSST": "k–ω SST"}


def comparison_data(report: dict, query: dict) -> tuple:
    if report["kind"] != "facade_mean_validation_comparison" or report["schema_version"] != 1:
        raise ValueError("Use a report from compare-facade-means.")
    observed = report["observed_area_mean_cp"]
    records = report["models"]
    if (not observed or not isinstance(observed, dict) or not set(observed) <= set(FACADES)
            or not isinstance(records, list) or not 1 <= len(records) <= MAX_MODELS):
        raise ValueError("The report has invalid facade or model coverage.")
    for value in observed.values():
        number(value)
    labels = set()
    models = []
    for model in records:
        label = model["label"]
        estimates = model["modeled_area_mean_cp"]
        if (not isinstance(label, str) or not 1 <= len(label) <= 72 or label.casefold() in labels
                or not isinstance(estimates, dict) or set(estimates) != set(observed)):
            raise ValueError("Model labels and facade coverage must match the report.")
        labels.add(label.casefold())
        errors = [number(number(estimates[face]) - value) for face, value in observed.items()]
        _, mae, rmse = error_statistics(errors)
        models.append({**model, "metrics": {"rmse_cp": rmse, "mae_cp": mae}})
    best = min(range(len(models)), key=lambda i: models[i]["metrics"]["rmse_cp"])

    def selection(key, default):
        values = query.get(key, [str(default)])
        if len(values) != 1 or values[0] not in {str(i) for i in range(len(models))}:
            raise ValueError("Choose a model from the comparison.")
        return int(values[0])

    baseline = selection("baseline", 0)
    candidate = selection("candidate", best if best != 0 else min(1, len(models) - 1))
    modes = query.get("metric", ["cp"])
    if modes not in (["cp"], ["error"]):
        raise ValueError("Choose pressure or signed error.")
    return observed, models, baseline, candidate, modes[0]


def signed(value):
    return f"{number(value):+.3f}".replace("-", "−")


def render_chart(observed, base, candidate, mode):
    series = [
        (face, number(value), number(base[face]), number(candidate[face]))
        for face, value in observed.items()
    ]
    if mode == "error":
        series = [(face, 0, number(b - obs), number(c - obs)) for face, obs, b, c in series]
    peak = max(abs(value) for _, *values in series for value in values)
    radius = max(0.1, ceil(peak * 5) / 5) if peak <= 1e12 else peak
    caption = "Mean pressure coefficient (Cp)" if mode == "cp" else "Modeled − observed (ΔCp)"
    rows = []
    for face, *values in series:
        positions = "".join(
            f'<span class="validation-point {role}" data-validation-position="{50 * (value / radius + 1):.6f}"></span>'
            for role, value in zip(("observed", "baseline", "candidate"), values, strict=True)
        )
        rows.append(f'<li><span>{face.title()}</span><div class="validation-track">{positions}</div></li>')
    return f'''
      <figure class="panel validation-chart" aria-labelledby="validation-chart-caption">
        <figcaption id="validation-chart-caption">{caption}</figcaption>
        <div class="validation-legend" aria-hidden="true">
          <span class="observed">Observed</span><span class="baseline">Baseline</span>
          <span class="candidate">Candidate</span>
        </div>
        <div aria-hidden="true" class="validation-plot" hidden data-validation-plot>
          <div class="validation-axis"><span>−{radius:.3g}</span><span>0</span><span>+{radius:.3g}</span></div>
          <ul>{"".join(rows)}</ul>
        </div>
        <noscript><p class="path">The facade values are available in the table below.</p></noscript>
      </figure>'''


def render_model_settings(baseline: dict, candidate: dict) -> str:
    first, second = baseline["model"], candidate["model"]
    rows = []
    for field, label in (
        ("turbulence_model", "Turbulence model"), ("turbulence_advection", "Turbulence transport"),
        ("inlet_roughness_length_m", "Inlet roughness length"),
        ("ground_roughness_length_m", "Ground roughness length"), ("iterations", "SIMPLE iterations"),
    ):
        values = []
        for model in (first, second):
            value = model.get(field)
            if field == "turbulence_model":
                values.append(MODEL_NAMES.get(value, "—"))
            elif field == "turbulence_advection":
                values.append({"limitedLinear": "Limited linear", "upwind": "Upwind"}.get(value, "—"))
            elif value is None:
                values.append("—")
            elif field == "iterations":
                values.append(f"{number(value):,.0f}")
            else:
                values.append(f"{number(value):.5g} m")
        rows.append(f'<tr><th scope="row">{label}</th><td>{values[0]}</td><td>{values[1]}</td></tr>')
    same_mesh = first.get("poly_mesh_sha256") and first["poly_mesh_sha256"] == second.get("poly_mesh_sha256")
    evidence = '<p class="path">Both runs have identical OpenFOAM mesh fingerprints.</p>' if same_mesh else ""
    return f"""
      <details class="panel case-inputs">
        <summary>Compare model settings</summary>
        <div class="validation-settings">
          {evidence}
          <div class="table-scroll force-table-compact" role="region" aria-label="Selected model settings" tabindex="0">
            <table><thead><tr><th scope="col">Setting</th><th scope="col">Baseline</th>
              <th scope="col">Candidate</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
          </div>
        </div>
      </details>"""


def render_validation(report, query, local):
    observed, models, baseline, candidate, mode = comparison_data(report, query)
    source = report["observation"]
    reference = "Inlet-centerline pressure at wall height" if source["cp_definition"] == INLET_CP_DEFINITION else "Outlet gauge pressure"
    conditions = report["conditions"]
    geometry = conditions["building"]
    measure = "Mean Cp" if mode == "cp" else "Signed error (ΔCp)"
    baseline_model, candidate_model = models[baseline], models[candidate]
    left, right = (model["modeled_area_mean_cp"] for model in (baseline_model, candidate_model))
    candidate_state, candidate_status = STATUS.get(candidate_model["screening_status"], ("", "Unavailable"))
    reduction = baseline_model["metrics"]["rmse_cp"] - candidate_model["metrics"]["rmse_cp"]
    change = f"{signed(-reduction)} Cp" if baseline != candidate else "—"
    worst = max(observed, key=lambda face: abs(right[face] - observed[face]))
    sign_mismatches = ", ".join(face.title() for face, value in observed.items() if value * right[face] < 0)
    sign_note = (f'<p class="validation-sign-note">Candidate pressure has the opposite sign on {sign_mismatches}.</p>'
                 if sign_mismatches else "")
    rank_rows = []
    for index, model in sorted(enumerate(models), key=lambda row: row[1]["metrics"]["rmse_cp"]):
        setup = model["model"]
        cells = setup.get("mesh_cells")
        count = f"{cells:,}" if type(cells) is int and cells >= 0 else "—"
        status_class, status = STATUS.get(model["screening_status"], ("", "Unavailable"))
        label = escape(model["label"])
        marker = " class=\"validation-active\"" if index in (baseline, candidate) else ""
        rank_rows.append(
            f'<tr{marker}><th scope="row">{label}</th>'
            f'<td>{GEOMETRY.get(setup.get("geometry"), "—")}</td><td>{count}</td>'
            f'<td>{model["metrics"]["rmse_cp"]:.3f}</td><td>{model["metrics"]["mae_cp"]:.3f}</td>'
            f'<td><span class="status {status_class}">{status}</span></td></tr>'
        )
    facade_rows = "".join(
        f'<tr><th scope="row">{face.title()}</th><td>{signed(value)}</td><td>{signed(left[face])}</td>'
        f'<td>{signed(right[face])}</td><td>{signed(left[face] - value)}</td><td>{signed(right[face] - value)}</td></tr>'
        for face, value in observed.items()
    )
    selectors = []
    for name, selected in (("baseline", baseline), ("candidate", candidate)):
        options = "".join(f'<option value="{i}"{" selected" if i == selected else ""}>{escape(model["label"])}</option>'
                          for i, model in enumerate(models))
        selectors.append(f'<label>{name.title()} <select name="{name}">{options}</select></label>')
    source_selector = f'<input type="hidden" name="source" value="{"local" if local else "example"}">'
    switch = ('<a class="secondary" href="/validation?source=example">Open TPU example</a>' if local else
              '<a class="secondary" href="/validation?source=local">Open workspace comparison</a>')
    csv_query = urlencode({"source": "local" if local else "example", "baseline": baseline, "candidate": candidate})
    title = "Facade mean pressure" if local else "TPU T114_4 · facade mean pressure"
    description = "Workspace comparison" if local else "High-rise wind tunnel benchmark · published facade means"
    dimensions = " × ".join(f"{number(geometry[key]):.4g}" for key in ("width_m", "depth_m", "height_m"))
    evidence = "" if local else """
      <section class="diagnostics validation-evidence" aria-labelledby="validation-evidence">
        <h2 id="validation-evidence">TPU evidence coverage</h2>
        <div class="validation-evidence-grid">
          <article class="panel"><h3>Isolated high-rise</h3><p>Four T114_4 wall means at 30° from a published comparison.</p></article>
          <article class="panel"><h3>Isolated low-rise</h3><p>Published training-cache statistics. A matched CFD case is pending.</p></article>
          <article class="panel"><h3>Surrounded low-rise</h3><p>Processed floor-load event. A matched CFD case is pending.</p></article>
        </div>
        <p class="path">Primary TPU pressure time histories are unavailable in this example.</p>
      </section>"""
    return f'''
      <div class="intro detail-intro"><div><p class="path">{description}</p><h1>{title}</h1>
        <p class="path">{dimensions} m · {number(conditions["wind_from_deg"]):g}° from north in the building frame ·
          {number(conditions["reference_speed_m_s"]):g} m/s reference wind</p>
      </div><div class="intro-actions">
        <a class="secondary" href="/tap-validation">Pressure tap validation</a>{switch}
      </div></div>
      <form action="/validation" class="panel filters validation-controls" aria-label="Select comparison">
        {source_selector}{"".join(selectors)}
        <label>Chart <select name="metric">
          <option value="cp"{" selected" if mode == "cp" else ""}>Mean Cp</option>
          <option value="error"{" selected" if mode == "error" else ""}>Signed error</option>
        </select></label>
        <button type="submit">Compare runs</button>
      </form>
      <dl class="metrics validation-metrics">
        <div><dt>Candidate RMSE</dt><dd>{candidate_model["metrics"]["rmse_cp"]:.3f}<small>Cp</small></dd>
          <dd class="validation-screening"><span class="status {candidate_state}">Numerical checks · {candidate_status}</span></dd></div>
        <div><dt>Change from baseline</dt><dd>{change}</dd></div>
        <div><dt>Largest candidate error</dt><dd>{signed(right[worst] - observed[worst])}<small>Cp · {worst.title()}</small></dd></div>
        <div><dt>Facades compared</dt><dd>{len(observed)}</dd></div>
      </dl>
      <section class="diagnostics" aria-labelledby="validation-detail">
        <h2 id="validation-detail">{measure} by facade</h2>
        {render_chart(observed, left, right, mode)}
        {sign_note}
        <div class="panel table-scroll" role="region" aria-label="Facade pressure values" tabindex="0">
          <table><thead><tr><th scope="col">Facade</th><th scope="col">Observed Cp</th><th scope="col">Baseline Cp</th>
            <th scope="col">Candidate Cp</th><th scope="col">Baseline ΔCp</th><th scope="col">Candidate ΔCp</th></tr></thead>
            <tbody>{facade_rows}</tbody></table>
        </div>
      </section>
      {render_model_settings(baseline_model, candidate_model)}
      <section class="diagnostics" aria-labelledby="validation-runs">
        <h2 id="validation-runs">All runs</h2>
        <div class="panel table-scroll" role="region" aria-label="Runs ordered by RMSE" tabindex="0">
          <table><thead><tr><th scope="col">Run</th><th scope="col">Domain</th><th scope="col">Cells</th>
            <th scope="col" aria-sort="ascending">RMSE (Cp)</th><th scope="col">MAE (Cp)</th>
            <th scope="col">Numerical checks</th></tr></thead><tbody>{"".join(rank_rows)}</tbody></table>
        </div>
        <p class="path">Errors weight every observed facade equally. Numerical checks assess solver behavior.</p>
      </section>
      {evidence}
      <section class="diagnostics" aria-labelledby="validation-source">
        <h2 id="validation-source">Reference and downloads</h2>
        <p class="path validation-citation">{escape(source["citation"])}</p>
        <p class="path">Modeled Cp reference · {reference}</p>
        <div class="intro-actions">
          <a class="secondary" href="/validation.csv?{escape(csv_query)}">Selected runs CSV</a>
          <a class="secondary" href="/validation.json?source={"local" if local else "example"}">Full comparison JSON</a>
        </div>
      </section>
      <script src="{static_url("validation.js")}" defer></script>'''


def validation_csv(report, query):
    observed, models, baseline, candidate, _ = comparison_data(report, query)
    left, right = (models[i]["modeled_area_mean_cp"] for i in (baseline, candidate))
    output = StringIO(newline="")
    table = csv.writer(output)
    table.writerow(("facade", "observed_cp", "baseline_cp", "candidate_cp",
                    "baseline_minus_observed_cp", "candidate_minus_observed_cp"))
    for face, value in observed.items():
        table.writerow((face, value, left[face], right[face], left[face] - value, right[face] - value))
    return output.getvalue().encode("utf-8")
