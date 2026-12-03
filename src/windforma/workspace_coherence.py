"""Review paired wind records and inspect their frequency bins."""

from html import escape
import json

from .wind_coherence import ORIENTATIONS
from .workspace_static import static_url
from .workspace_taps import DATASET_LABELS


def coherence_form(token: str, values: dict, report: dict | None = None, error: str = "") -> str:
    def options(labels, key):
        return "".join(f'<option value="{value}"{" selected" if values.get(key) == value else ""}>{label}</option>'
                       for value, label in labels)
    alert = f'<p class="form-error" role="alert">{escape(error)} Select both files again to retry.</p>' if error else ""
    return f'''<nav class="case-nav" aria-label="Wind record navigation"><a href="/wind-record">← Wind record</a></nav>
    <div class="intro"><div><h1>Paired wind probes</h1><p>Inspect how two along-wind velocity signals vary together with frequency.
    Probe A is the reference. Project both records onto the same wind axis and use synchronized timestamps in seconds.</p>
    <a href="/wind-coherence?example=1">Explore a known phase delay</a> ·
    <a href="{static_url("wind-probe-a.csv")}" download="wind-probe-a.csv">Example probe A CSV</a> ·
    <a href="{static_url("wind-probe-b.csv")}" download="wind-probe-b.csv">Example probe B CSV</a></div></div>
    {coherence_results(report) if report else ""}
    <form action="/wind-coherence" method="post" enctype="multipart/form-data" class="setup panel record-form">
    <h2>Compare two records</h2>{alert}<input type="hidden" name="token" value="{escape(token)}">
    <p>Both CSVs need time_s and along_wind_m_s. Each row must represent the same instant in both files.</p>
    <div class="setup-fields">
    <label>Probe A CSV<input required type="file" name="probe_a" accept=".csv,text/csv"></label>
    <label>Probe B CSV<input required type="file" name="probe_b" accept=".csv,text/csv"></label>
    <label>Dataset type<select name="kind" required><option value="">Choose a type</option>{options(DATASET_LABELS.items(), "kind")}</select></label>
    <label>Source or instrument pair<input name="source" maxlength="300" required value="{escape(values.get("source", ""))}"></label>
    <label>Probe separation (m)<input name="separation" type="number" required step="any" value="{escape(values.get("separation", ""))}"></label>
    <label>Separation orientation<select name="orientation" required><option value="">Choose an orientation</option>
    {options(((v, v.title()) for v in ORIENTATIONS), "orientation")}</select></label>
    <label>Segment length (samples)<input type="number" name="segment" min="8" max="4096" step="1" placeholder="Automatic"
    value="{escape(values.get("segment", ""))}"><small>Power of two, 8–4096. Segments overlap by 50%.</small></label></div>
    <div class="intro-actions"><button class="primary" type="submit">Compare wind probes</button></div></form>'''


def coherence_results(report: dict) -> str:
    data = escape(json.dumps(report, separators=(",", ":"), allow_nan=False))
    selected = report["strongest_joint_power_bin"]
    inspector = (f'''<label>Frequency bin <input type="range" id="coherence-bin" min="0" max="{len(report["bins"])-1}"
                     value="{selected}" step="1"></label><output for="coherence-bin" id="coherence-reading" aria-live="polite"></output>'''
                 if selected is not None else '<p>No frequency has resolved power in both probes.</p>')
    return f'''<section class="panel setup wind-record-results" aria-labelledby="coherence-heading" data-coherence="{data}">
    <div class="library-heading"><h2 id="coherence-heading">Coherence spectrum</h2><div class="intro-actions">
    <a class="secondary" id="coherence-json" download="wind-coherence.json" hidden>Download analysis JSON</a>
    <a class="secondary" id="coherence-csv" download="wind-coherence.csv" hidden>Download frequency CSV</a></div></div>
    <p>{escape(DATASET_LABELS[report["dataset_kind"]])} · {escape(report["source"])} · {report["separation_m"]:g} m {escape(report["orientation"])} separation</p>
    <dl class="metrics">
    <div><dt>Frequency resolution</dt><dd>{report["frequency_resolution_hz"]:.5g}<small>Hz</small></dd></div>
    <div><dt>Averaged segments</dt><dd>{report["segment_count"]}</dd></div>
    <div><dt>Segment duration</dt><dd>{report["segment_duration_s"]:.5g}<small>s</small></dd></div>
    <div><dt>Sample interval</dt><dd>{report["time_step_s"]:.5g}<small>s</small></dd></div></dl>
    <figure class="wind-trace"><figcaption id="coherence-caption">Co-coherence (solid teal) and quadrature coherence (dashed purple) on a scale from −1 to +1.</figcaption>
    <canvas id="coherence-plot" role="img" aria-labelledby="coherence-caption" width="800" height="200"></canvas></figure>
    <div class="coherence-inspector">{inspector}</div>
    <p>Negative quadrature at a quarter-period delay means B lags A. Missing bins have negligible power.
    {report["unused_tail_samples"]} trailing samples fell outside the last complete segment.</p>
    <script src="{static_url("wind-coherence.js")}" defer></script></section>'''
