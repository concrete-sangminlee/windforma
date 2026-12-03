"""Render saved pressure-force diagnostics without re-running the benchmark."""

from html import escape
import json
from math import isfinite
from .workspace_static import static_url


TITLE = "Pressure force diagnostics"


def finite(value) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("The report contains an invalid diagnostic value.")
    return value


def format_number(value) -> str:
    return "—" if value is None else f"{finite(value):.5g}"


def diagnostic_table(label: str, headings: tuple[str, ...], rows: list[tuple[str, ...]], *, compact: bool = False) -> str:
    header = "".join(f'<th scope="col">{heading}</th>' for heading in headings)
    contents = "".join(f'<tr><th scope="row">{row[0]}</th>' + "".join(f'<td>{value}</td>' for value in row[1:]) + "</tr>"
                       for row in rows)
    size = " force-table-compact" if compact else ""
    return f'<div class="panel table-scroll{size}" role="region" aria-label="{label}" tabindex="0"><table><thead><tr>{header}</tr></thead><tbody>{contents}</tbody></table></div>'


def spectrum_section(spectrum: dict) -> str:
    plot = [tuple(map(finite, row)) for row in spectrum["bins_hz_model_reference"]]
    if (len(plot) < 2 or any(len(row) != 3 or min(row) < 0 for row in plot)
            or any(first[0] >= second[0] for first, second in zip(plot, plot[1:]))):
        raise ValueError("The report has no valid spectrum bins.")
    positive = plot[-1][0]
    bands = spectrum["bands"]
    boundaries = sorted({finite(band["upper_hz"]) for band in bands if 0 < finite(band["upper_hz"]) < positive})
    default = boundaries[-1] if boundaries else positive
    options = "".join(f'<option value="{high}"{" selected" if high == default else ""}>0–{high:.5g} Hz</option>'
                      for high in (*boundaries, positive))
    stats = spectrum["summary"]
    rows = [
        (label, *(format_number(stats[key][field]) for key in ("model", "reference")))
        for label, field in (("Peak frequency bin (Hz)", "peak_bin_hz"),
                             ("Integrated power (coefficient²)", "total_band_power_coefficient_squared"))
    ]
    summary_table = diagnostic_table("Spectral summary", ("Metric", "OpenFOAM", "Reference"), rows, compact=True)
    band_table = ""
    if bands:
        band_rows = [
            (f'{finite(band["lower_hz"]):.5g}–{finite(band["upper_hz"]):.5g}',
             *(format_number(band[key]) for key in ("model_power", "reference_power")),
             "—" if band["model_to_reference"] is None else f'{100 * finite(band["model_to_reference"]):.3g}%')
            for band in bands
        ]
        band_table = diagnostic_table("Power by frequency band", ("Band (Hz)", "OpenFOAM", "Reference", "OpenFOAM (% of reference)"), band_rows)
    return f'''
    <section class="diagnostics" aria-labelledby="spectrum-heading">
      <h2 id="spectrum-heading">Power spectrum</h2>
      <p class="path">{finite(spectrum['segment_count']):g} Hann segments · Nominal resolution {finite(spectrum['nominal_resolution_hz']):.4g} Hz · Model time</p>
      <figure class="panel history force-spectrum" data-force-spectrum="{escape(json.dumps(plot, separators=(',', ':')))}">
        <div class="force-spectrum-controls">
          <label>Frequency range <select data-spectrum-range>{options}</select></label>
          <div class="force-spectrum-legend"><span>OpenFOAM</span><span>Reference</span></div>
        </div>
        <canvas role="img" aria-label="OpenFOAM and reference pressure-force spectral density" aria-describedby="spectrum-caption"></canvas>
        <figcaption class="path" id="spectrum-caption">Power spectral density in coefficient²/Hz on a logarithmic scale.</figcaption>
        <noscript><p class="path">Use the spectrum tables below when JavaScript is disabled.</p></noscript>
        <p class="path" data-spectrum-status role="status" hidden></p>
      </figure>
      {summary_table}
      {band_table}
    </section>
    <script src="{static_url("force-spectrum.js")}" defer></script>'''


def duration_section(sweep: list) -> str:
    rows = []
    for row in sweep:
        rows.append((f'{finite(row["block_duration_s"]):.5g}', f'{finite(row["block_count"]):g}',
                     f'{finite(row["unused_tail_samples"]):g}',
                     *(format_number(row[series][field]) for field in ("median_minimum", "median_maximum")
                       for series in ("model", "reference"))))
    table = diagnostic_table("Peak coefficients by block duration",
                             ("Block (s)", "Blocks", "Tail samples omitted", "OpenFOAM min", "Reference min",
                              "OpenFOAM max", "Reference max"), rows)
    return f'''
    <section class="diagnostics" aria-labelledby="duration-heading">
      <h2 id="duration-heading">Peak sensitivity by block duration</h2>
      <p class="path">Medians of the signed extrema in complete, non-overlapping model-time blocks.</p>
      {table}
    </section>'''


def render_force_report(report: dict, download_url: str) -> str:
    dt = finite(report["time_step_s"])
    if dt <= 0:
        raise ValueError("The report has no valid sampling interval.")
    source = report["source"]
    description = source["description"]
    selected = report["diagnostics"]
    if not isinstance(description, str) or not isinstance(selected, dict):
        raise ValueError("The report must identify the reference and its diagnostics.")
    spectrum = spectrum_section(selected["spectrum"]) if "spectrum" in selected else ""
    durations = duration_section(selected["duration_sweep"]) if selected.get("duration_sweep") else ""
    if not spectrum and not durations:
        raise ValueError("Save a benchmark report with spectrum or duration diagnostics.")
    cadence_note = ('<p class="path">The matched CFD samples were selected without an antialiasing filter.</p>'
                    if finite(report["native_samples_per_reference_interval"]) > 1 else "")
    return f'''
    <p class="path">Reference · {escape(description)}</p>
    <p class="path">Along-wind pressure-force coefficient at {1 / dt:.5g} samples/s</p>
    {cadence_note}
    {spectrum}
    {durations}
    <div class="intro-actions"><a class="secondary" href="{escape(download_url)}">Diagnostics JSON</a></div>'''
