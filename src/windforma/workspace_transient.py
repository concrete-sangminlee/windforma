"""Render an accessible model-time load window for a completed transient case."""

from html import escape
from pathlib import Path
from urllib.parse import urlencode

from .transient import LOADS_FOLDER, read_transient_execution
from .transient_loads import load_window


def requested_window(case: Path, query: dict) -> tuple[float, float]:
    if any(len(query.get(name, [])) != 1 for name in ("start_s", "end_s")):
        raise ValueError("Enter one start and one end time.")
    if any(not (case / LOADS_FOLDER / name).resolve().is_relative_to(case.resolve())
           for name in ("force.dat", "moment.dat")):
        raise ValueError("Check the load file location.")
    return float(query["start_s"][0]), float(query["end_s"][0])


def model_time_form(case: Path, query: dict) -> tuple[str, bool]:
    _, _, plan = read_transient_execution(case)
    selected = "start_s" in query or "end_s" in query
    start = query.get("start_s", ["0"])[0]
    end = query.get("end_s", [format(plan.duration_s, ".15g")])[0]
    result, error = "", ""
    if selected:
        try:
            metrics = load_window(case, *requested_window(case, query))
            url = "/transient-loads?" + urlencode({"name": case.name, "start_s": start, "end_s": end})
            result = model_time_table(metrics, url)
        except (ValueError, OSError, OverflowError, RuntimeError) as problem:
            error = f'<p class="form-error" role="alert">Check the model times and load files. {escape(str(problem))}</p>'
    return f'''
    <form method="get" action="/transient-loads" class="panel setup">
      <input type="hidden" name="name" value="{escape(case.name)}">
      {error}
      <fieldset><legend>Model-time window</legend>
        <p class="path">Duration {plan.duration_s:.7g} s · Time step {plan.time_step_s:.7g} s</p>
        <div class="setup-fields">
          <label>Start time (s)<input name="start_s" type="number" step="any" min="0" required value="{escape(start)}"></label>
          <label>End time (s)<input name="end_s" type="number" step="any" min="0" required value="{escape(end)}"></label>
        </div>
      </fieldset>
      <button class="primary" type="submit">Calculate window loads</button>
    </form>
    {result}''', not error


def model_time_table(report: dict, export_url: str) -> str:
    rows = []
    for key, label, unit in (("force_n", "Force", "N"), ("base_moment_nm", "Base moment", "N·m")):
        for axis, sample in report[key].items():
            limits = "".join(f'<td>{sample[end]["value"]:.6g} <span class="path">'
                             f'({sample[end]["time_s"]:.7g} s)</span></td>' for end in ("minimum", "maximum"))
            rows.append(f'<tr><th scope="row">{label} {axis.upper()} ({unit})</th>'
                        f'<td>{sample["mean"]:.6g}</td>{limits}</tr>')
    first, last = report["sampled_time_range_s"]
    return f'''
    <section class="diagnostics" aria-labelledby="time-load-title">
      <h2 id="time-load-title">Loads in the selected window</h2>
      <p class="path">{first:.7g}–{last:.7g} s · {report["sample_count"]:,} samples</p>
      <div class="panel table-scroll" role="region" aria-label="Load ranges by model time" tabindex="0">
        <table><thead><tr><th scope="col">Load component</th><th scope="col">Mean</th>
          <th scope="col">Minimum (time)</th><th scope="col">Maximum (time)</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table>
      </div>
      <div class="intro-actions">
        <a class="secondary" href="{escape(export_url)}&amp;format=json">Load-window summary JSON</a>
        <a class="secondary" href="{escape(export_url)}&amp;format=csv">Load history CSV</a>
      </div>
    </section>'''
