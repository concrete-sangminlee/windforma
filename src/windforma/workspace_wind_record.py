"""Review along-wind measurements in the local browser workspace."""

from html import escape
import json
from urllib.parse import quote

from .workspace_static import static_url
from .workspace_taps import DATASET_LABELS


def record_form(token: str, values: dict, report: dict | None = None, error: str = "") -> str:
    options = "".join(f'<option value="{key}"{" selected" if values.get("kind") == key else ""}>{label}</option>'
                      for key, label in DATASET_LABELS.items())
    alert = f'<p role="alert" class="form-error">{escape(error)}</p>' if error else ""
    results = record_results(report) if report else ""
    return f'''<nav class="case-nav" aria-label="Case navigation"><a href="/">← Cases</a></nav>
    <div class="intro"><div><h1>Wind record</h1><p>Review a velocity record at one height. Supply the signed horizontal component along the mean wind, sampled at equal time intervals.</p>
    <a href="/wind-record?example=1">Explore a synthetic record</a> · <a href="/wind-coherence">Compare paired probes</a> · <a href="{static_url("wind-record.csv")}" download="wind-record.csv">Download example CSV</a></div></div>
    {results}
    <form action="/wind-record" method="post" enctype="multipart/form-data" class="setup panel record-form">
    <h2>Analyze a record</h2>{alert}<input type="hidden" name="token" value="{escape(token)}">
    <div class="setup-fields"><label>Velocity CSV<input type="file" name="record" accept=".csv,text/csv" required>
    <small>Columns time_s and along_wind_m_s</small></label>
    <label>Dataset type<select name="kind" required><option value="">Choose a type</option>{options}</select></label>
    <label>Source or station<input name="source" required maxlength="300" value="{escape(values.get("source", ""))}"></label>
    <label>Measurement height (m)<input name="height" type="number" step="any" required value="{escape(values.get("height", ""))}"></label>
    <label>Averaging window (s, optional)<input name="window" type="number" step="any" value="{escape(values.get("window", ""))}"></label></div>
    <div class="intro-actions"><button type="submit" class="primary">Analyze wind record</button></div></form>'''


def record_results(report: dict) -> str:
    metrics = [("Mean velocity", report["mean_speed_m_s"], "m/s"),
               ("Turbulence intensity", 100 * report["turbulence_intensity"], "%")]
    if report["integral_time_s"] is not None:
        metrics.extend([("Integral time", report["integral_time_s"], "s"),
                        ("Longitudinal integral scale", report["longitudinal_length_m"], "m")])
    window = report.get("maximum_window_mean")
    if window:
        metrics.append((f'Maximum {window["window_s"]:g} s mean', window["speed_m_s"], "m/s"))
    low = min(value for _, value in report["preview"])
    high = max(value for _, value in report["preview"])
    chart = {"points": report["preview"], "mean": report["mean_speed_m_s"]}
    caption = f"Recorded speed ranges from {low:.3f} to {high:.3f} m/s."
    if window:
        chart["window"] = [window["first_sample_time_s"], window["last_sample_time_s"]]
        caption += (f' The shaded window spans the samples at {chart["window"][0]:g} to {chart["window"][1]:g} s '
                    f'and averages {window["ratio_to_record_mean"]:.3f} times the record mean.')
    chart_data = escape(json.dumps(chart, allow_nan=False, separators=(",", ":")))
    cards = "".join(f"<div><dt>{label}</dt><dd>{value:.3f}<small>{unit}</small></dd></div>" for label, value, unit in metrics)
    note = {"resolved": "The length estimate uses Taylor’s frozen-turbulence hypothesis and the autocorrelation integral to its first zero.",
            "constant_record": "The velocity is constant. An integral length cannot be estimated.",
            "no_zero_crossing_by_quarter_record": "No zero crossing was resolved within a quarter of the record. An integral length cannot be estimated."}
    receipt = {key: value for key, value in report.items() if key != "preview"}
    data_url = "data:application/json;charset=utf-8," + quote(json.dumps(receipt, indent=2, allow_nan=False), safe="")
    return f'''<section class="panel setup wind-record-results" aria-labelledby="record-heading"><div class="library-heading">
    <h2 id="record-heading">Record statistics</h2><a class="secondary" href="{data_url}" download="wind-record.json">Download analysis JSON</a></div>
    <p>{escape(DATASET_LABELS[report["dataset_kind"]])} · {escape(report["source"])} · {report["measurement_height_m"]:g} m above ground</p>
    <dl class="metrics">{cards}</dl>
    <figure class="wind-trace"><figcaption id="wind-trace-caption"><strong>Along-wind velocity</strong> · {caption}</figcaption>
    <canvas data-wind-trace="{chart_data}" role="img" aria-labelledby="wind-trace-caption" width="800" height="210">Velocity over the sampled time interval.</canvas></figure>
    <script src="{static_url("wind-record.js")}" defer></script><p>{report["sample_count"]:,} samples at {report["time_step_s"]:g} s intervals.
    {note[report["integral_scale_status"]]}</p></section>'''
