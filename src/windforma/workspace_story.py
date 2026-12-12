"""Display tributary pressure transfer to structural nodes on the workbench."""

from collections import OrderedDict
from html import escape
import json
from secrets import token_urlsafe
from threading import Lock
from urllib.parse import urlencode

from .building_response import check_attachment_line
from .stl_story_loads import story_load_csv
from . import workspace_frame, workspace_project_response as project_response
from .workspace_story_directions import case_url as direction_url, render_envelopes


STORY_LIMIT = 1024 * 1024
EXPORT_CACHE_BYTES = 16 * 1024 * 1024


def story_export_urls(name: str, key: str, formats) -> dict[str, str]:
    return {extension: "/story-export?" + urlencode({"name": name, "key": key, "format": extension})
            for extension in formats if extension != "schedule"}


class StoryExports:
    def __init__(self):
        self.lock = Lock()
        self.items: OrderedDict[str, tuple[str, dict[str, bytes]]] = OrderedDict()

    def save(self, name: str, report: dict, schedule: bytes | None = None) -> dict[str, str]:
        csv_data = story_load_csv([(name, report)]) if report["conservation"]["matches_pressure_audit"] else None
        return self.save_files(name, report, csv_data, schedule=schedule)

    def save_files(self, name: str, report: dict, csv_data: bytes | None, *,
                   schedule: bytes | None = None, record_type: str = "json") -> dict[str, str]:
        files = {record_type: (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")}
        if csv_data is not None:
            files["csv"] = csv_data
            if schedule is not None:
                files["schedule"] = schedule
        size = sum(map(len, files.values()))
        if size > EXPORT_CACHE_BYTES:
            return {}
        key = token_urlsafe(18)
        with self.lock:
            while (len(self.items) >= 8 or size + sum(len(data) for _, saved in self.items.values()
                                                       for data in saved.values()) > EXPORT_CACHE_BYTES):
                self.items.popitem(last=False)
            self.items[key] = name, files
        urls = story_export_urls(name, key, files)
        if report.get("kind") == "stl_structural_load_cases":
            urls["directions"] = "/story-directions?" + urlencode({"name": name, "key": key})
        if "schedule" in files:
            urls["verify_key"] = key
        return urls

    def get(self, name: str, key: str, extension: str) -> bytes | None:
        with self.lock:
            record = self.items.get(key)
            if record is None or record[0] != name:
                return None
            self.items.move_to_end(key)
            return record[1].get(extension)


def render_story_form(name: str, return_url: str, token: str, *, report: dict | None = None,
                      exports: dict[str, str] | None = None, schedule_name: str = "", error: str = "",
                      study: bool = False, tower: bool = False) -> str:
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    result = ""
    if report is not None:
        renderer = render_study_story_result if study else render_story_result
        result = renderer(report, exports or {})
    if exports and "verify_key" in exports:
        options = []
        if report and not study and report["screening_status"] == "screening_checks_passed":
            try:
                check_attachment_line(report["stories"])
            except ValueError as reason:
                result += f'<p class="path">{escape(str(reason))}.</p>'
            else:
                if len(report["stories"]) <= project_response.MAX_NODES:
                    options.append(("OpenSees frame analysis", "3D moment frame · static, modal and time-history response",
                                    workspace_frame.setup_form(name, exports["verify_key"], token, report["stories"], embedded=True)))
                    options.append(("Stick model response", "One cantilever beam with lumped masses",
                                    project_response.setup_form(name, exports["verify_key"], token, report["stories"], embedded=True)))
                else:
                    result += '<p class="path">Use the response CLI for models with more than 128 nodes.</p>'
        options.append(("Load import check", "Confirm that a structural solver receives exactly these loads", f'''
        <form method="post" action="/structural-import" class="setup">
        <input type="hidden" name="token" value="{escape(token)}"><input type="hidden" name="name" value="{escape(name)}">
        <input type="hidden" name="key" value="{escape(exports["verify_key"])}">
        <p>Import this CSV into a fixed-base frame and compare each story and support
        reaction with the native pressure field. Install the solver from your Windforma checkout with <code>python -m pip install '.[structural]'</code>.</p>
        <button class="secondary" type="submit">Verify in OpenSees</button></form>'''))
        cards = "".join(
            f'<details class="analysis-option panel"{" open" if index == 0 else ""}><summary><span><strong>{title}</strong>'
            f'<small>{note}</small></span></summary>{body}</details>' for index, (title, note, body) in enumerate(options))
        result += (f'<section class="diagnostics" aria-labelledby="structural-heading"><h2 id="structural-heading">Structural analysis</h2>'
                   f'<p>Send these story loads to OpenSees. Each option saves its inputs and results with the case.</p>{cards}</section>')
    heading = "Structural loads by direction" if study else "Story loads"
    label = "Wind direction studies" if study else "Case results"
    action = "/study-story" if study else "/story"
    example_form = f'''
      <form class="setup panel tower-schedule" action="/story" method="post" enctype="multipart/form-data">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="name" value="{escape(name)}">
        <h2>Example story schedule</h2>
        <p>Transfer pressures from this run to four nodes at 5, 15, 25 and 38 m on the example tower.</p>
        <button class="primary" name="tower_schedule" value="1">Use four-story example schedule</button>
      </form>''' if tower else ""
    form = f'''
      <form class="setup{' panel' if report is None else ''}" action="{action}" method="post" enctype="multipart/form-data">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="name" value="{escape(name)}">
        <label>Story intervals and structural nodes CSV<input name="schedule" type="file" accept=".csv" required aria-describedby="story-format"></label>
        <p id="story-format" class="path">Use contiguous story intervals in Windforma model coordinates. The CSV limit is 1 MiB.</p>
        <p class="path csv-columns"><code>id,z_min_m,z_max_m,node_x_m,node_y_m,node_z_m</code></p>
        <button class="primary geometry-submit" type="submit">Calculate story loads</button>
      </form>'''
    form = example_form + form
    if report is not None:
        form = f'<details class="case-inputs panel"><summary>Calculate with a different schedule</summary>{form}</details>'
    schedule = f'<p class="path">Schedule · {escape(schedule_name)}</p>' if schedule_name else ""
    return f'''
      <nav class="case-nav" aria-label="Case navigation"><a href="{escape(return_url)}">← {label}</a></nav>
      <div class="intro detail-intro"><div><h1>{heading}</h1><p class="path">{escape(name)}</p>{schedule}</div></div>
      {result}
      {error_note}
      {form}'''


def story_downloads(exports: dict[str, str]) -> str:
    if not exports:
        return ""
    labels = {"csv": "Structural loads CSV", "json": "Verification record JSON"}
    links = "".join(f'<a class="secondary" href="{escape(exports[extension])}">{label}</a>'
                    for extension, label in labels.items() if extension in exports)
    return f'<div class="intro-actions">{links}</div>'


def render_story_result(report: dict, exports: dict[str, str]) -> str:
    conservation = report["conservation"]
    passed = conservation["matches_pressure_audit"]
    state, badge = ("passed", "Force and moment conservation verified") if passed else ("review", "Review force and moment conservation")
    numerical = "Numerical checks passed" if report["screening_status"] == "screening_checks_passed" else "Review numerical checks"
    rows = []
    for row in report["stories"]:
        positions = ", ".join(f"{value:g}" for value in row["node_xyz_m"])
        loads = "".join(f"<td>{value / 1000:,.3f}</td>" for value in (*row["force_xyz_n"], *row["couple_xyz_nm"]))
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th><td>{positions}</td>{loads}</tr>')
    return f'''
    <section class="diagnostics" aria-labelledby="transfer-result">
      <h2 id="transfer-result">Pressure load transfer</h2>
      <p><span class="status {state}">{badge}</span> · {numerical} · Wind from {report['wind_from_deg']:g}°</p>
      {story_downloads(exports)}
      <div class="panel table-scroll" role="region" aria-label="Story node forces and moments" tabindex="0">
        <table><thead><tr><th scope="col">Story</th><th scope="col">Node X, Y, Z (m)</th>
          <th scope="col">F<sub>x</sub> (kN)</th><th scope="col">F<sub>y</sub> (kN)</th><th scope="col">F<sub>z</sub> (kN)</th>
          <th scope="col">M<sub>x</sub> (kN·m)</th><th scope="col">M<sub>y</sub> (kN·m)</th><th scope="col">M<sub>z</sub> (kN·m)</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table>
      </div>
      <p class="path">Apply the force and moment together at the same node to preserve the facade pressure resultant.</p>
    </section>'''


def render_study_story_result(report: dict, exports: dict[str, str]) -> str:
    base = exports.get("directions")
    envelope = render_envelopes(report, base) if base and "story_envelopes" in report else ""
    rows = []
    for entry in report["load_cases"]:
        status = "Numerical checks passed" if entry["screening_status"] == "screening_checks_passed" else "Review numerical checks"
        case = escape(entry["id"])
        if base:
            case = f'<a href="{escape(direction_url(base, entry["id"]))}">{case}</a>'
        rows.append(f'<tr><th scope="row">{entry["wind_from_deg"]:g}°</th><td>{case}</td>'
                    f'<td>{entry["story_count"]}</td><td>{status}</td></tr>')
    return f'''
    {envelope}
    <section class="diagnostics" aria-labelledby="transfer-result">
      <h2 id="transfer-result">Load cases and exports</h2>
      <p><span class="status passed">Force and moment conservation verified for every direction</span></p>
      {story_downloads(exports)}
      <div class="panel table-scroll" role="region" aria-label="Structural load cases by direction" tabindex="0">
        <table><thead><tr><th scope="col">Wind from</th><th scope="col">Load case</th>
        <th scope="col">Stories</th><th scope="col">Numerical status</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
      <p class="path">Each direction exports its forces and moments as a single load case.</p>
    </section>'''
