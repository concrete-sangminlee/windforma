"""Sample local wall pressures from an uploaded tap coordinate table."""

from hashlib import sha256
from html import escape
import json
from pathlib import Path

from .pressure_taps import add_pressure_errors, parse_taps, sample_coordinates
from .stl_taps import sample_stl_coordinates


TAP_LIMIT = 1024 * 1024
DATASET_LABELS = {"wind_tunnel": "Wind tunnel", "field": "Field measurements", "synthetic": "Synthetic data"}


def tap_report(case: Path, data: bytes, imported: bool, distance: str, *, source: str = "", kind: str = "") -> dict:
    if not 0 < len(data) <= TAP_LIMIT:
        raise ValueError("Choose a pressure tap CSV up to 1 MiB.")
    compare = bool(source.strip() or kind)
    if compare and (not source.strip() or len(source) > 300 or kind not in DATASET_LABELS):
        raise ValueError("Choose a dataset type and enter a source of up to 300 characters to compare pressures.")
    taps, observations = parse_taps(data.decode("utf-8-sig"), observed=compare, facade_required=not imported)
    if imported:
        try:
            maximum = float(distance)
        except ValueError as error:
            raise ValueError("Enter the maximum permitted wall distance in metres.") from error
        report = sample_stl_coordinates(case, taps, maximum)
    else:
        report = sample_coordinates(case, taps)
        report.update(schema_version=1, kind="box_facade_pressure_taps")
    if compare:
        saved = (case / ("stl-summary.json" if imported else "summary.json")).read_bytes()
        quality = json.loads(saved).get("quality", {})
        screening = quality.get("status") if isinstance(quality, dict) else None
        report.update(observation_source=source.strip(), observation_dataset_kind=kind,
                      metrics=add_pressure_errors(report["samples"], observations),
                      solver_summary_sha256=sha256(saved).hexdigest(), screening_status=screening)
    return {**report, "taps_sha256": sha256(data).hexdigest()}


def render_tap_form(name: str, back: str, token: str, imported: bool, study: str | None, *,
                    distance: str = "", source: str = "", kind: str = "", error: str = "",
                    report: dict | None = None) -> str:
    columns = "id,x_m,y_m,z_m" if imported else "id,facade,x_m,y_m,z_m"
    scoped = f'<input type="hidden" name="study" value="{escape(study)}">' if study else ""
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    offset = (f'<label>Maximum distance to wall (m)<input name="distance" type="number" step="any" min="0" '
              f'required value="{escape(distance)}"></label>' if imported else "")
    frame = ("Use the normalized building frame with its origin at the centre of the target building base." if imported else
             "Use the centre of the building base as the origin. Use east, west, north, south, or roof for the facade field.")
    options = "".join(f'<option value="{key}"{" selected" if key == kind else ""}>{label}</option>'
                      for key, label in DATASET_LABELS.items())
    comparison_open = " open" if source or kind else ""
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← Cases</a></nav>
    <div class="intro detail-intro"><div><h1>Pressure taps</h1><p class="path">{escape(name)}</p></div></div>
    <form action="/pressure-taps" method="post" enctype="multipart/form-data" class="panel setup">
      <input type="hidden" name="token" value="{escape(token)}">
      <input type="hidden" name="name" value="{escape(name)}">
      {scoped}
      {alert}
      <fieldset><legend>Pressure tap coordinates</legend>
        <p class="path" id="tap-columns">CSV columns in metres <code>{columns}</code> · Up to 1 MiB. {frame}</p>
        <div class="setup-fields">
          <label>Pressure taps CSV<input name="taps" type="file" accept=".csv,text/csv" required aria-describedby="tap-columns"></label>
          {offset}
        </div>
      </fieldset>
      <details class="solver-setup"{comparison_open}>
        <summary>Compare observed pressure coefficients (optional)</summary>
        <p class="path">Include the <code>observed_cp</code> column and use the same reference dynamic pressure for comparison.</p>
        <div class="setup-fields">
          <label>Observation type<select name="dataset_kind"><option value="">Select</option>{options}</select></label>
          <label>Observation source<input name="source" maxlength="300" value="{escape(source)}"></label>
        </div>
      </details>
      <div class="intro-actions">
        <button class="primary" type="submit" name="format" value="view">Calculate tap pressures</button>
        <button class="secondary" type="submit" name="format" value="json">Download tap results JSON</button>
      </div>
    </form>
    {render_tap_samples(report, imported) if report is not None else ""}'''


def render_tap_samples(report: dict, imported: bool) -> str:
    rows = []
    samples = report["samples"]
    metrics = report.get("metrics")
    comparison_columns = '<th scope="col">Observed Cp</th><th scope="col">Computed − observed</th>' if metrics else ""
    comparison = ""
    if metrics:
        label = DATASET_LABELS[report["observation_dataset_kind"]]
        status = {"screening_checks_passed": "Numerical checks passed", "review_required": "Review numerical checks"}.get(
            report["screening_status"], "Review numerical status")
        comparison = (f'<p class="path">{escape(report["observation_source"])} · {label} · {status}</p>'
                      f'<p>Mean error {metrics["bias_cp"]:.5g} · MAE {metrics["mae_cp"]:.5g} · RMSE {metrics["rmse_cp"]:.5g}</p>')
    for sample in samples[:40]:
        offset = f'<td>{sample["wall_distance_m"]:.7g}</td>' if imported else f'<td>{escape(sample["facade"])}</td>'
        compared = f'<td>{sample["observed_cp"]:.7g}</td><td>{sample["error_cp"]:.7g}</td>' if metrics else ""
        rows.append(f'<tr><th scope="row">{escape(sample["id"])}</th>{offset}'
                    f'<td>{sample["pressure_pa"]:.7g}</td><td>{sample["cp"]:.7g}</td>{compared}</tr>')
    label = "Wall distance (m)" if imported else "Surface"
    count = f'{len(samples):,} taps' + (" · showing the first 40" if len(samples) > 40 else "")
    return f'''
    <section class="diagnostics" aria-labelledby="tap-output">
      <h2 id="tap-output">Tap pressure results</h2><p class="path">{count}</p>
      {comparison}
      <div class="panel table-scroll" role="region" aria-label="Tap pressures and coefficients" tabindex="0">
        <table><thead><tr><th scope="col">Tap ID</th><th scope="col">{label}</th><th scope="col">Pressure (Pa)</th>
          <th scope="col">Computed Cp</th>{comparison_columns}</tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </section>'''
