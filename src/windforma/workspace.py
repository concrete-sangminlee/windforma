"""Local browser workspace for Windforma case folders."""

from contextlib import nullcontext
import csv
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
from math import isfinite
from os import fstat
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from xml.etree.ElementTree import ParseError

from . import (
    pressure_benchmark, workspace_bar_layout, workspace_beam_design, workspace_column_design, workspace_frame, workspace_joint_design,
    workspace_project_response as project_response,
    workspace_time_history,
)
from .analysis_progress import PROGRESS
from .workspace_benchmark import benchmark_view
from .abl_profile import inlet_profile
from .case import prepare_case
from .comparison_report import comparison_report
from .config import Job, Wind
from .directional_envelope import directional_envelope
from .facade_comparison import COMPARISON_FILE
from .stl_comparison import compare_stl_solves
from .stl_context import CONTEXT_SURFACE
from .stl_context_taps import compare_context_pressure_data
from .stl_direction_envelope import stl_direction_envelope
from .stl_story_loads import collect_story_load_cases, transfer_story_loads_data
from .transient import (
    LES_EXECUTION, LES_PLAN, PLAN_FILE as TRANSIENT_PLAN, SUMMARY_FILE as TRANSIENT_SUMMARY, URANS_EXECUTION, URANS_PLAN,
)
from .transient_force_benchmark import FORCE_DIAGNOSTICS_FILE
from .transient_loads import export_load_series, load_window
from .workspace_compare import MODES, comparison_form, context_pressure_form
from .wind_design import KDS, STANDARDS, wind_design_csv
from .workspace_cladding import (
    COMPONENT_LIMIT, FIELD_LIMIT, ROOF_TITLE, SETUP_TITLE, component_indices, example_setup, render_cladding_setup,
    setup_worksheet, worksheet_fields,
)
from .workspace_design import (
    CLADDING_SETUP_PATH, ROOF_SETUP_PATH, DESIGN_LIMIT, TITLE as DESIGN_TITLE, calculate_worksheet, design_template, render_design,
)
from .workspace_example import (
    EXAMPLE_NAME, EXAMPLE_ROOT, EXAMPLE_SCHEDULE, FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, GUST_HISTORY, GUST_RECORD,
    SEISMIC_MODEL, SEISMIC_RECORD, SEISMIC_RECORDS, SPECTRUM_RECORD, SUITE_RECORD,
    matches_tower_surface, prepare_tower_case, tower_setup_values,
)
from .workspace_force import TITLE as FORCE_DIAGNOSTICS_TITLE, render_force_report
from .workspace_geometry import STL_LIMIT, geometry_upload, inspect_geometry, multipart_upload, render_geometry_form
from .workspace_history import HISTORY_FILE, render_residual_history, residual_history_preview
from .workspace_offline import pressure_report
from .workspace_runs import STL_MESH_REPORT, STL_PREPARATION, LocalRuns, record_workspace_box
from .workspace_setup import (
    STL_SETUP_FIELDS, duplicate_case_form, duplicate_workspace_case, prepare_workspace_stl, setup_form, setup_job,
)
from .workspace_story import STORY_LIMIT, StoryExports, render_story_form, render_study_story_result, story_export_urls
from .workspace_story_directions import render_direction, selected_csv
from .workspace_shell import icon, mark_current, render_error, render_page
from .workspace_static import ASSETS, STATIC_TYPES, static_asset, static_url
from .workspace_studio import render_studio
from .workspace_surface import live_surface, surface_scene
from .workspace_system import render_system
from .system_check import describe, resolve_launcher
from .building_response import response_csv
from .workspace_response import response_view
from .drift_check import DriftLimitError, with_drift_check
from .response_comparison import compare_responses, read_record
from .workspace_response_comparison import comparison_url, comparison_view
from .workspace_structural import TITLE as IMPORT_TITLE, render_structural_import, run_structural_import
from .workspace_studies import DirectionStudy, named_study, prepare_workspace_study, read_study, render_new_study, study_library
from .workspace_tap_bands import TITLE as TAP_BANDS_TITLE, render_tap_bands
from .workspace_taps import TAP_LIMIT, render_tap_form, tap_report
from .workspace_transient import model_time_form, requested_window
from .workspace_validation import TITLE as VALIDATION_TITLE, render_validation, validation_csv
from .workspace_view import PRESSURE_FILENAME, pressure_preview, preview_surface, render_shape_preview, shape_preview
from .wind_record import MAX_BYTES as WIND_RECORD_LIMIT, analyze_wind_record
from .wind_coherence import analyze_coherence
from .workspace_coherence import coherence_form
from .workspace_wind_record import record_form
from .workspace_yplus import wall_range_form


DOWNLOAD_TYPES = {"json": "application/json", "csv": "text/csv", "dxf": "image/vnd.dxf"}
REPORTS = (
    ("stl-summary.json", "STL building"),
    ("abl-summary.json", "Empty atmospheric boundary layer"),
    ("summary.json", "Rectangular"),
)
TRANSIENT_GEOMETRY = "Rectangular · transient"
TRANSIENT_STL_GEOMETRY = "STL building · transient"
REPORT_LIMIT = 1024 * 1024
PAGE_SIZE = 40
STATUS_LABELS = {
    "passed": "Numerical checks passed", "review": "Review numerical checks", "unavailable": "Review report",
    "meshed": "Mesh checked", "prepared": "Inputs ready",
    "transient_complete": "Transient run complete", "transient_pending": "Awaiting transient results",
}
PATCH_LABELS = {
    "ground": "Ground", "building": "Target building", "context": "Surroundings", "roof": "Roof",
    "east": "East facade", "west": "West facade", "north": "North facade", "south": "South facade",
}
EXPORTS = {
    "facade_pressure.csv": "Facade pressure",
    "building_pressure.csv": "Target building pressure",
    "context_pressure.csv": "Surroundings pressure",
    "convergence.csv": "Convergence history",
    "summary.json": "Run summary",
    "stl-summary.json": "Run summary",
    "abl-summary.json": "Atmospheric boundary layer summary",
    "ground-map.json": "Source roughness raster",
    "ground-faces.csv": "Ground face mapping",
    TRANSIENT_SUMMARY: "Transient run summary",
    TRANSIENT_PLAN: "Model-time plan",
    FORCE_DIAGNOSTICS_FILE: "Pressure force diagnostics",
    "inputs.json": "Case inputs",
    "geometry-import.json": "Original STL and coordinate transform",
    "target-transform.json": "Target building transform",
    STL_MESH_REPORT: "Mesh check report",
}
EXAMPLE_EXPORTS = {"response-model.json": "Cantilever model inputs", "building-response.json": "Building response verification",
                   "story-loads.csv": "Structural load transfer", "structural-import.json": "OpenSees import verification",
                   "trapezoid-stories.csv": "Node schedule", "directional-story-loads.csv": "Directional structural loads",
                   "directional-story-loads.json": "Directional story verification"}


@dataclass(frozen=True)
class CaseEntry:
    name: str
    geometry: str
    status: str


def is_case_file(path: Path) -> bool:
    return not path.is_symlink() and path.is_file()


def read_report(path: Path) -> dict:
    try:
        with path.open("rb") as stream:
            raw = stream.read(REPORT_LIMIT + 1)
        if len(raw) > REPORT_LIMIT:
            return {}
        report = json.loads(raw)
        if isinstance(report, dict) and report.get("schema_version") == 1:
            return report
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def case_status(report: dict) -> str:
    screening = report.get("screening_status", field(report, "quality", "status"))
    if screening == "screening_checks_passed":
        return "passed"
    if isinstance(screening, str) and screening:
        return "review"
    return "unavailable"


def is_case_folder(folder: Path) -> bool:
    try:
        return (not folder.name.startswith(".") and not folder.is_symlink() and folder.is_dir()
                and is_case_file(folder / "inputs.json"))
    except PermissionError:
        return False


def named_case_folder(root: Path, name: str) -> Path | None:
    if not name or name.startswith(".") or "\x00" in name or Path(name).name != name:
        return None
    folder = root / name
    return folder if is_case_folder(folder) else None


def load_case(folder: Path) -> tuple[CaseEntry, dict] | None:
    if not is_case_folder(folder):
        return None
    if is_case_file(folder / TRANSIENT_SUMMARY):
        report = read_report(folder / TRANSIENT_SUMMARY)
        status = "transient_complete" if report.get("kind") in (URANS_EXECUTION, LES_EXECUTION) else "unavailable"
        geometry = TRANSIENT_STL_GEOMETRY if report.get("geometry") == "stl" else TRANSIENT_GEOMETRY
        return CaseEntry(folder.name, geometry, status), report
    if is_case_file(folder / TRANSIENT_PLAN):
        report = read_report(folder / TRANSIENT_PLAN)
        status = "transient_pending" if report.get("kind") in (URANS_PLAN, LES_PLAN) else "unavailable"
        geometry = TRANSIENT_STL_GEOMETRY if report.get("geometry") == "stl" else TRANSIENT_GEOMETRY
        return CaseEntry(folder.name, geometry, status), {"plan": report}
    for filename, geometry in REPORTS:
        if is_case_file(folder / filename):
            report = read_report(folder / filename)
            return CaseEntry(folder.name, geometry, case_status(report)), report
    if is_case_file(folder / "stl-checked-mesh.json"):
        mesh = folder / STL_MESH_REPORT
        return CaseEntry(folder.name, "STL building", "meshed"), read_report(mesh) if is_case_file(mesh) else {}
    if is_case_file(folder / "stl-mesh.json"):
        return CaseEntry(folder.name, "STL building", "prepared"), {}
    if is_case_file(folder / ".windforma-empty-abl"):
        return CaseEntry(folder.name, "Empty atmospheric boundary layer", "prepared"), {}
    if is_case_file(folder / "run-openfoam.sh"):
        return CaseEntry(folder.name, "Rectangular", "prepared"), {}
    return CaseEntry(folder.name, "Unknown type", "prepared"), {}


def case_folders(root: Path) -> list[Path]:
    return sorted((folder for folder in root.iterdir() if is_case_folder(folder)),
                  key=lambda path: (path.name.casefold(), path.name))


def scan_cases(folders: list[Path]) -> list[CaseEntry]:
    return [case[0] for folder in folders if (case := load_case(folder)) is not None]


def status_badge(entry: CaseEntry) -> str:
    return f'<span class="status {entry.status}">{STATUS_LABELS[entry.status]}</span>'


def since_iteration(query: dict) -> int:
    values = query.get("since", ["0"])
    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit() or len(values[0]) > 12:
        raise ValueError("unexpected iteration cursor")
    return int(values[0])


def sample_iteration(query: dict) -> int | None:
    values = query.get("live")
    if values is None:
        return None
    text = values[0] if len(values) == 1 else ""
    if not text.isascii() or not text.isdigit() or len(text) > 12 or query.get("values", ["1"]) != ["1"]:
        raise ValueError("unexpected live sample")
    return int(text)


def case_url(name: str, study: str | None = None) -> str:
    data = {"name": name}
    if study is not None:
        data["study"] = study
    return "/case?" + urlencode(data, errors="surrogatepass")


def listing_query(search: str, status: str, page: int) -> str:
    values = (("q", search), ("status", status), ("page", str(page) if page != 1 else ""))
    return urlencode([(key, value) for key, value in values if value], errors="surrogatepass")


def listing_url(search: str, status: str, page: int) -> str:
    query = listing_query(search, status, page)
    return f"/?{query}" if query else "/"


def listing_options(query: dict) -> tuple[str, str, int]:
    search = query.get("q", [""])[0]
    status = query.get("status", [""])[0]
    page = query.get("page", ["1"])[0]
    if len(search) > 160 or status not in ("", *STATUS_LABELS) or not page.isascii() or not page.isdecimal():
        raise ValueError("invalid case filter or page")
    index = int(page)
    if index < 1:
        raise ValueError("case page must be positive")
    return search, status, index


def render_workspace(root: Path, search: str = "", status: str = "", page: int = 1) -> str:
    folders = case_folders(root)
    keyword = search.strip().casefold()
    matches = [folder for folder in folders if keyword in folder.name.casefold()] if keyword else folders
    filtered = [entry for entry in scan_cases(matches) if entry.status == status] if status else None
    total_matches = len(matches) if filtered is None else len(filtered)
    page_count = max(1, (total_matches + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, page_count)
    start = (page - 1) * PAGE_SIZE
    window = slice(start, start + PAGE_SIZE)
    visible = scan_cases(matches[window]) if filtered is None else filtered[window]
    context = listing_query(search, status, page)
    context_suffix = f"&amp;{escape(context)}" if context else ""
    if visible:
        rows = "".join(
            f'<tr><th scope="row"><a href="{case_url(entry.name)}{context_suffix}">'
            f'{escape(entry.name)}</a></th>'
            f'<td>{entry.geometry}</td><td>{status_badge(entry)}</td></tr>'
            for entry in visible
        )
        cases = (
            '<table><caption class="visually-hidden">Cases</caption><thead><tr>'
            '<th scope="col">Case</th><th scope="col">Case type</th><th scope="col">Status</th>'
            f'</tr></thead><tbody>{rows}</tbody></table>'
        )
    elif folders:
        cases = '<p class="empty">No cases match the filters. <a href="/">Clear filters</a></p>'
    else:
        cases = '<p class="empty">Saved runs appear here. Create a case or open the solved example above.</p>'
    filters = ""
    if folders:
        options = ['<option value="">All statuses</option>']
        for value, label in STATUS_LABELS.items():
            selected = " selected" if value == status else ""
            options.append(f'<option value="{value}"{selected}>{label}</option>')
        filters = f'''
        <form action="/" role="search" aria-label="Search cases" class="filters">
          <label>Case name <input type="search" name="q" maxlength="160" value="{escape(search)}"></label>
          <label>Status <select name="status">{"".join(options)}</select></label>
          <button type="submit">Search</button>
        </form>'''
    total = f"{total_matches:,} / {len(folders):,}" if keyword or status else f"{total_matches:,}"
    pager = ""
    if page_count > 1:
        previous = f'<a href="{escape(listing_url(search, status, page - 1))}" rel="prev">← Previous</a>' if page > 1 else ""
        following = (f'<a href="{escape(listing_url(search, status, page + 1))}" rel="next">Next →</a>'
                     if page < page_count else "")
        pager = (f'<nav class="pager" aria-label="Case pages">{previous}<span aria-current="page">'
                 f'{page:,} / {page_count:,} pages</span>{following}</nav>')
    sample_image = static_url("example-scene.webp")
    cards = "".join(
        f'<a class="card" href="{url}"><span class="card-icon">{icon(symbol, 20)}</span><h2>{title}</h2><p>{text}</p>'
        f'<span class="card-foot">{action} {icon("arrow", 15)}</span></a>'
        for url, symbol, title, text, action in (
            ("/new", "new", "Rectangular building", "Set width, depth, height and wind, then mesh and solve in OpenFOAM.", "Create case"),
            ("/new-stl", "stl", "Imported geometry", "Check an STL building with optional surroundings and run it.", "Import STL"),
            ("/example/frame-analysis", "frame", "Structural frame", "Apply CFD story loads to an OpenSees moment frame.", "Open frame analysis"),
            ("/time-history", "history", "Time history", "Shake a frame with an earthquake record or gusting wind, step by step.", "Start a time history"),
            ("/wind-design", "design", "Design wind", "Turn site wind inputs into profile, cladding and roof pressures.", "Open wind design"),
        ))
    return render_page("Cases", f'''
    <section class="start-hero" aria-labelledby="workspace-heading">
      <div class="start-copy">
        <p class="eyebrow">Building wind workbench</p>
        <h1 id="workspace-heading">From wind flow to structural response</h1>
        <p>Run the wind flow in OpenFOAM, inspect facade pressures in 3D, and carry story loads into an OpenSees frame analysis.</p>
        <div class="intro-actions">
          <a class="primary" href="/new">Create case</a>
          <a class="secondary" href="/new-stl">Import STL</a>
        </div>
        <ol class="pipeline" aria-label="Workflow">
          <li><strong>OpenFOAM</strong> wind flow</li><li>Surface pressure</li><li>Story loads</li>
          <li><strong>OpenSees</strong> frame response</li></ol>
      </div>
      <a class="example-card" href="/example">
        <img src="{sample_image}" alt="" width="720" height="400" fetchpriority="high">
        <span><strong>Open solved example</strong><small>3D pressures, convergence, story loads and frame response</small></span>
        <span class="example-arrow" aria-hidden="true"></span>
      </a>
    </section>
    <section aria-label="Start a task" class="card-grid">{cards}</section>
    <section class="case-library" aria-labelledby="library-heading">
      <div class="library-heading">
        <div><h2 id="library-heading">Saved cases</h2><p class="path">{escape(str(root))}</p></div>
        <div class="intro-actions"><a class="secondary" href="/studies">Wind direction studies</a>
          <a class="secondary" href="/geometry">Check STL</a></div>
      </div>
      {filters}
      <p class="count">{total} cases</p>
      <div class="panel table-scroll">{cases}</div>
      {pager}
    </section>''')


def render_studies(root: Path) -> str:
    rows = []
    for study in study_library(root):
        name = study.directory.name
        url = case_url(name).replace("/case?", "/study?", 1)
        rows.append(f'<tr><th scope="row"><a href="{url}">{escape(name)}</a></th>'
                    f'<td>{study.geometry}</td><td>{len(study.cases):,} directions</td></tr>')
    table = ('<table><thead><tr><th scope="col">Study</th><th scope="col">Case type</th>'
             f'<th scope="col">Directions</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')
    body = table if rows else '<p class="empty">This folder has no wind direction studies.</p>'
    return render_page("Wind direction studies", f'''
      <nav class="case-nav" aria-label="Study navigation"><a href="/">← Cases</a></nav>
      <div class="intro detail-intro"><div><h1>Wind direction studies</h1><p class="path">{escape(str(root))}</p></div></div>
      <p><a class="secondary" href="/story-directions?example=1">Explore the solved tower wind directions</a></p>
      <section class="panel" aria-label="Wind direction studies">{body}</section>''')


def render_study(study: DirectionStudy, runs: LocalRuns, token: str, error: str = "") -> str:
    with runs.unchanged():
        return study_page(study, runs, token, error)


def study_page(study: DirectionStudy, runs: LocalRuns, token: str, error: str) -> str:
    rows = []
    reported = passed = 0
    cases = [(name, angle, load_case(study.directory / name)) for name, angle in study.cases]
    solved = sum(case is not None and case[0].status in ("passed", "review") for _, _, case in cases)
    solving = runs.study_progress(study.directory.name, solved, len(cases)).get("series")
    for name, angle, case in cases:
        if case is not None:
            entry, _ = case
            reported += entry.status in ("passed", "review")
            passed += entry.status == "passed"
            status = '<span class="status running">Solving now</span>' if name == solving else status_badge(entry)
            case_link = escape(case_url(name, study.directory.name))
            label = f'<a href="{case_link}">{name}</a>'
        else:
            status = '<span class="status unavailable">Review case</span>'
            label = name
        rows.append(f'<tr><th scope="row">{angle:g}°</th><td>{label}</td><td>{status}</td></tr>')
    title = study.directory.name
    actions = []
    if reported == len(study.cases):
        url = case_url(title).replace("/case?", "/study-loads?", 1)
        actions.append(f'<a class="secondary" href="{url}">Compare loads by direction</a>')
        if study.imported:
            url = case_url(title).replace("/case?", "/study-story?", 1)
            actions.append(f'<a class="secondary" href="{url}">Structural loads by direction</a>')
    links = f'<div class="intro-actions study-actions">{"".join(actions)}</div>' if actions else ""
    study_url = case_url(title).replace("/case?", "/study?", 1)
    controls = runs.study_controls(study.directory, token, reported, len(study.cases), study_url)
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return render_page(title, f'''
      <nav class="case-nav" aria-label="Study navigation"><a href="/studies">← Wind direction studies</a></nav>
      <div class="intro detail-intro"><div><h1>{escape(title)}</h1><p class="path">{study.geometry}</p></div></div>
      <p class="count">{reported:,} / {len(study.cases):,} directions solved · {passed:,} passed numerical checks</p>
      {alert}
      {controls}
      {links}
      <section class="panel" aria-label="Status by direction">
        <table><thead><tr><th scope="col">Wind from</th><th scope="col">Case</th>
          <th scope="col">Status</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </section>''')


def render_study_loads(study: DirectionStudy) -> str:
    name = study.directory.name
    back = case_url(name).replace("/case?", "/study?", 1)
    try:
        report = (stl_direction_envelope(study.directory, saved_only=True) if study.imported
                  else directional_envelope(study.directory))
        gap = report["angular_coverage"]["widest_gap"]["gap_deg"]
        quantities = (("Along-wind force", "along_wind_force_n", "kN"), ("Crosswind force", "cross_wind_force_n", "kN"),
                      ("Overturning moment", "overturning_moment_nm", "kN·m"), ("Torsion", "base_torsion_nm", "kN·m"))
        extremes = []
        for label, key, unit in quantities:
            limits = report["envelope"][key]
            values = "".join(f'<td>{item["value"] / 1000:,.3f} {unit} <span class="count">({item["wind_from_deg"]:g}°)</span></td>'
                             for item in (limits["min"], limits["max"]))
            extremes.append(f'<tr><th scope="row">{label}</th>{values}</tr>')
        angles = []
        for sample in report["samples"]:
            case = sample["case"]
            url = escape(case_url(case, name))
            status = "Pass" if sample["screening_status"] == "screening_checks_passed" else "Review"
            values = "".join(f'<td>{sample["loads"][key] / 1000:,.3f}</td>' for _, key, _ in quantities)
            angles.append(f'<tr><th scope="row"><a href="{url}">{sample["wind_from_deg"]:g}°</a></th>{values}<td>{status}</td></tr>')
        body = f'''
          <p class="count">{len(angles)} directions solved · {report['screening_pass_count']} passed numerical checks · largest gap {gap:g}°</p>
          <section class="panel geometry-bounds" aria-label="Load ranges">
            <table><caption>Extrema across simulated directions</caption><thead><tr><th scope="col">Metric</th>
              <th scope="col">Minimum (direction)</th><th scope="col">Maximum (direction)</th></tr></thead>
              <tbody>{"".join(extremes)}</tbody></table>
          </section>
          <div class="panel table-scroll" role="region" aria-label="Loads by direction" tabindex="0">
            <table><thead><tr><th scope="col">Direction</th><th scope="col">Along-wind (kN)</th><th scope="col">Crosswind (kN)</th>
              <th scope="col">Overturning (kN·m)</th><th scope="col">Torsion (kN·m)</th><th scope="col">Numerical check</th></tr></thead>
              <tbody>{"".join(angles)}</tbody></table>
          </div>'''
    except (KeyError, OSError, TypeError, ValueError) as error:
        body = f'<p class="form-error" role="alert">Unable to read directional loads. {escape(str(error))}</p>'
    return render_page("Compare loads by direction", f'''
      <nav class="case-nav" aria-label="Study navigation"><a href="{back}">← Wind direction studies</a></nav>
      <div class="intro detail-intro"><div><h1>Compare loads by direction</h1><p class="path">{escape(name)}</p></div></div>
      {body}''')


def field(report: dict, *keys: str):
    value = report
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def format_metric(value, unit: str, divisor: float, decimals: int | None) -> str | None:
    if not is_finite_number(value):
        return None
    formatted = f'{value / divisor:,.7g}' if decimals is None else f'{value / divisor:,.{decimals}f}'
    return f'{formatted}<small>{unit}</small>' if unit else formatted


def numeric_values(value, expected: int | None = None) -> list:
    if not isinstance(value, list) or (expected is not None and len(value) != expected):
        return []
    return value if all(is_finite_number(item) and item >= 0 for item in value) else []


def is_finite_number(value) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def render_numerical_checks(report: dict) -> str:
    quality = report.get("quality")
    if not isinstance(quality, dict):
        return ""
    residuals = quality.get("last_initial_residuals")
    residual_entries = residuals.values() if isinstance(residuals, dict) else ()
    residual_values = numeric_values(list(residual_entries))
    forces = numeric_values(quality.get("force_coefficient_ranges_xyz"), 3)
    moments = numeric_values(quality.get("moment_coefficient_ranges_xyz"), 3)
    checks = (
        ("Maximum initial residual", max(residual_values, default=None), quality.get("residual_limit"), ".3g", False),
        ("Maximum force coefficient range", max(forces, default=None), quality.get("relative_load_variation_limit"), ".3g", False),
        ("Maximum moment coefficient range", max(moments, default=None), quality.get("relative_load_variation_limit"), ".3g", False),
        ("Iterations in load check", quality.get("load_window_samples"),
         quality.get("required_load_window_samples"), ".0f", True),
    )
    rows = []
    for label, actual, limit, precision, exact_match in checks:
        if not is_finite_number(actual) or not is_finite_number(limit):
            continue
        comparison = "=" if exact_match else "≤"
        passed = actual == limit if exact_match else actual <= limit
        state, badge = ("passed", "Pass") if passed else ("review", "Review")
        rows.append(f'<tr><th scope="row">{label}</th><td>{actual:{precision}}</td>'
                    f'<td>{comparison} {limit:{precision}}</td><td><span class="status {state}">{badge}</span></td></tr>')
    bounding = field(quality, "turbulence_bounding", "fields")
    window = field(quality, "turbulence_bounding", "window_iterations")
    if isinstance(bounding, dict) and type(window) is int and window > 0:
        for variable, name in (("k", "k"), ("epsilon", "ε"), ("omega", "ω")):
            count = field(bounding, variable, "iterations_with_negative_minimum")
            if type(count) is not int or not 0 <= count <= window:
                continue
            state, badge = ("review", "Review") if count else ("passed", "Pass")
            rows.append(f'<tr><th scope="row">Negative {name} before solver bounding</th>'
                        f'<td>{count} of {window} iterations</td><td>0 iterations</td>'
                        f'<td><span class="status {state}">{badge}</span></td></tr>')
    if not rows:
        return ""
    return f'''
    <section class="diagnostics" aria-labelledby="diagnostics-heading">
      <h2 id="diagnostics-heading">Numerical checks</h2>
      <div class="panel"><table>
        <thead><tr><th scope="col">Metric</th><th scope="col">Computed value</th>
          <th scope="col">Criterion</th><th scope="col">Result</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table></div>
    </section>'''


def render_mesh_metric_table(title: str, anchor: str, source: dict, values: tuple) -> str:
    rows = "".join(
        f'<tr><th scope="row">{label}</th><td>{display}</td></tr>'
        for label, key, unit, decimals in values
        if (display := format_metric(source.get(key), unit, 1, decimals)) is not None
    )
    if not rows:
        return ""
    return f'''
    <section class="diagnostics" aria-labelledby="{anchor}">
      <h2 id="{anchor}">{title}</h2>
      <div class="panel">
        <table><thead><tr><th scope="col">Metric</th><th scope="col">Computed value</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </section>'''


def render_wall_layer_checks(report: dict) -> str:
    coverage = field(report, "wall_layer_coverage")
    if coverage is None:
        coverage = field(report, "mesh", "wall_layer_coverage")
    if not isinstance(coverage, dict):
        return ""
    return render_mesh_metric_table("Wall-layer retention", "wall-layer-checks", coverage, (
        ("Requested layer cells", "requested_layer_cells", "", 0),
        ("Retained layer cells", "retained_layer_cells", "", 0),
        ("Layer cell retention", "cell_coverage_percent", "%", 1),
        ("Wall faces extruded in final pass", "last_reported_face_coverage_percent", "%", 1),
    ))


def render_mesh_checks(report: dict) -> str:
    mesh = field(report, "mesh")
    mesh = mesh if isinstance(mesh, dict) else report
    quality = field(mesh, "mesh_quality")
    if not isinstance(quality, dict):
        return ""
    measured = {**quality, "removed_volume_error_percent": mesh.get("removed_volume_error_percent")}
    return render_mesh_metric_table("OpenFOAM mesh diagnostics", "mesh-checks", measured, (
        ("Maximum non-orthogonality", "max_non_orthogonality_deg", "°", 2),
        ("Mean non-orthogonality", "mean_non_orthogonality_deg", "°", 2),
        ("Maximum aspect ratio", "max_aspect_ratio", "", 2),
        ("Maximum skewness", "max_skewness", "", 3),
        ("Minimum cell volume", "min_cell_volume_m3", "m³", None),
        ("Equivalent mean cell length", "equivalent_cell_size_m", "m", None),
        ("Relative error in excluded solid volume", "removed_volume_error_percent", "%", 2),
    ))


def render_wall_y_plus(report: dict) -> str:
    patches = field(report, "wall_y_plus")
    if not isinstance(patches, dict):
        return ""
    rows = []
    for patch, values in patches.items():
        readings = [field(values, name) for name in ("min", "mean", "max")]
        if all(is_finite_number(value) for value in readings):
            cells = "".join(f'<td>{format_metric(value, "", 1, None)}</td>' for value in readings)
            rows.append(f'<tr><th scope="row">{escape(PATCH_LABELS.get(patch, patch))}</th>{cells}</tr>')
    if not rows:
        return ""
    return f'''
    <section class="diagnostics" aria-labelledby="wall-yplus-checks">
      <h2 id="wall-yplus-checks">Wall y⁺</h2>
      <div class="panel table-scroll" role="region" aria-label="Final y⁺ by wall patch" tabindex="0">
        <table><thead><tr><th scope="col">Wall patch</th><th scope="col">Minimum</th>
          <th scope="col">Mean</th><th scope="col">Maximum</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </section>'''


def render_facade_pressures(report: dict) -> str:
    facades = field(report, "facade_pressure")
    if not isinstance(facades, dict):
        return ""
    rows = []
    for name, readings in facades.items():
        values = [field(readings, key) for key in ("area_m2", "cp_min", "cp_area_weighted", "cp_max")]
        if all(is_finite_number(value) for value in values):
            cells = "".join(f'<td>{format_metric(value, "", 1, None)}</td>' for value in values)
            rows.append(f'<tr><th scope="row">{escape(PATCH_LABELS.get(name, name))}</th>{cells}</tr>')
    if not rows:
        return ""
    return f'''
    <section class="diagnostics" aria-labelledby="facade-pressures">
      <h2 id="facade-pressures">Facade and roof pressure coefficients</h2>
      <div class="panel table-scroll" role="region" aria-label="Steady pressure coefficients by surface" tabindex="0">
        <table><thead><tr><th scope="col">Surface</th><th scope="col">Area (m²)</th><th scope="col">Minimum Cp</th>
          <th scope="col">Area-weighted mean Cp</th><th scope="col">Maximum Cp</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </section>'''


def render_inlet_preview(wind: Wind) -> str:
    velocity = wind.inlet_velocity_profile or ()
    energy = wind.inlet_tke_profile or ()
    if not velocity and not energy:
        return ""
    heights = sorted({wind.reference_height_m, *(height for height, _ in velocity + energy)})
    if len(heights) > 12:
        heights = sorted({wind.reference_height_m, *(heights[index * (len(heights) - 1) // 11] for index in range(12))})
    profile = inlet_profile(wind, heights)
    velocity_note = (f'Velocity profile ({len(velocity):,} points) · {velocity[0][0]:.6g}–{velocity[-1][0]:.6g} m · '
                     f'Reference speed scale {profile["velocity_profile_scale"]:.6g}×'
                     if velocity else 'Log-law velocity profile')
    energy_note = (f'Turbulent kinetic energy profile ({len(energy):,} points) · {energy[0][0]:.6g}–{energy[-1][0]:.6g} m'
                   if energy else 'Neutral atmospheric boundary layer turbulence')
    rows = "".join(f'<tr><th scope="row">{row["height_m"]:.6g}</th><td>{row["mean_speed_m_s"]:.6g}</td>'
                   f'<td>{row["k_m2_s2"]:.6g}</td></tr>' for row in profile["samples"])
    return f'''
    <div class="inlet-preview">
      <p class="path">{velocity_note} · {energy_note}. Outside the table height range, the nearest endpoint value applies.</p>
      <div class="table-scroll" tabindex="0" role="region" aria-labelledby="inlet-preview-caption"><table>
        <caption id="inlet-preview-caption">Inlet conditions at selected heights</caption>
        <thead><tr><th scope="col">Height (m)</th><th scope="col">Applied mean speed (m/s)</th>
          <th scope="col">Applied turbulent kinetic energy (m²/s²)</th></tr></thead><tbody>{rows}</tbody>
      </table></div>
    </div>'''


def render_ground_roughness(report: dict) -> str:
    terrain = report.get("ground_roughness")
    if report.get("kind") != "empty_abl" or not isinstance(terrain, dict):
        return ""
    grid = terrain.get("preview_max_z0_m_south_to_north")
    low, high = terrain.get("min_z0_m"), terrain.get("max_z0_m")
    if not (is_finite_number(low) and is_finite_number(high) and 0 < low <= high
            and isinstance(grid, list) and 0 < len(grid) <= 24 and isinstance(grid[0], list)
            and 0 < len(grid[0]) <= 24):
        return ""
    height, width, stride = (terrain.get(k) for k in ("rows", "columns", "preview_stride_cells"))
    if (not all(type(v) is int and 0 < v <= 1_000_000 for v in (height, width, stride))
            or (height + stride - 1) // stride != len(grid) or (width + stride - 1) // stride != len(grid[0])):
        return ""
    tiles = []
    for index, row in enumerate(grid):
        if not isinstance(row, list) or len(row) != len(grid[0]):
            return ""
        tile_h = min(stride, height - index * stride)
        y = height - index * stride - tile_h
        for col, value in enumerate(row):
            if value is None:
                continue
            if not is_finite_number(value) or not low <= value <= high:
                return ""
            band = round(4 * ((value - low) / (high - low))) if high > low else 0
            x = col * stride
            tile_w = min(stride, width - x)
            tiles.append(f'<rect class="terrain-z{band}" x="{x}" y="{y}" width="{tile_w}" height="{tile_h}">'
                         f'<title>Maximum z₀ {value:g} m</title></rect>')
    details = []
    for key, label, unit in (("source", "Source", ""), ("version", "Map version", ""), ("crs", "Projected CRS", ""),
                             ("cell_size_m", "Raster cell width", " m"), ("case_to_grid_deg", "Case rotation", "°"),
                             ("ground_faces", "Mapped ground faces", ""), ("sampled_cells", "Occupied raster cells", "")):
        value = terrain.get(key)
        if isinstance(value, str) or is_finite_number(value):
            details.append(f"<div><dt>{label}</dt><dd>{escape(str(value))}{unit}</dd></div>")
    for key, label in (("case_origin_en_m", "Case origin (E, N)"), ("southwest_en_m", "Raster corner (E, N)")):
        pair = terrain.get(key)
        if isinstance(pair, list) and len(pair) == 2 and all(map(is_finite_number, pair)):
            details.append(f"<div><dt>{label}</dt><dd>{pair[0]:,.2f}, {pair[1]:,.2f} m</dd></div>")
    key = (f'<span><i class="terrain-z0"></i>{low:g} m</span>' +
           (f'<span><i class="terrain-z4"></i>{high:g} m</span>' if low < high else "") +
           '<span><i class="terrain-empty"></i>No sampled face</span>')
    return f'''<section class="diagnostics terrain" id="case-terrain" aria-labelledby="terrain-heading" tabindex="-1">
      <h2 id="terrain-heading">Ground roughness</h2><div class="terrain-layout"><figure>
      <div class="terrain-axis">North ↑</div><svg class="terrain-grid" viewBox="0 0 {width} {height}" role="img"
        aria-label="Mapped ground roughness, north up, ranging from {low:g} to {high:g} metres">
        <defs><pattern id="terrain-mask" width="6" height="6" patternUnits="userSpaceOnUse"
          patternTransform="scale({max(width,height)/400:g})"><rect class="terrain-mask-fill" width="6" height="6" fill="#f6f7f8"/>
          <path class="terrain-mask-line" d="M-1 1L1 -1M0 6L6 0M5 7L7 5" stroke="#d8dcde" fill="none"/></pattern></defs>
        <rect width="{width}" height="{height}" fill="url(#terrain-mask)"/>{"".join(tiles)}</svg><div class="terrain-key">{key}</div>
      <figcaption>Maximum assigned z₀ per block of up to {stride} × {stride} raster cells.
      The face mapping CSV gives each native wall value.</figcaption></figure>
      <dl class="terrain-facts">{"".join(details)}</dl></div></section>'''


def render_case_inputs(folder: Path, expanded: bool, *, transient: bool = False) -> str:
    try:
        job = Job.read_case(folder)
        building, wind, solver = job.building, job.wind, job.solver
        fields = (
            ("East–west width", building.width_m, "m"), ("North–south depth", building.depth_m, "m"),
            ("Building height", building.height_m, "m"), ("Wind from", wind.from_deg, "°"),
            ("Reference mean speed", wind.reference_speed_m_s, "m/s"), ("Reference height", wind.reference_height_m, "m"),
            ("Inlet roughness length", wind.roughness_length_m, "m"),
            *((("Ground roughness length", wind.effective_ground_roughness_length_m, "m"),)
              if not is_case_file(folder / "ground-map.json") else ()),
            ("Air density", wind.air_density_kg_m3, "kg/m³"),
            ("Reference dynamic pressure", wind.dynamic_pressure_pa, "Pa"),
            ("Upstream clearance", job.domain.upstream_h, "H"), ("Downstream clearance", job.domain.downstream_h, "H"),
            ("Lateral clearance", job.domain.lateral_h, "H"), ("Clearance above roof", job.domain.above_roof_h, "H"),
            ("Cells per building height", solver.cells_per_height, ""),
            ("MPI ranks", solver.ranks, ""),
        )
        if not transient:
            fields += (("Iterations", solver.iterations, ""),)
        mesh_path = folder / "stl-mesh.json"
        if is_case_file(mesh_path):
            mesh = read_report(mesh_path)
            for key, label in (("refinement_level", "Target surface refinement level"),
                               ("context_refinement_level", "Surroundings surface refinement level")):
                value = mesh.get(key)
                if type(value) is int and value >= 0:
                    fields += ((label, value, ""),)
            wake = field(mesh, "wake_refinement", "refinement_level")
            if type(wake) is int and wake >= 0:
                fields += (("Wake refinement level", wake, ""),)
            wall_distance = field(mesh, "near_wall_refinement", "distance_m")
            wall_level = field(mesh, "near_wall_refinement", "level")
            if is_finite_number(wall_distance) and type(wall_level) is int:
                fields += (("Target wall refinement distance", wall_distance, "m"), ("Near-wall refinement level", wall_level, ""))
            for key, label, unit in (("count", "Requested wall layers", ""), ("first_layer_m", "First-layer thickness", "m"),
                                     ("expansion_ratio", "Layer expansion ratio", "")):
                value = field(mesh, "wall_layers", key)
                if is_finite_number(value):
                    fields += ((label, value, unit),)
        rows = "".join(f'<div><dt>{label}</dt><dd>{value:,.7g} {unit}</dd></div>' for label, value, unit in fields)
        body = f'<dl>{rows}</dl>{render_inlet_preview(wind)}'
    except (OSError, ValueError, OverflowError, RecursionError):
        body = '<p class="empty">Unable to read the case inputs. Check the case input JSON.</p>'
    open_attribute = ' open' if expanded else ''
    return f'<details class="case-inputs panel"{open_attribute}><summary>Case inputs</summary>{body}</details>'


def render_case(root: Path, name: str, runs: LocalRuns | None = None, token: str = "", error: str = "", *,
                return_url: str = "/", study: str | None = None, example: bool = False, saved_responses: str = "") -> str | None:
    with runs.unchanged() if runs is not None else nullcontext():
        return case_page(root, name, runs, token, error, return_url, study, example, saved_responses)


def case_page(root: Path, name: str, runs: LocalRuns | None, token: str, error: str, return_url: str, study: str | None,
              example: bool, saved_responses: str) -> str | None:
    folder = named_case_folder(root, name)
    case = load_case(folder) if folder is not None else None
    if case is None:
        return None
    entry, report = case
    transient = entry.geometry in (TRANSIENT_GEOMETRY, TRANSIENT_STL_GEOMETRY)
    cells = field(report, "mesh_quality", "cells")
    if cells is None:
        cells = field(report, "mesh", "mesh_quality", "cells")
    metrics = (
        ("Wind from", report.get("wind_from_deg"), "°", 1, 1),
        ("Mesh cells", cells, "", 1, 0),
        ("Along-wind force", field(report, "force_n", "along_wind"), "kN", 1000, 2),
        ("Overturning moment", field(report, "base_moment_nm", "overturning_resultant"), "kN·m", 1000, 2),
    )
    if transient:
        metrics += (
            ("Model time step", field(report, "plan", "time_step_s"), "s", 1, None),
            ("Model duration", field(report, "plan", "duration_s"), "s", 1, None),
            ("Planned time steps", field(report, "plan", "steps"), "", 1, 0),
            ("Saved load samples", report.get("sample_count"), "", 1, 0),
        )
    summaries = "".join(
        f'<div><dt>{label}</dt><dd>{formatted}</dd></div>'
        for label, value, unit, divisor, decimals in metrics
        if (formatted := format_metric(value, unit, divisor, decimals)) is not None
    )
    if summaries:
        body = f'<dl class="metrics">{summaries}</dl>'
    elif entry.status in ("prepared", "meshed"):
        body = ""
    else:
        body = '<div class="panel"><p class="empty">This case has no displayable metrics.</p></div>'
    relative_url = case_url(name, study)
    query_base = relative_url.removeprefix("/case?")
    if example:
        query_base += "&example=1"
    export_labels = {**EXPORTS, **EXAMPLE_EXPORTS} if example else EXPORTS
    exports = "".join(
        f'<li><a href="/download?{escape(query_base)}&amp;file={filename}">'
        f'{label} <span>{Path(filename).suffix.upper()[1:]}</span></a></li>'
        for filename, label in export_labels.items()
        if is_case_file(folder / filename)
    )
    if report.get("kind") == "stl_steady_rans" and preview_surface(folder) and is_case_file(folder / PRESSURE_FILENAME):
        exports = (f'<li><a href="/pressure-report?{escape(query_base)}">'
                   'Download offline pressure report <span>HTML</span></a></li>') + exports
    controls = runs.controls(folder, token, case_url(name), entry.status) if runs is not None else ""
    preview = (render_studio(f"/surface?{query_base}", name, f"/download?{query_base}")
               if preview_surface(folder) or (report.get("kind") != "empty_abl" and is_case_file(folder / "inputs.json")
                                              and not is_case_file(folder / ".windforma-empty-abl")) else "")
    history = (render_residual_history(f"/history?{query_base}", report.get("turbulence_model"))
               if is_case_file(folder / HISTORY_FILE) else "")
    time_loads = (f'<a class="secondary" href="/transient-loads?{escape(query_base)}">Loads by time window</a>'
                  if entry.status == "transient_complete" else "")
    force_diagnostics = (f'<a class="secondary" href="/force-diagnostics?{escape(query_base)}">{FORCE_DIAGNOSTICS_TITLE}</a>'
                         if entry.status == "transient_complete" and is_case_file(folder / FORCE_DIAGNOSTICS_FILE) else "")
    wall_range = (f'<p><a class="secondary" href="/wall-range?{escape(query_base)}">Wall area by y⁺</a></p>'
                  if report.get("kind") == "stl_steady_rans" and (folder / "VTK").is_dir() else "")
    taps = (f'<a class="secondary" href="/pressure-taps?{escape(query_base)}">Pressure taps</a>'
            if tap_geometry(report) is not None and (folder / "VTK").is_dir() else "")
    transfer = ""
    if not example and study is None and report.get("kind") == "stl_steady_rans":
        url = case_url(name).replace("/case?", "/story?", 1)
        transfer = f'<a class="secondary" href="{url}">Story loads</a>'
    create_study = ""
    if not example and study is None and entry.geometry in ("Rectangular", "STL building"):
        url = case_url(name).replace("/case?", "/new-study?", 1)
        create_study = f'<a class="secondary" href="{url}">Create wind direction study</a>'
    duplicate = (f'<a class="secondary" href="/duplicate?{escape(query_base)}">Duplicate case</a>'
                 if not example and duplicate_mode(folder, entry.geometry) is not None else "")
    compare = (f'<a class="secondary" href="/compare-cases?{escape(query_base)}">Compare STL cases</a>'
               if not example and study is None and report.get("kind") == "stl_steady_rans" else "")
    if example:
        transfer = '<a class="secondary" href="/story-directions?example=1">Governing winds by story</a>'
    tools = taps + time_loads + force_diagnostics + transfer + compare + create_study + duplicate
    diagnostics = "".join((render_mesh_checks(report), render_wall_layer_checks(report), render_wall_y_plus(report),
                           wall_range, render_numerical_checks(report), history))
    terrain = render_ground_roughness(report)
    jump_links = "".join(f'<a href="#{anchor}">{label}</a>' for content, anchor, label in (
        (preview, "case-geometry", "Geometry"), (terrain, "case-terrain", "Ground roughness"), (tools, "case-tools", "Case tools"),
        (diagnostics, "case-diagnostics", "Diagnostics"), (exports, "case-files", "Case files"),
    ) if content)
    navigation = f'<nav class="case-jumps" aria-label="On this page">{jump_links}</nav>' if jump_links else ""
    tools_section = f'''<section class="diagnostics" aria-labelledby="tools-heading" tabindex="-1" id="case-tools">
      <h2 id="tools-heading">Case tools</h2><div class="intro-actions">{tools}</div></section>''' if tools else ""
    diagnostic_section = (f'<div id="case-diagnostics" role="group" aria-label="Case diagnostics" tabindex="-1">'
                          f'{diagnostics}</div>' if diagnostics else "")
    files_section = f'''<section class="exports" aria-labelledby="exports-heading" tabindex="-1" id="case-files">
      <h2 id="exports-heading">Case files</h2><ul>{exports}</ul></section>''' if exports else ""
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return_label = "Wind direction studies" if study is not None else "Cases"
    case_context = f"{escape(study)} · {entry.geometry}" if study is not None else entry.geometry
    if report.get("turbulence_model") == "kOmegaSST":
        case_context += " · k–ω SST"
    if field(report, "plan", "kind") == LES_PLAN:
        case_context += " · Smagorinsky LES with DFSEM inflow"
    heading = "Tower and surroundings" if example else entry.name
    example_actions = """
      <div class="sample-actions">
        <p>Bundled OpenFOAM results for a 40 m tower and neighboring building under a 45° wind.</p>
        <a class="primary" href="/new-tower">Run this example</a>
        <a class="secondary" href="/example/structural-import">OpenSees verification</a>
        <a class="secondary" href="/example/frame-analysis">Frame analysis</a>
        <a class="secondary" href="/example/building-response">Building response</a>
        <a class="secondary" href="/download?name=tower&amp;example=1&amp;file=story-loads.csv">Download story loads</a>
      </div>""" if example else ""
    return render_page(f'{heading} · Cases', f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(return_url)}">← {return_label}</a></nav>
    <div class="intro detail-intro"><div><h1>{escape(heading)}</h1><p class="path">{case_context}</p></div>
      <div>{status_badge(entry)}</div></div>
    {example_actions}
    {error_note}
    {controls}
    {body}
    {navigation}
    {preview}
    {terrain}
    {render_facade_pressures(report)}
    {tools_section}
    {saved_responses}
    {render_case_inputs(folder, entry.status in ('prepared', 'meshed', 'transient_pending'), transient=transient)}
    {diagnostic_section}
    {files_section}''')


def tap_geometry(report: dict) -> bool | None:
    if report.get("kind") == "stl_steady_rans":
        return True
    if report.get("analysis") == "steady_incompressible_rans_k_epsilon":
        return False
    return None


def duplicate_mode(case: Path, geometry: str) -> bool | None:
    if geometry == "Rectangular":
        return False
    if geometry == "STL building" and is_case_file(case / STL_PREPARATION) and not (case / "stl-checked-mesh.json").is_symlink():
        return True
    return None


class WorkspaceHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, root: Path, token: str, runs: LocalRuns, exports: StoryExports, **kwargs):
        self.root = root
        self.token = token
        self.runs = runs
        self.story_exports = exports
        super().__init__(*args, **kwargs)

    @property
    def local_host(self) -> str:
        return f"127.0.0.1:{self.server.server_port}"

    def do_GET(self) -> None:
        if self.headers.get("Host") != self.local_host:
            self.send_error(400, "Use the local Windforma URL")
            return
        try:
            route = urlsplit(self.path)
        except ValueError:
            self.send_error(400)
            return
        if route.path == "/activity.json":
            self.send_activity()
            return
        if route.path == "/analysis-progress":
            try:
                keys = parse_qs(route.query, max_num_fields=4).get("id", [])
            except ValueError:
                self.send_error(400)
                return
            status = PROGRESS.status(keys[0]) if len(keys) == 1 else {"state": "idle"}
            self.send_content(json.dumps(status).encode("utf-8"), "application/json; charset=utf-8", 200)
            return
        if route.path in ("/system", "/system.json"):
            report = describe(self.runs.launcher)
            if route.path == "/system":
                self.send_page(render_page("Solvers and setup", render_system(report), scripts=("system.js",)))
            else:
                brief = {key: {"available": report[key]["available"], "summary": report[key]["summary"]}
                         for key in ("openfoam", "opensees")}
                self.send_content(json.dumps(brief).encode("utf-8"), "application/json; charset=utf-8", 200)
            return
        if route.path == "/cases.json":
            self.send_case_index()
            return
        if route.path == "/pressure-benchmark":
            try:
                page = benchmark_view(route.query)
            except ValueError as error:
                self.send_error(400, str(error))
                return
            self.send_page(render_page("Facade pressure benchmark", page))
            return
        if route.path == "/pressure-native.csv":
            try:
                query = parse_qs(route.query, max_num_fields=1, keep_blank_values=True)
                selected = query.get("case", [])
                cases = {c["id"]: c for c in pressure_benchmark.read_split()["cases"]}
                if len(selected) != 1 or selected[0] not in cases:
                    raise ValueError("Choose a benchmark case")
                filename = cases[selected[0]]["id"] + ".csv"
            except ValueError as error:
                self.send_error(400, str(error))
                return
            content = (pressure_benchmark.DATA / "faces" / filename).read_bytes()
            self.send_content(content, "text/csv", 200, attachment=filename)
            return
        if route.path == "/pressure-benchmark.csv":
            rows = pressure_benchmark.baseline_predictions()
            self.send_content(pressure_benchmark.prediction_csv(rows).encode(), "text/csv", 200,
                              attachment="pressure-predictions.csv")
            return
        if route.path == "/pressure-benchmark.json":
            self.send_content(json.dumps(pressure_benchmark.evaluate(), allow_nan=False).encode(), "application/json", 200,
                              attachment="pressure-benchmark.json")
            return
        if route.path in ("/validation", "/validation.json", "/validation.csv"):
            self.show_validation(route.path, route.query)
            return
        if route.path == "/wind-coherence":
            report = None
            if route.query == "example=1":
                report = analyze_coherence(static_asset("wind-probe-a.csv")[0], static_asset("wind-probe-b.csv")[0],
                                           "Quarter-period delay", "synthetic", 10, "longitudinal", 32)
            self.send_page(render_page("Paired wind probes", coherence_form(self.token, {}, report)))
            return
        if route.path == "/wind-record":
            report = None
            if route.query == "example=1":
                report = analyze_wind_record(static_asset("wind-record.csv")[0], "Periodic velocity example",
                                             "synthetic", 10, 3, preview=True)
            self.send_page(render_page("Wind record", record_form(self.token, {}, report)))
            return
        if route.path == "/tap-validation":
            self.show_tap_bands(route.query)
            return
        if route.path in (CLADDING_SETUP_PATH, ROOF_SETUP_PATH):
            roof = route.path == ROOF_SETUP_PATH
            try:
                query = parse_qs(route.query, max_num_fields=2)
                selected = query.get("standard", [KDS])
                example = query.get("example", ["0"])
                if len(selected) != 1 or selected[0] not in STANDARDS or example not in (["0"], ["1"]) or (roof and selected != [KDS]):
                    raise ValueError("invalid cladding setup options")
            except ValueError:
                self.send_error(400)
                return
            standard = selected[0]
            values = example_setup(standard, roof=roof) if example == ["1"] else {}
            self.send_page(render_page(ROOF_TITLE if roof else SETUP_TITLE, render_cladding_setup(standard, self.token, values, roof=roof)))
            return
        if route.path == "/wind-design":
            try:
                query = parse_qs(route.query, max_num_fields=2)
                selected = query.get("standard", [KDS])
                view = query.get("view", ["strips"])
                if len(selected) != 1 or selected[0] not in STANDARDS:
                    raise ValueError("invalid design standard")
                if view not in (["strips"], ["cladding"], ["roof"]) or (view == ["roof"] and selected != [KDS]):
                    raise ValueError("invalid design view")
            except ValueError:
                self.send_error(400)
                return
            standard = selected[0]
            cladding = view == ["cladding"]
            roof = view == ["roof"]
            text = design_template(standard, cladding=cladding, roof=roof)
            self.send_page(render_page(DESIGN_TITLE, render_design(standard, text, self.token, calculate_worksheet(text),
                                                                demo=True, cladding=cladding, roof=roof)))
            return
        if route.path == "/download":
            self.download(route.query)
            return
        if route.path == "/compare-building-responses":
            self.compare_project_responses(route.query)
            return
        if route.path == "/building-response":
            self.show_project_response(route.query)
            return
        if route.path in ("/example/building-response", "/example/building-response.csv"):
            report = read_report(EXAMPLE_ROOT / EXAMPLE_NAME / "building-response.json")
            if report.get("kind") != "cantilever_pressure_response":
                self.send_error(404)
                return
            if route.path.endswith(".csv"):
                self.send_content(response_csv(report).encode(), "text/csv", 200, attachment="tower-response.csv")
            else:
                try:
                    page = response_view(report, route.query)
                except ValueError as error:
                    self.send_error(400, str(error))
                    return
                self.send_page(render_page("Building response", page))
            return
        if route.path == "/frame-analysis":
            self.show_project_frame(route.query)
            return
        if route.path == "/example/frame-analysis":
            self.show_example_frame(route.query)
            return
        if route.path in ("/time-history", "/example/time-history", "/example/time-history-suite", "/gust-history",
                          "/example/gust-history"):
            self.show_time_history(route.path, route.query)
            return
        if route.path in ("/response-spectrum", "/example/response-spectrum"):
            self.show_response_spectrum(route.path, route.query)
            return
        if route.path == "/design-spectrum.json":
            self.send_site_spectrum(route.query)
            return
        if route.path == "/floor-weight.json":
            self.send_floor_weight(route.query)
            return
        if route.path == "/example/structural-import":
            report = read_report(EXAMPLE_ROOT / EXAMPLE_NAME / "structural-import.json")
            if not report:
                self.send_error(503, "The bundled structural check is unavailable")
                return
            download = "/download?name=tower&example=1&file=structural-import.json"
            self.send_page(render_page(IMPORT_TITLE, render_structural_import(report, download, "/example")))
            return
        if route.path == "/example":
            page = render_case(EXAMPLE_ROOT, EXAMPLE_NAME, example=True)
            if page is None:
                self.send_error(503, "The bundled example is unavailable")
            else:
                self.send_page(page)
            return
        if route.path in ("/new", "/new-stl"):
            imported = route.path == "/new-stl"
            title = "Create STL case" if imported else "Create rectangular case"
            self.send_page(render_page(title, setup_form(self.token, imported=imported)))
        elif route.path == "/new-tower":
            self.send_page(render_page("Run the tower example", setup_form(self.token, tower_setup_values(self.root), tower=True)))
        elif route.path == "/geometry":
            self.send_page(render_page("Check STL geometry", render_geometry_form(self.token)))
        elif route.path in ("/", "/case", "/solve-status", "/shape", "/surface", "/pressure-report", "/history", "/story", "/study-story",
                            "/story-directions", "/story-export", "/studies", "/study", "/new-study", "/study-loads", "/study-progress",
                            "/transient-loads", "/force-diagnostics", "/wall-range", "/pressure-taps", "/duplicate",
                            "/compare-cases", "/compare-pressure"):
            try:
                query = parse_qs(route.query, errors="surrogatepass", max_num_fields=16)
                if route.path == "/":
                    page = render_workspace(self.root, *listing_options(query))
                elif route.path == "/studies":
                    page = render_studies(self.root)
                else:
                    names = query.get("name", [])
                    if route.path == "/new-study":
                        self.show_new_study(names[0] if len(names) == 1 else "", {})
                        return
                    if route.path in ("/study", "/study-loads", "/study-progress"):
                        study = named_study(self.root, names[0]) if len(names) == 1 else None
                        if study is None:
                            self.send_error(404)
                        elif route.path == "/study-progress":
                            self.send_study_progress(study, since_iteration(query))
                        else:
                            page = (render_study_loads(study) if route.path == "/study-loads"
                                    else render_study(study, self.runs, self.token))
                            self.send_page(page)
                        return
                    if route.path == "/solve-status":
                        self.send_solver_progress(names[0] if len(names) == 1 else "", since_iteration(query))
                        return
                    if route.path == "/pressure-report":
                        self.send_pressure_report(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/shape":
                        self.send_shape(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/surface":
                        self.send_surface(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/history":
                        self.send_history(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/transient-loads":
                        self.show_time_loads(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/force-diagnostics":
                        self.show_force_diagnostics(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/wall-range":
                        self.show_wall_range(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/pressure-taps":
                        self.show_taps(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/duplicate":
                        self.show_duplicate(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/compare-cases":
                        self.show_comparison(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/compare-pressure":
                        candidates = query.get("candidate", [])
                        pair = self.pressure_case_pair(names[0], candidates[0]) if len(names) == len(candidates) == 1 else None
                        if pair is None:
                            self.send_error(404)
                            return
                        form = context_pressure_form(pair[0].name, pair[1].name, self.token)
                        self.send_page(render_page("Compare pressure taps", form))
                        return
                    if route.path in ("/story", "/study-story"):
                        self.show_story(names[0] if len(names) == 1 else "", study=route.path == "/study-story")
                        return
                    if route.path == "/story-directions":
                        self.show_story_directions(query)
                        return
                    if route.path == "/story-export":
                        self.send_story_export(names[0] if len(names) == 1 else "", query)
                        return
                    page = self.case_page(names[0], query) if len(names) == 1 else None
            except OSError:
                self.send_error(503, "The selected case directory is unavailable")
                return
            except ValueError:
                self.send_error(400)
                return
            if page is None:
                self.send_error(404)
                return
            self.send_page(page)
        elif (asset := route.path.removeprefix("/")) in STATIC_TYPES:
            content, version = static_asset(asset)
            cache_control = "public, max-age=31536000, immutable" if route.query == f"v={version}" else "no-store"
            self.send_content(content, STATIC_TYPES[asset], 200, cache_control=cache_control)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.headers.get("Host") != self.local_host or self.headers.get("Origin") != f"http://{self.local_host}":
            self.send_error(403, "Use the local Windforma form")
            return
        if self.path in ("/geometry", "/new-stl"):
            self.check_geometry(self.path == "/new-stl")
            return
        if self.path in ("/story", "/study-story"):
            self.transfer_story(study=self.path == "/study-story")
            return
        if self.path == "/wind-coherence":
            self.calculate_coherence()
            return
        if self.path == "/wind-record":
            self.calculate_wind_record()
            return
        if self.path == "/time-history":
            self.calculate_time_history()
            return
        if self.path == "/gust-history":
            self.calculate_gust_history()
            return
        if self.path == "/pressure-taps":
            self.calculate_taps()
            return
        if self.path == "/compare-pressure":
            self.compare_pressure_taps()
            return
        run_routes = ("/solve", "/mesh", "/solve-stl")
        if self.path not in ("/building-response", "/frame-analysis", "/structural-import", "/new", "/new-tower", "/new-study", "/run-study", "/duplicate", "/wind-design", CLADDING_SETUP_PATH, ROOF_SETUP_PATH, *run_routes):
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.send_error(415)
            return
        try:
            limit = 3 * DESIGN_LIMIT + 8192 if self.path in ("/wind-design", CLADDING_SETUP_PATH, ROOF_SETUP_PATH) else 8192
            if self.path in ("/new-tower", "/building-response", "/frame-analysis"):
                limit = 32768
            body = self.read_post_body(limit)
            if body is None:
                return
            fields = {"/building-response": project_response.MAX_NODES + 10, "/frame-analysis": project_response.MAX_NODES + 35, "/new": 24, "/new-tower": len(STL_SETUP_FIELDS) + 2, CLADDING_SETUP_PATH: FIELD_LIMIT, ROOF_SETUP_PATH: FIELD_LIMIT}.get(self.path, 16)
            query = parse_qs(body.decode("utf-8"), errors="strict", max_num_fields=fields,
                             keep_blank_values=True)
            if any(len(items) != 1 for items in query.values()):
                raise ValueError("duplicate form field")
        except TimeoutError:
            self.send_error(408)
            return
        except ValueError:
            self.send_error(400)
            return
        values = {key: items[0] for key, items in query.items()}
        if not compare_digest(values.get("token", "").encode("utf-8"), self.token.encode("ascii")):
            self.send_error(403)
            return
        if self.path == "/building-response":
            self.calculate_project_response(values)
            return
        if self.path == "/frame-analysis":
            self.calculate_project_frame(values)
            return
        if self.path == "/structural-import":
            self.check_structural_import(values)
            return
        if self.path == "/wind-design":
            self.calculate_design(values)
            return
        if self.path in (CLADDING_SETUP_PATH, ROOF_SETUP_PATH):
            self.submit_cladding_setup(values)
            return
        if self.path in run_routes:
            self.start_run(values.get("name", ""), self.path.removeprefix("/"))
            return
        if self.path == "/new-study":
            self.create_study(values)
            return
        if self.path == "/run-study":
            self.start_study(values.get("name", ""))
            return
        if self.path == "/duplicate":
            self.duplicate_case(values)
            return
        try:
            if self.path == "/new-tower":
                name = prepare_tower_case(self.root, values)
            else:
                name, job = setup_job(values)
                folder = self.root / name
                prepare_case(job, folder)
                record_workspace_box(folder)
        except FileExistsError:
            self.send_setup_error(values, "A case or folder already has that name. Enter a different name.", 409)
            return
        except (OverflowError, ValueError) as error:
            self.send_setup_error(values, str(error), 422)
            return
        except OSError:
            self.send_setup_error(values, "Unable to save the case. Check write permissions for the folder.", 503)
            return
        self.redirect_case(name)

    def read_post_body(self, limit: int) -> bytes | None:
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= limit:
            self.send_error(413)
            return None
        self.connection.settimeout(10)
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("incomplete request body")
        return body

    def show_time_loads(self, name: str, query: dict) -> None:
        case = self.scoped_case(name, query)
        if case is None or not is_case_file(case / TRANSIENT_SUMMARY):
            self.send_error(404)
            return
        if "format" in query:
            if query["format"] not in (["json"], ["csv"]):
                self.send_error(400)
                return
            try:
                start, end = requested_window(case, query)
                if query["format"] == ["csv"]:
                    output = StringIO(newline="")
                    export_load_series(case, start, end, output)
                    data = output.getvalue().encode("utf-8")
                    mime, filename = "text/csv", "transient-load-series.csv"
                else:
                    report = load_window(case, start, end)
                    data = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8")
                    mime, filename = "application/json", "transient-load-window.json"
            except (ValueError, OSError, OverflowError, RuntimeError):
                self.send_error(422, "Choose an available model time range and check the load files")
                return
            self.send_content(data, f"{mime}; charset=utf-8", 200, attachment=filename)
            return
        details, valid = model_time_form(case, query)
        back = escape(case_url(name))
        title = "Loads by time window"
        self.send_page(render_page(title, f'''
        <nav class="case-nav" aria-label="Case navigation"><a href="{back}">← Cases</a></nav>
        <div class="intro detail-intro"><div><h1>{title}</h1><p class="path">{escape(name)}</p></div></div>
        {details}'''), 200 if valid else 422)

    def show_force_diagnostics(self, name: str, query: dict) -> None:
        case = self.scoped_case(name, query)
        if (case is None or not is_case_file(case / TRANSIENT_SUMMARY)
                or not is_case_file(case / FORCE_DIAGNOSTICS_FILE)):
            self.send_error(404)
            return
        study = query.get("study", [None])[0]
        back = case_url(name, study)
        download = f"/download?{back.removeprefix('/case?')}&file={FORCE_DIAGNOSTICS_FILE}"
        status = 200
        try:
            report = read_report(case / FORCE_DIAGNOSTICS_FILE)
            if report.get("kind") != "transient_pressure_force_benchmark":
                raise ValueError("Save a pressure-force benchmark JSON that fits the workspace report limit.")
            execution = report.get("cfd_execution")
            with (case / TRANSIENT_SUMMARY).open("rb") as stream:
                raw_summary = stream.read(REPORT_LIMIT + 1)
            if len(raw_summary) > REPORT_LIMIT:
                raise ValueError("The recorded execution exceeds the workspace report limit.")
            digest = sha256(raw_summary).hexdigest()
            if not isinstance(execution, dict) or execution.get("transient_summary_sha256") != digest:
                raise ValueError("This report belongs to a different run. Regenerate the diagnostics for this case.")
            details = render_force_report(report, download)
        except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
            details = f'<p class="form-error" role="alert">{escape(str(error))}</p>'
            status = 422
        self.send_page(render_page(FORCE_DIAGNOSTICS_TITLE, f'''
        <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back)}">← Case results</a></nav>
        <div class="intro detail-intro"><div><h1>{FORCE_DIAGNOSTICS_TITLE}</h1><p class="path">{escape(name)}</p></div></div>
        {details}'''), status)

    def show_tap_bands(self, query_string: str) -> None:
        status = 200
        try:
            query = parse_qs(query_string, max_num_fields=6)
            sources = query.get("source", ["example"])
            if sources not in (["local"], ["example"]):
                raise ValueError("Choose workspace or TPU example data.")
            local = sources == ["local"]
            if local:
                path = self.root / "tap-validation.json"
                if not is_case_file(path):
                    raise ValueError("Save a benchmark-stl-tap-bands JSON as tap-validation.json in the workspace root.")
                models = [{"name": "Workspace report", "report": read_report(path)}]
            else:
                models = json.loads(ASSETS.joinpath("tpu-tap-band-validation.json").read_bytes())
            body = render_tap_bands(models, query, file_based=local)
        except (OSError, KeyError, TypeError, AttributeError, ValueError, OverflowError, RecursionError) as error:
            message = str(error) if type(error) is ValueError else "The pressure-tap report could not be read."
            body = (f'<h1>{TAP_BANDS_TITLE}</h1><p class="form-error" role="alert">{escape(message)}</p>'
                    '<a class="secondary" href="/tap-validation">Open TPU example</a>')
            status = 422
        self.send_page(render_page(TAP_BANDS_TITLE, body), status)

    def calculate_design(self, values: dict) -> None:
        text = values.get("worksheet", "").replace("\r\n", "\n")
        standard = values.get("standard", KDS)
        view = values.get("view", "strips")
        if standard not in STANDARDS or view not in ("strips", "cladding", "roof") or (view == "roof" and standard != KDS):
            self.send_error(400)
            return
        cladding = view == "cladding"
        roof = view == "roof"
        output = values.get("format", "html")
        try:
            report = calculate_worksheet(text)
            standard = report["standard"]
            if output in ("profile-csv", "wall-csv", "cladding-csv", "roof-csv"):
                raw = wind_design_csv(report, wall_loads=output == "wall-csv", cladding_loads=output == "cladding-csv",
                                      roof_loads=output == "roof-csv")
            elif output not in ("html", "json", "toml"):
                raise ValueError("Choose a supported output format.")
        except (ValueError, OverflowError, RecursionError) as error:
            self.send_page(render_page(DESIGN_TITLE, render_design(standard, text, self.token, error=str(error),
                                                                cladding=cladding, roof=roof)), 422)
            return
        if output == "html":
            roof = bool(report.get("roof_uplift")) and (roof or not report["wall_cladding"] and not report["wall_strip_loads"])
            cladding = not roof and report["wall_cladding"] is not None and (cladding or not report["wall_strip_loads"])
            self.send_page(render_page(DESIGN_TITLE, render_design(standard, text, self.token, report, cladding=cladding, roof=roof)))
        elif output == "json":
            raw = (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            self.send_content(raw, "application/json", 200, attachment="wind-design.json")
        elif output == "toml":
            self.send_content(text.encode("utf-8"), "application/toml", 200, attachment="wind-design.toml")
        else:
            self.send_content(raw, "text/csv; charset=utf-8", 200, attachment=f"wind-design-{output[:-4]}.csv")

    def submit_cladding_setup(self, values: dict) -> None:
        standard = values.get("standard")
        roof = self.path == ROOF_SETUP_PATH
        if standard not in STANDARDS or (roof and standard != KDS):
            self.send_error(400)
            return
        try:
            indices = component_indices(values)
        except ValueError:
            self.send_error(400)
            return
        output = values.get("format", "html")
        remove = values.get("remove_component")
        status, message = 200, ""
        try:
            if output == "edit":
                text = values.get("worksheet", "").replace("\r\n", "\n")
                values = worksheet_fields(text, standard=standard, roof=roof)
            elif remove is not None:
                if len(indices) < 2 or remove not in {str(index) for index in indices}:
                    raise ValueError("Keep at least one component.")
                values = {key: value for key, value in values.items() if not key.startswith(f"component.{remove}.")}
            elif output == "add":
                if len(indices) >= COMPONENT_LIMIT:
                    raise ValueError(f"Use the TOML editor for more than {COMPONENT_LIMIT} components.")
                index = next(number for number in range(COMPONENT_LIMIT) if number not in indices)
                values[f"component.{index}.id"] = ""
            elif output == "html":
                text = setup_worksheet(standard, values, roof=roof)
                report = calculate_worksheet(text)
                self.send_page(render_page(DESIGN_TITLE, render_design(standard, text, self.token, report,
                                                                    cladding=not roof, guided=True, roof=roof)))
                return
            else:
                raise ValueError("Choose a supported form action.")
        except (ValueError, OverflowError, RecursionError) as error:
            status, message = 422, str(error)
        self.send_page(render_page(ROOF_TITLE if roof else SETUP_TITLE,
                                   render_cladding_setup(standard, self.token, values, message, roof=roof)), status)

    def show_validation(self, route: str, query_string: str) -> None:
        back = '<nav class="case-nav" aria-label="Validation navigation"><a href="/">← Cases</a></nav>'
        file = self.root / COMPARISON_FILE
        local_available = is_case_file(file)
        try:
            query = parse_qs(query_string, max_num_fields=8)
            sources = query.get("source", ["local" if local_available else "example"])
            if sources not in (["local"], ["example"]):
                raise ValueError("Choose workspace or TPU example data.")
            local = sources == ["local"]
            if local and not local_available:
                if route != "/validation":
                    self.send_error(404)
                    return
                self.send_page(render_page(VALIDATION_TITLE, back + f"""
                  <div class="intro"><h1>{VALIDATION_TITLE}</h1></div>
                  <div class="panel validation-chart">
                    <p>Save the output of <code>windforma compare-facade-means</code> as
                      <code>{COMPARISON_FILE}</code> in this workspace folder.</p>
                    <a class="secondary" href="/validation?source=example">Open TPU example</a>
                  </div>"""))
                return
            if local:
                with file.open("rb") as stream:
                    raw = stream.read(REPORT_LIMIT + 1)
                if len(raw) > REPORT_LIMIT:
                    raise ValueError("The workspace comparison exceeds one MiB.")
            else:
                raw = ASSETS.joinpath("tpu-facade-validation.json").read_bytes()
            report = json.loads(raw)
            if route == "/validation":
                body = render_validation(report, query, local)
                self.send_page(render_page(VALIDATION_TITLE, back + body))
            elif route == "/validation.csv":
                self.send_content(validation_csv(report, query), "text/csv; charset=utf-8", 200,
                                  attachment="facade-validation.csv")
            else:
                if report.get("kind") != "facade_mean_validation_comparison" or report.get("schema_version") != 1:
                    raise ValueError("Use a report from compare-facade-means.")
                self.send_content(raw, "application/json", 200, attachment=COMPARISON_FILE)
        except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, RecursionError) as error:
            message = (str(error) if type(error) is ValueError else "The workspace comparison could not be read.")
            self.send_page(render_page(VALIDATION_TITLE, back + f"""
              <h1>{VALIDATION_TITLE}</h1><p class="form-error" role="alert">{escape(message)}</p>
              <a class="secondary" href="/validation?source=example">Open TPU example</a>"""), 422)

    def show_wall_range(self, name: str, query: dict) -> None:
        case = self.scoped_case(name, query)
        summary = case / "stl-summary.json" if case is not None else None
        if summary is None or not is_case_file(summary) or read_report(summary).get("kind") != "stl_steady_rans":
            self.send_error(404)
            return
        study = query.get("study", [None])[0]
        details, valid = wall_range_form(case, query, study)
        back = escape(case_url(name, study))
        title = "Wall area by y⁺"
        self.send_page(render_page(title, f'''
        <nav class="case-nav" aria-label="Case navigation"><a href="{back}">← Cases</a></nav>
        <div class="intro detail-intro"><div><h1>{title}</h1><p class="path">{escape(name)}</p></div></div>
        {details}'''), 200 if valid else 422)

    def tap_target(self, name: str, query: dict) -> tuple[Path, bool] | None:
        folder = self.scoped_case(name, query)
        case = load_case(folder) if folder is not None else None
        if case is None:
            return None
        imported = tap_geometry(case[1])
        pressure = folder / "VTK"
        if imported is None or pressure.is_symlink() or not pressure.is_dir():
            return None
        return folder, imported

    def duplicate_target(self, name: str, query: dict) -> tuple[Path, bool] | None:
        folder = self.scoped_case(name, query)
        case = load_case(folder) if folder is not None else None
        imported = duplicate_mode(folder, case[0].geometry) if case is not None else None
        return (folder, imported) if imported is not None else None

    def show_comparison(self, name: str, query: dict) -> None:
        baseline = named_case_folder(self.root, name)
        if baseline is None or not is_case_file(baseline / "stl-summary.json"):
            self.send_error(404)
            return
        selected = query.get("candidate", [""])[0]
        mode = query.get("mode", ["loads"])[0]
        if mode not in MODES or any(len(query.get(key, [])) > 1 for key in ("candidate", "mode", "format")):
            self.send_error(400)
            return
        choices = [folder.name for folder in case_folders(self.root)
                   if folder != baseline and is_case_file(folder / "stl-summary.json")]
        report, error = None, ""
        if selected or "format" in query:
            try:
                if selected not in choices:
                    raise ValueError("Select a different STL case.")
                report = compare_stl_solves(baseline, self.root / selected, context_experiment=mode == "context")
            except (ValueError, OSError, OverflowError) as problem:
                error = str(problem)
        if "format" in query:
            if query["format"] != ["json"] or report is None:
                self.send_error(422 if error else 400)
                return
            data = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8")
            self.send_content(data, "application/json; charset=utf-8", 200, attachment="stl-case-comparison.json")
            return
        body = comparison_form(name, choices, selected, mode, case_url(name), report, error)
        self.send_page(render_page("Compare STL cases", body), 422 if error else 200)

    def pressure_case_pair(self, baseline: str, candidate: str) -> tuple[Path, Path] | None:
        first, second = (named_case_folder(self.root, name) for name in (baseline, candidate))
        if (first is None or second is None or first == second
                or any(not is_case_file(case / "stl-summary.json") for case in (first, second))):
            return None
        return first, second

    def compare_pressure_taps(self) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        try:
            body = self.read_post_body(TAP_LIMIT + 8192)
            if body is None:
                return
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token,
                                             ("name", "candidate", "taps", "distance", "format"))
            baseline, candidate, distance = (values.get(key, b"").decode("utf-8") for key in ("name", "candidate", "distance"))
            output = values.get("format", b"view")
            if output not in (b"view", b"json"):
                raise ValueError("Unknown pressure comparison format")
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except ValueError:
            self.send_error(400)
            return
        pair = self.pressure_case_pair(baseline, candidate)
        if pair is None:
            self.send_error(404)
            return
        report, error = None, ""
        try:
            raw = values.get("taps", b"")
            if not (names.get("taps") or "").lower().endswith(".csv") or not 0 < len(raw) <= TAP_LIMIT:
                raise ValueError("Choose a pressure tap coordinate CSV up to 1 MiB.")
            if any(not path.resolve().is_relative_to(case.resolve())
                   for case in pair for path in (case / "VTK").rglob("*.vtp")):
                raise ValueError("Check the pressure surface file location in both cases.")
            report = compare_context_pressure_data(*pair, raw, float(distance))
        except (ValueError, OSError, OverflowError, RuntimeError, csv.Error, ParseError) as problem:
            error = str(problem)
        if output == b"json" and report is not None:
            data = (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            self.send_content(data, "application/json; charset=utf-8", 200, attachment="context-pressure-taps.json")
            return
        form = context_pressure_form(baseline, candidate, self.token, distance=distance, report=report, error=error)
        self.send_page(render_page("Compare pressure taps", form), 422 if error else 200)

    def show_duplicate(self, source: str, query: dict, name: str = "", error: str = "", status: int = 200) -> None:
        target = self.duplicate_target(source, query)
        if target is None:
            self.send_error(404)
            return
        study = query.get("study", [None])[0]
        body = duplicate_case_form(source, case_url(source, study), self.token, study, name, error, imported=target[1],
                                   checked=target[1] and is_case_file(target[0] / "stl-checked-mesh.json"))
        self.send_page(render_page("Duplicate case", body), status)

    def duplicate_case(self, values: dict[str, str]) -> None:
        source = values.get("source", "")
        query = {"study": [values["study"]]} if values.get("study") else {}
        target = self.duplicate_target(source, query)
        if target is None:
            self.send_error(404)
            return
        try:
            name = duplicate_workspace_case(self.root, target[0], values, imported=target[1])
        except FileExistsError:
            self.show_duplicate(source, query, values.get("name", ""), "A case or folder already has that name.", 409)
            return
        except (ValueError, OSError, OverflowError) as problem:
            self.show_duplicate(source, query, values.get("name", ""), str(problem), 422)
            return
        self.redirect_case(name)

    def show_taps(self, name: str, query: dict, *, distance: str = "", source: str = "", kind: str = "",
                  error: str = "", report: dict | None = None) -> None:
        target = self.tap_target(name, query)
        if target is None:
            self.send_error(404)
            return
        _, imported = target
        study = query.get("study", [None])[0]
        form = render_tap_form(name, case_url(name, study), self.token, imported, study,
                               distance=distance, source=source, kind=kind, error=error, report=report)
        self.send_page(render_page("Pressure taps", form), 422 if error else 200)

    def calculate_taps(self) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        try:
            body = self.read_post_body(TAP_LIMIT + 8192)
            if body is None:
                return
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token,
                                             ("name", "study", "taps", "distance", "format", "source", "dataset_kind"))
            name, study, distance, source, kind = (values.get(key, b"").decode("utf-8") for key in
                                                   ("name", "study", "distance", "source", "dataset_kind"))
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except ValueError:
            self.send_error(400)
            return
        query = {"study": [study]} if study else {}
        target = self.tap_target(name, query)
        if target is None:
            self.send_error(404)
            return
        folder, imported = target
        try:
            if not (names.get("taps") or "").lower().endswith(".csv"):
                raise ValueError("Choose a pressure tap coordinate CSV.")
            if any(not path.resolve().is_relative_to(folder.resolve()) for path in (folder / "VTK").rglob("*.vtp")):
                raise ValueError("Check the pressure surface file location.")
            report = tap_report(folder, values.get("taps", b""), imported, distance, source=source, kind=kind)
        except (ValueError, OSError, OverflowError, RuntimeError, csv.Error, ParseError) as problem:
            self.show_taps(name, query, distance=distance, source=source, kind=kind, error=str(problem))
            return
        if values.get("format") == b"json":
            data = (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            self.send_content(data, "application/json; charset=utf-8", 200, attachment="pressure-taps.json")
        else:
            self.show_taps(name, query, distance=distance, source=source, kind=kind, report=report)

    def check_geometry(self, imported: bool = False) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        unit = "m"
        try:
            body = self.read_post_body(STL_LIMIT * (2 if imported else 1) + 8192)
            if body is None:
                return
            fields = STL_SETUP_FIELDS if imported else {}
            filename, unit, data, values, surroundings = geometry_upload(
                self.headers["Content-Type"], body, self.token, fields, context=imported,
            )
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except (ValueError, OverflowError) as error:
            self.send_geometry_error(imported, unit, {}, str(error), 422)
            return
        try:
            if imported:
                name = prepare_workspace_stl(self.root, filename, unit, data, values, surroundings)
                self.redirect_case(name)
            else:
                form = render_geometry_form(self.token, unit, result=inspect_geometry(filename, unit, data))
                self.send_page(render_page("Check STL geometry", form))
        except FileExistsError:
            self.send_geometry_error(imported, unit, values, "A case or folder already has that name.", 409)
        except (ValueError, OverflowError) as error:
            self.send_geometry_error(imported, unit, values, str(error), 422)
        except OSError:
            self.send_geometry_error(imported, unit, values, "Unable to write the case folder.", 503)

    def send_geometry_error(self, imported: bool, unit: str, values: dict[str, str], message: str, status: int) -> None:
        if imported:
            form = setup_form(self.token, {**values, "unit": unit}, error=message, imported=True)
            self.send_page(render_page("Create STL case", form), status)
        else:
            form = render_geometry_form(self.token, unit, error=message)
            self.send_page(render_page("Check STL geometry", form), status)

    def start_run(self, name: str, operation: str) -> None:
        folder = named_case_folder(self.root, name)
        if folder is None:
            self.send_error(404)
            return
        try:
            self.runs.start(folder, operation)
        except (OSError, ValueError, RuntimeError) as error:
            page = render_case(self.root, name, self.runs, self.token, str(error))
            if page is None:
                self.send_error(404)
            else:
                self.send_page(page, 409)
            return
        self.redirect_case(name)

    def start_study(self, name: str) -> None:
        study = named_study(self.root, name)
        if study is None:
            self.send_error(404)
            return
        try:
            self.runs.start(study.directory, "study-stl" if study.imported else "study-box")
        except (ValueError, OSError, RuntimeError) as error:
            self.send_page(render_study(study, self.runs, self.token, str(error)), 409)
            return
        self.redirect_page(case_url(name).replace("/case?", "/study?", 1))

    def redirect_case(self, name: str) -> None:
        self.redirect_page(case_url(name))

    def redirect_page(self, url: str) -> None:
        self.send_response(303)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def show_new_study(self, name: str, values: dict[str, str], error: str = "", status: int = 200) -> None:
        if named_case_folder(self.root, name) is None:
            self.send_error(404)
            return
        form = render_new_study(name, self.token, case_url(name), values, error)
        self.send_page(render_page("Create wind direction study", form), status)

    def create_study(self, values: dict[str, str]) -> None:
        source_name = values.get("source", "")
        source = named_case_folder(self.root, source_name)
        if source is None:
            self.send_error(404)
            return
        try:
            name = prepare_workspace_study(self.root, source, values)
        except FileExistsError:
            self.show_new_study(source_name, values, "A study or folder already has that name.", 409)
            return
        except (ValueError, OverflowError, OSError) as error:
            self.show_new_study(source_name, values, str(error), 422)
            return
        self.redirect_page(case_url(name).replace("/case?", "/study?", 1))

    def story_target(self, name: str, study: bool) -> Path | None:
        if study:
            found = named_study(self.root, name)
            return found.directory if found is not None and found.imported else None
        folder = named_case_folder(self.root, name)
        return folder if folder is not None and is_case_file(folder / "stl-summary.json") else None

    def show_story(self, name: str, *, report: dict | None = None, exports: dict[str, str] | None = None,
                   schedule_name: str = "", error: str = "", status: int = 200, study: bool = False) -> None:
        folder = self.story_target(name, study)
        if folder is None:
            self.send_error(404)
            return
        return_url = case_url(name)
        if study:
            return_url = return_url.replace("/case?", "/study?", 1)
        form = render_story_form(name, return_url, self.token, report=report, exports=exports, schedule_name=schedule_name,
                                 error=error, study=study, tower=not study and self.has_tower_schedule(folder))
        self.send_page(render_page("Structural loads by direction" if study else "Story loads", form), status)

    @staticmethod
    def has_tower_schedule(folder: Path) -> bool:
        summary = read_report(folder / "stl-summary.json")
        return matches_tower_surface(folder, field(summary, "mesh", "canonical_sha256"))

    def transfer_story(self, *, study: bool) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        try:
            body = self.read_post_body(STORY_LIMIT + 8192)
            if body is None:
                return
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token, ("name", "schedule", "tower_schedule"))
            name = values.get("name", b"").decode("utf-8")
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except ValueError:
            self.send_error(400)
            return
        folder = self.story_target(name, study)
        if folder is None:
            self.send_error(404)
            return
        schedule = values.get("schedule", b"")
        schedule_name = names.get("schedule") or ""
        if "tower_schedule" in values:
            if values["tower_schedule"] != b"1" or study or schedule or schedule_name or not self.has_tower_schedule(folder):
                self.show_story(name, error="The example schedule requires the matching tower geometry and no uploaded CSV.",
                                status=422, study=study)
                return
            schedule = EXAMPLE_SCHEDULE.read_bytes()
            schedule_name = EXAMPLE_SCHEDULE.name
        if not schedule_name.lower().endswith(".csv") or not 0 < len(schedule) <= STORY_LIMIT:
            self.show_story(name, error="Choose a story and node CSV up to 1 MiB.", status=422, study=study)
            return
        try:
            if study:
                data, report = collect_story_load_cases(folder, schedule)
                exports = self.story_exports.save_files(name, report, data)
            else:
                report = transfer_story_loads_data(folder, schedule)
                exports = self.story_exports.save(name, report, schedule)
        except (OSError, ValueError, OverflowError, csv.Error) as error:
            self.show_story(name, error=str(error), status=422, study=study)
            return
        self.show_story(name, report=report, exports=exports, schedule_name=schedule_name, study=study)

    def send_frame_file(self, report: dict, raw: bytes, filename: str, inputs) -> None:
        from .frame_analysis import frame_history_csv, member_csv

        if filename == workspace_frame.RECORD:
            data = raw
        elif filename == workspace_frame.HISTORY:
            data = frame_history_csv(report).encode()
        elif filename == workspace_frame.MEMBERS:
            data = member_csv(report).encode()
        elif filename == workspace_frame.COMBINATION_FILE and workspace_frame.present(report):
            from .wind_combinations import combination_csv

            data = combination_csv(report).encode()
        elif filename == workspace_beam_design.FILE and workspace_beam_design.present(report):
            from .rc_beams import design_csv

            data = design_csv(report["members"]["beams"], report[workspace_beam_design.KEY]).encode()
        elif filename == workspace_column_design.FILE and workspace_column_design.present(report):
            from .rc_columns import design_csv

            data = design_csv(report["members"]["columns"], report[workspace_column_design.KEY]).encode()
        elif filename == workspace_joint_design.FILE and workspace_joint_design.present(report):
            from .rc_joints import design_csv

            data = design_csv(report["members"]["columns"], report[workspace_joint_design.KEY]).encode()
        elif workspace_bar_layout.holds(report, filename):
            data = workspace_bar_layout.content_of(report, filename).encode()
        elif filename in workspace_frame.INPUT_HASHES:
            data = inputs(filename)
        else:
            raise ValueError("Unknown frame analysis file.")
        mime = DOWNLOAD_TYPES[filename.rsplit(".", 1)[1]]
        self.send_content(data, mime + "; charset=utf-8", 200, attachment=filename)

    @staticmethod
    def frame_downloads(base: str, report: dict) -> list[tuple[str, str, str]]:
        combined = ((workspace_frame.COMBINATION_FILE, workspace_frame.FILE_LABEL),) if workspace_frame.present(report) else ()
        if workspace_beam_design.present(report):
            combined += ((workspace_beam_design.FILE, workspace_beam_design.FILE_LABEL),)
        if workspace_column_design.present(report):
            combined += ((workspace_column_design.FILE, workspace_column_design.FILE_LABEL),)
        if workspace_joint_design.present(report):
            combined += ((workspace_joint_design.FILE, workspace_joint_design.FILE_LABEL),)
        combined += workspace_bar_layout.files(report)
        files = ((workspace_frame.RECORD, "Analysis record"), (workspace_frame.HISTORY, "Floor time histories"),
                 (workspace_frame.MEMBERS, "Member end forces"), *combined, (workspace_frame.MODEL, "Frame model inputs"),
                 (workspace_frame.LOADS, "Story loads"), (workspace_frame.SCHEDULE, "Floor node schedule"))
        joiner = "" if base.endswith("?") else "&"
        return [(label, f"{base}{joiner}file={filename}", filename.rsplit(".", 1)[1].upper()) for filename, label in files]

    def show_example_frame(self, query_string: str) -> None:
        try:
            query = parse_qs(query_string, max_num_fields=2, keep_blank_values=True)
            if set(query) - {"file", "data"} or any(len(v) != 1 for v in query.values()):
                raise ValueError("Choose one frame analysis file.")
            raw = FRAME_RECORD.read_bytes()
            report = json.loads(raw)
            if report.get("kind") != "opensees_frame_response":
                raise OSError("The bundled frame analysis is unavailable.")
            if "data" in query:
                self.send_content(raw, "application/json; charset=utf-8", 200)
                return
            if "file" in query:
                sources = {workspace_frame.MODEL: FRAME_MODEL, workspace_frame.LOADS: FRAME_LOADS, workspace_frame.SCHEDULE: FRAME_SCHEDULE}
                self.send_frame_file(report, raw, query["file"][0], lambda filename: sources[filename].read_bytes())
                return
        except OSError:
            self.send_error(503, "The bundled frame analysis is unavailable")
            return
        except (ValueError, KeyError, TypeError):
            self.send_error(400, "Invalid frame analysis request")
            return
        frame = report["frame"]
        context = (f'Bundled tower · wind from {report["wind_from_deg"]:g}° · {len(frame["column_lines_x_m"]) - 1} × '
                   f'{len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories · CFD story loads from OpenFOAM')
        body = workspace_frame.render_frame(
            report, heading="Tower moment frame", context=context, back=("Solved example", "/example"),
            data_url="/example/frame-analysis?data=1", downloads=self.frame_downloads("/example/frame-analysis?", report),
            digest=sha256(raw).hexdigest())
        body += ('<section class="diagnostics screen-only" aria-labelledby="gust-heading"><h2 id="gust-heading">Gust time history</h2>'
                 '<div class="panel padded"><p>The same frame and story loads under a three-minute gusting wind record. '
                 '<a href="/example/gust-history">Open the solved gust example</a></p></div></section>')
        self.send_page(render_page("Frame analysis", body))

    def frame_inputs(self, case: Path, key: str) -> tuple[Path, dict[str, Path]]:
        folder = workspace_frame.saved_folder(case, key)
        report = json.loads(workspace_frame.read_saved_file(folder / workspace_frame.RECORD, key))
        files = {}
        for part, filename in (("model", workspace_frame.MODEL), ("loads", workspace_frame.LOADS), ("schedule", workspace_frame.SCHEDULE)):
            workspace_frame.read_saved_file(folder / filename, report["sha256"][workspace_frame.INPUT_HASHES[filename]])
            files[part] = folder / filename
        return folder, files

    def show_record_suite(self, path: str, query: dict) -> None:
        from .load_combinations import combination_csv
        from .member_forces import KEY as MEMBERS_KEY, suite_member_csv
        from .record_suite import KIND, story_csv
        from .seismic_design import KEY as DESIGN_KEY, beam_csv, column_csv, design_csv, joint_csv
        from . import workspace_suite

        history = workspace_time_history
        if path == "/example/time-history-suite":
            raw = SUITE_RECORD.read_bytes()
            sources = {history.MODEL: SEISMIC_MODEL}
            page = {"heading": "Ten-story frame in seven synthetic earthquakes", "base": path, "link": lambda index, turned=False: None,
                    "extra": ('<section class="diagnostics screen-only" aria-labelledby="next-heading"><h2 id="next-heading">Try your own records</h2>'
                              '<div class="panel padded"><p>Choose the built-in suite or upload your own records and run them again. '
                              '<a href="/time-history">Set up an earthquake time history</a></p></div></section>')}
        else:
            key = query.pop("suite")[0]
            folder = history.saved_folder(self.root, history.SUITE_STORE, key)
            raw = workspace_frame.read_saved_file(folder / history.SUITE_RECORD, key)
            sources = {history.MODEL: folder / history.MODEL}
            page = {"heading": "Earthquake record suite", "base": history.suite_url(key),
                    "link": lambda index, turned=False: history.suite_url(key, record=index + 1, **({"exchanged": 1} if turned else {})),
                    "extra": ""}
        summary = json.loads(raw)
        if summary.get("kind") != KIND:
            raise ValueError("Unknown record suite.")
        if query == {"data": ["1"]}:
            self.send_content(raw, "application/json; charset=utf-8", 200)
            return
        if "file" in query:
            filename = query["file"][0]
            if len(query) != 1:
                raise ValueError("Choose one suite file.")
            if filename == history.SUITE_RECORD:
                data = raw
            elif filename == history.SUITE_STORIES:
                data = story_csv(summary).encode()
            elif filename == workspace_suite.DESIGN_FILE and DESIGN_KEY in summary:
                data = design_csv(summary).encode()
            elif filename == workspace_suite.MEMBER_FILE and MEMBERS_KEY in summary.get(DESIGN_KEY, {}):
                data = suite_member_csv(summary, summary[DESIGN_KEY]).encode()
            elif filename == workspace_suite.COMBINATION_FILE and workspace_suite.present(summary):
                data = combination_csv(summary, summary[DESIGN_KEY]).encode()
            elif filename == workspace_beam_design.FILE and workspace_beam_design.present(summary):
                data = beam_csv(summary).encode()
            elif filename == workspace_column_design.FILE and workspace_column_design.present(summary):
                data = column_csv(summary).encode()
            elif filename == workspace_joint_design.FILE and workspace_joint_design.present(summary):
                data = joint_csv(summary).encode()
            elif workspace_bar_layout.holds(summary, filename):
                data = workspace_bar_layout.content_of(summary, filename).encode()
            else:
                data = sources[filename].read_bytes()
                if sha256(data).hexdigest() != summary["sha256"]["model"]:
                    raise ValueError("A saved suite file differs from its verification fingerprint.")
            mime = DOWNLOAD_TYPES[filename.rsplit(".", 1)[1]]
            self.send_content(data, mime + "; charset=utf-8", 200, attachment=filename)
            return
        if query:
            raise ValueError("Unknown record suite option.")
        sample = all(digest in history.sample_hashes() for row in summary["records"] for digest in row["sha256"].values())
        body = workspace_suite.render_suite(summary, heading=page["heading"], back=("Earthquake time history", "/time-history"),
                                            base=page["base"], link=page["link"], sample=sample, extra=page["extra"],
                                            digest=sha256(raw).hexdigest())
        self.send_page(render_page("Record suite", body))

    def show_time_history(self, path: str, query_string: str) -> None:
        from .member_forces import KEY as MEMBERS_KEY, history_member_csv
        from .time_history import KIND, history_csv

        history = workspace_time_history
        try:
            query = parse_qs(query_string, max_num_fields=5, keep_blank_values=True)
            if any(len(v) != 1 for v in query.values()):
                raise ValueError("Choose one time history.")
            if path == "/time-history" and not query:
                self.send_page(render_page("Earthquake time history", self.time_history_setup()))
                return
            if path == "/example/time-history-suite" or (path == "/time-history" and "suite" in query and "record" not in query):
                self.show_record_suite(path, query)
                return
            extra = ""
            if path == "/example/time-history":
                raw = SEISMIC_RECORD.read_bytes()
                sources = {history.MODEL: SEISMIC_MODEL, **{history.GROUND[axis]: source for axis, source in SEISMIC_RECORDS.items()}}
                page = {"heading": "Ten-story frame in a synthetic earthquake", "back": ("Earthquake time history", "/time-history"),
                        "base": path}
                extra = ('<section class="diagnostics screen-only" aria-labelledby="next-heading"><h2 id="next-heading">Try your own building</h2>'
                         '<div class="panel padded"><p>Change the stories, the frame or the record and run it again. '
                         '<a href="/time-history">Set up an earthquake time history</a></p></div></section>')
            elif path == "/example/gust-history":
                raw = GUST_HISTORY.read_bytes()
                sources = {history.WIND: GUST_RECORD}
                page = {"heading": "Tower frame in gusting wind", "back": ("Frame analysis", "/example/frame-analysis"), "base": path}
            elif path == "/time-history" and "suite" in query:
                key, number = query.pop("suite")[0], query.pop("record")[0]
                folder = history.saved_folder(self.root, history.SUITE_STORE, key)
                summary = json.loads(workspace_frame.read_saved_file(folder / history.SUITE_RECORD, key))
                if not number.isascii() or not number.isdigit() or not 1 <= int(number) <= len(summary["records"]):
                    raise FileNotFoundError("Unknown record.")
                index = int(number) - 1
                row = summary["records"][index]
                turned = "exchanged" in query
                if turned and (query.pop("exchanged") != ["1"] or "exchanged" not in row):
                    raise FileNotFoundError("Unknown record.")
                raw = workspace_frame.read_saved_file(folder / history.suite_report(index, turned),
                                                      (row["exchanged"] if turned else row)["report_sha256"])
                applied = {"x": "y", "y": "x"} if turned else {"x": "x", "y": "y"}
                sources = {history.MODEL: folder / history.MODEL,
                           **{history.GROUND[axis]: folder / history.suite_file(index, applied[axis]) for axis in row["components"]}}
                page = {"heading": f'{row["name"]} · record {number} of {len(summary["records"])}'
                                   + (" · X and Y exchanged" if turned else ""),
                        "back": ("Record suite", history.suite_url(key)),
                        "base": history.suite_url(key, record=number, **({"exchanged": 1} if turned else {}))}
            elif path == "/time-history":
                key = query.pop("result")[0]
                folder = history.saved_folder(self.root, history.STORE, key)
                raw = workspace_frame.read_saved_file(folder / history.RECORD, key)
                sources = {filename: folder / filename for filename in history.ground_hashes(json.loads(raw))}
                page = {"heading": "Earthquake time history", "back": ("Earthquake time history", "/time-history"),
                        "base": history.history_url(key)}
            else:
                name, frame, key = (query.pop(part)[0] for part in ("name", "result", "gust"))
                case = self.stored_case_folder(name, {})
                if case is None:
                    raise FileNotFoundError("Unknown case.")
                folder = history.saved_folder(workspace_frame.saved_folder(case, frame), history.GUST_STORE, key)
                raw = workspace_frame.read_saved_file(folder / history.RECORD, key)
                sources = {history.WIND: folder / history.WIND}
                page = {"heading": f"{name} in gusting wind", "back": ("Frame analysis", workspace_frame.frame_url(name, frame)),
                        "base": history.gust_url(name, frame, key)}
            report = json.loads(raw)
            if report.get("kind") != KIND:
                raise ValueError("Unknown time history record.")
            if query == {"data": ["1"]}:
                self.send_content(raw, "application/json; charset=utf-8", 200)
                return
            if "file" in query:
                filename = query["file"][0]
                if len(query) != 1:
                    raise ValueError("Choose one time history file.")
                if filename == history.RECORD:
                    data = raw
                elif filename == history.HISTORY:
                    data = history_csv(report).encode()
                elif filename == history.MEMBER_FILE and MEMBERS_KEY in report:
                    data = history_member_csv(report).encode()
                else:
                    data = sources[filename].read_bytes()
                    digests = {history.WIND: "wind_record"} if history.WIND in sources else history.ground_hashes(report)
                    if sha256(data).hexdigest() != report["sha256"][digests[filename]]:
                        raise ValueError("A saved time history file differs from its verification fingerprint.")
                mime = {"json": "application/json", "csv": "text/csv"}.get(filename.rsplit(".", 1)[1], "text/plain")
                self.send_content(data, mime + "; charset=utf-8", 200, attachment=filename)
                return
            if query:
                raise ValueError("Unknown time history option.")
        except FileNotFoundError:
            self.send_error(404, "Saved time history unavailable")
            return
        except (ValueError, OSError, KeyError, TypeError):
            self.send_error(400, "Invalid time history request")
            return
        body = history.render_history(report, heading=page["heading"], context=history.history_context(report),
                                      back=page["back"], base=page["base"], extra=extra, digest=sha256(raw).hexdigest())
        self.send_page(render_page("Time history", body))

    def time_history_setup(self, values=None, error="") -> str:
        from . import workspace_spectrum

        return workspace_time_history.setup_page(self.token, self.root, values, error, workspace_spectrum.saved(self.root))

    def send_floor_weight(self, query_string: str) -> None:
        from .workspace_time_history import FLOOR_WEIGHT_FIELDS, floor_weight_answer

        try:
            query = parse_qs(query_string, max_num_fields=len(FLOOR_WEIGHT_FIELDS), keep_blank_values=True, strict_parsing=True)
            if any(len(value) != 1 for value in query.values()) or not set(query) <= set(FLOOR_WEIGHT_FIELDS):
                raise ValueError("Describe one building.")
        except ValueError:
            self.send_error(400)
            return
        try:
            worked = floor_weight_answer({key: value[0] for key, value in query.items()})
        except ValueError as error:
            worked = {"error": str(error)}
        self.send_content(json.dumps(worked, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8", 200)

    def send_site_spectrum(self, query_string: str) -> None:
        from .site_spectrum import site_spectrum

        try:
            query = parse_qs(query_string, max_num_fields=3, keep_blank_values=True, strict_parsing=True)
            if any(len(v) != 1 for v in query.values()) or not {"site_zone", "site_class"} <= set(query) <= set(
                    workspace_time_history.SITE_FIELDS):
                raise ValueError("Choose one site.")
        except ValueError:
            self.send_error(400)
            return
        try:
            site = workspace_time_history.chosen_site({key: value[0] for key, value in query.items()})
            if site is None:
                raise ValueError("Choose the seismic zone.")
            worked = site_spectrum(site)
        except ValueError as error:
            worked = {"error": str(error)}
        self.send_content(json.dumps(worked).encode("utf-8"), "application/json; charset=utf-8", 200)

    def show_response_spectrum(self, path: str, query_string: str) -> None:
        from .load_combinations import combination_csv
        from .member_forces import KEY as MEMBERS_KEY, member_csv
        from .seismic_design import KEY as DESIGN_KEY, beam_csv, column_csv, design_csv, joint_csv
        from .spectrum_analysis import KIND, modes_csv, story_csv
        from . import workspace_spectrum as spectrum

        try:
            query = parse_qs(query_string, max_num_fields=3, keep_blank_values=True)
            if any(len(v) != 1 for v in query.values()):
                raise ValueError("Choose one response spectrum analysis.")
            extra = ""
            if path == "/example/response-spectrum":
                raw = SPECTRUM_RECORD.read_bytes()
                model = SEISMIC_MODEL
                page = {"heading": "Ten-story frame under a design spectrum", "base": path}
                extra = ('<section class="diagnostics screen-only" aria-labelledby="next-heading"><h2 id="next-heading">Try your own building</h2>'
                         '<div class="panel padded"><p>Change the stories, the frame or the design spectrum and run it again: choose '
                         '<strong>No record: design spectrum only</strong> as the record source. '
                         '<a href="/time-history">Set up an earthquake time history</a></p></div></section>')
            else:
                key = query.pop("result")[0]
                folder = workspace_time_history.saved_folder(self.root, spectrum.STORE, key)
                raw = workspace_frame.read_saved_file(folder / spectrum.RECORD, key)
                model = folder / spectrum.MODEL
                page = {"heading": "Response spectrum analysis", "base": spectrum.spectrum_url(key)}
            report = json.loads(raw)
            if report.get("kind") != KIND:
                raise ValueError("Unknown response spectrum record.")
            if query == {"data": ["1"]}:
                self.send_content(raw, "application/json; charset=utf-8", 200)
                return
            if "file" in query:
                filename = query["file"][0]
                if len(query) != 1:
                    raise ValueError("Choose one response spectrum file.")
                if filename == spectrum.RECORD:
                    data = raw
                elif filename == spectrum.STORIES:
                    data = story_csv(report).encode()
                elif filename == spectrum.MODES:
                    data = modes_csv(report).encode()
                elif filename == spectrum.DESIGN_FILE and DESIGN_KEY in report:
                    data = design_csv(report).encode()
                elif filename == spectrum.MEMBER_FILE and MEMBERS_KEY in report.get(DESIGN_KEY, {}):
                    data = member_csv(report, report[DESIGN_KEY]).encode()
                elif filename == spectrum.COMBINATION_FILE and spectrum.present(report):
                    data = combination_csv(report, report[DESIGN_KEY]).encode()
                elif filename == workspace_beam_design.FILE and workspace_beam_design.present(report):
                    data = beam_csv(report).encode()
                elif filename == workspace_column_design.FILE and workspace_column_design.present(report):
                    data = column_csv(report).encode()
                elif filename == workspace_joint_design.FILE and workspace_joint_design.present(report):
                    data = joint_csv(report).encode()
                elif workspace_bar_layout.holds(report, filename):
                    data = workspace_bar_layout.content_of(report, filename).encode()
                elif filename == spectrum.MODEL:
                    data = model.read_bytes()
                    if sha256(data).hexdigest() != report["sha256"]["model"]:
                        raise ValueError("A saved response spectrum file differs from its verification fingerprint.")
                else:
                    raise ValueError("Unknown response spectrum file.")
                mime = DOWNLOAD_TYPES[filename.rsplit(".", 1)[1]]
                self.send_content(data, mime + "; charset=utf-8", 200, attachment=filename)
                return
            if query:
                raise ValueError("Unknown response spectrum option.")
        except FileNotFoundError:
            self.send_error(404, "Saved response spectrum analysis unavailable")
            return
        except (ValueError, OSError, KeyError, TypeError):
            self.send_error(400, "Invalid response spectrum request")
            return
        body = spectrum.render_spectrum(report, heading=page["heading"], back=("Earthquake time history", "/time-history"),
                                        base=page["base"], extra=extra, digest=sha256(raw).hexdigest())
        self.send_page(render_page("Response spectrum analysis", body))

    def calculate_time_history(self) -> None:
        history = workspace_time_history
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        fields = {}
        try:
            body = self.read_post_body(history.SUITE_UPLOAD_LIMIT + 65536)
            if body is None:
                return
            values, filenames = multipart_upload(self.headers["Content-Type"], body, self.token,
                                                 (*history.FIELD_NAMES, *history.UPLOADS, "progress"), history.UPLOADS)
            if any(len(values.get(key, b"")) > 64 for key in (*history.FIELD_NAMES, "progress")):
                raise ValueError("Check the length of the input fields.")
            fields = {key: values.get(key, b"").decode("utf-8") for key in history.FIELD_NAMES}
            uploads = {axis: list(zip(filenames.get(f"record_{axis}", ()), values.get(f"record_{axis}", ()), strict=True))
                       for axis in history.GROUND}
            progress = values.get("progress", b"").decode("ascii", "replace")
            if fields["motion"] == history.SPECTRUM_SOURCE:
                from .workspace_spectrum import run_spectrum

                location = run_spectrum(self.root, fields, progress)
            else:
                location = history.run_ground_motion(self.root, fields, uploads, progress)
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except (ValueError, OSError) as error:
            self.send_page(render_page("Earthquake time history", self.time_history_setup(fields, str(error))), 422)
            return
        self.redirect_page(location)

    def calculate_gust_history(self) -> None:
        history = workspace_time_history
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        fields = {"name": "", "result": ""}
        try:
            body = self.read_post_body(history.UPLOAD_LIMIT + 65536)
            if body is None:
                return
            keys = ("name", "result", "source", "drift_limit")
            values, _ = multipart_upload(self.headers["Content-Type"], body, self.token, (*keys, "record", "progress"))
            if any(len(values.get(key, b"")) > 300 for key in (*keys, "progress")):
                raise ValueError("Check the length of the input fields.")
            fields = {key: values.get(key, b"").decode("utf-8") for key in keys}
            case = self.stored_case_folder(fields["name"], {})
            if case is None:
                self.send_error(404)
                return
            try:
                folder, files = self.frame_inputs(case, fields["result"])
            except (FileNotFoundError, KeyError):
                self.send_error(404, "Saved frame analysis unavailable")
                return
            key = history.run_gust(case, folder, files, history.gust_wind(fields, values.get("record", b"")), history.drift_limit(fields),
                                   values.get("progress", b"").decode("ascii", "replace"))
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except (ValueError, OSError) as error:
            name, frame = fields["name"], fields["result"]
            back = escape(workspace_frame.frame_url(name, frame))
            intro = (f'<nav class="case-nav" aria-label="Case navigation"><a href="{back}">← Frame analysis</a></nav>'
                     '<div class="page-head"><h1>Review the wind record</h1></div>')
            self.send_page(render_page("Gust time history", intro + history.gust_panel(name, frame, self.token, [], str(error))), 422)
            return
        self.redirect_page(history.gust_url(fields["name"], fields["result"], key))

    def show_project_frame(self, query_string: str) -> None:
        try:
            query = parse_qs(query_string, max_num_fields=4, keep_blank_values=True)
            if not {"name", "result"} <= query.keys() or any(len(v) != 1 for v in query.values()):
                raise ValueError("Choose a case and a saved frame analysis.")
            name, key = query.pop("name")[0], query.pop("result")[0]
            case = self.stored_case_folder(name, {})
            if case is None or not is_case_file(case / "stl-summary.json"):
                self.send_error(404)
                return
            folder = workspace_frame.saved_folder(case, key)
            raw = workspace_frame.read_saved_file(folder / workspace_frame.RECORD, key)
            report = json.loads(raw)
            if query == {"data": ["1"]}:
                self.send_content(raw, "application/json; charset=utf-8", 200)
                return
            if "file" in query:
                if len(query) != 1:
                    raise ValueError("Choose one frame analysis file.")

                def saved_input(filename):
                    digest = report["sha256"][workspace_frame.INPUT_HASHES[filename]]
                    return workspace_frame.read_saved_file(folder / filename, digest)

                self.send_frame_file(report, raw, query["file"][0], saved_input)
                return
            if query:
                raise ValueError("Unknown frame analysis option.")
            changed = sha256((case / "stl-summary.json").read_bytes()).hexdigest() != report["sha256"]["source_summary"]
        except FileNotFoundError:
            self.send_error(404, "Saved frame analysis unavailable")
            return
        except (ValueError, OSError, KeyError, TypeError):
            self.send_error(400, "Invalid saved frame analysis request")
            return
        frame = report["frame"]
        load_case = "" if report["load_case"] == name else f'{report["load_case"]} · '
        context = (f'{name} · {load_case}wind from {report["wind_from_deg"]:g}° · '
                   f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories')
        base = workspace_frame.frame_url(name, key)
        body = workspace_frame.render_frame(
            report, heading="Frame analysis", context=context, back=("Case results", case_url(name)),
            data_url=base + "&data=1", downloads=self.frame_downloads(base, report), source_changed=changed, digest=key)
        body += workspace_time_history.gust_panel(
            name, key, self.token, workspace_time_history.saved_histories(folder, workspace_time_history.GUST_STORE))
        self.send_page(render_page("Frame analysis", body))

    def calculate_project_frame(self, values: dict[str, str]) -> None:
        name, key = values.get("name", ""), values.get("key", "")
        folder = self.stored_case_folder(name, {})
        if folder is None or not is_case_file(folder / "stl-summary.json"):
            self.send_error(404)
            return
        loads, schedule, record = (self.story_exports.get(name, key, part) for part in ("csv", "schedule", "json"))
        if loads is None or schedule is None or record is None:
            self.show_story(name, error="The export has expired. Calculate the story loads again.", status=410)
            return
        source = json.loads(record)
        if source["screening_status"] != "screening_checks_passed":
            self.show_story(name, error="Frame analysis requires a screened pressure case.", status=422)
            return
        stories = source["stories"]
        try:
            model = workspace_frame.model_bytes(values, stories)
            limit = workspace_frame.drift_limit(values)
            result = workspace_frame.run_frame_analysis(folder, loads, schedule, model, source["source_summary_sha256"], limit,
                                                        workspace_frame.analysis_options(values))
        except (OSError, ValueError) as error:
            form = workspace_frame.setup_form(name, key, self.token, stories, values, str(error))
            back = escape(case_url(name))
            intro = f'<nav class="case-nav"><a href="{back}">← Case results</a></nav><div class="page-head"><h1>Review frame inputs</h1></div>'
            self.send_page(render_page("Review frame inputs", intro + form), 422)
            return
        self.redirect_page(workspace_frame.frame_url(name, result))

    def calculate_project_response(self, values: dict[str, str]) -> None:
        name, key = values.get("name", ""), values.get("key", "")
        folder = self.stored_case_folder(name, {})
        if folder is None or not is_case_file(folder / "stl-summary.json"):
            self.send_error(404)
            return
        baseline = values.get("baseline")
        fingerprints = None
        if baseline is not None:
            try:
                if key:
                    raise ValueError("Choose one saved model.")
                saved = project_response.saved_folder(folder, baseline)
                source = read_record(project_response.read_saved_file(saved / project_response.RECORD, baseline))
                fingerprints = source["sha256"]
                loads = project_response.read_saved_file(saved / project_response.LOADS, fingerprints["structural_csv"])
                schedule = project_response.read_saved_file(saved / project_response.SCHEDULE, fingerprints["schedule_csv"])
                stories = project_response.variant_stories(source)
                source_digest = fingerprints["source_summary"]
            except (OSError, ValueError):
                self.send_error(400, "The saved model or its inputs are unavailable")
                return
        else:
            loads, schedule, record = (self.story_exports.get(name, key, part) for part in ("csv", "schedule", "json"))
            if loads is None or schedule is None or record is None:
                self.show_story(name, error="The export has expired. Calculate the story loads again.", status=410)
                return
            source = json.loads(record)
            if source["screening_status"] != "screening_checks_passed":
                self.show_story(name, error="Building response requires a screened pressure case.", status=422)
                return
            stories, source_digest = source["stories"], source["source_summary_sha256"]
        try:
            model = project_response.model_bytes(values, stories)
            result = project_response.run_project_response(folder, loads, schedule, model, source_digest, expected_sources=fingerprints)
        except (OSError, ValueError) as error:
            form = project_response.setup_form(name, baseline or key, self.token, stories, values, str(error), variant=baseline is not None)
            back = escape(case_url(name))
            intro = f'<nav class="case-nav"><a href="{back}">← Case results</a></nav><h1>Review response inputs</h1>'
            self.send_page(render_page("Review response inputs", intro + form), 422)
            return
        destination = comparison_url(name, baseline, result) if baseline and result != baseline else project_response.response_url(name, result)
        self.redirect_page(destination)

    def compare_project_responses(self, query_string: str) -> None:
        try:
            query = parse_qs(query_string, max_num_fields=8, keep_blank_values=True)
            if not {"name", "baseline", "candidate"} <= query.keys() or any(len(v) != 1 for v in query.values()):
                raise ValueError("Select two saved models.")
            name, baseline, candidate = (query.pop(k)[0] for k in ("name", "baseline", "candidate"))
            case = self.stored_case_folder(name, {})
            if case is None or not is_case_file(case / "stl-summary.json"):
                self.send_error(404)
                return
            raw = []
            for key in (baseline, candidate):
                saved = project_response.saved_folder(case, key)
                raw.append(project_response.read_saved_file(saved / project_response.RECORD, key))
            records = [read_record(data) for data in raw]
            result = compare_responses(*records, baseline, candidate)
            limit = query.pop("drift_limit_pct", [""])[0].strip()
            limit_error = ""
            try:
                result = with_drift_check(result, limit or None)
            except DriftLimitError as error:
                if "file" in query:
                    raise
                limit_error = str(error)
            if query == {"file": ["json"]}:
                content = (json.dumps(result, indent=2, allow_nan=False) + "\n").encode()
                self.send_content(content, "application/json", 200, attachment="response-comparison.json")
                return
            current = sha256((case / "stl-summary.json").read_bytes()).hexdigest()
            changed = any(current != rec["sha256"]["source_summary"] for rec in records)
            form = query.pop("file", None)
            options = {k: v[0] for k, v in query.items()}
            if form == ["html"]:
                report = comparison_report(result, records, raw, options, source_changed=changed)
                self.send_content(report.encode("utf-8"), "text/html; charset=utf-8", 200, attachment="response-comparison.html")
                return
            if form is not None:
                raise ValueError("Unknown comparison export.")
            body = comparison_view(name, result, records, options, changed, limit=limit, error=limit_error)
        except FileNotFoundError:
            self.send_error(404, "Saved response unavailable")
            return
        except (ValueError, OSError, KeyError, TypeError):
            self.send_error(400, "Invalid saved comparison request")
            return
        self.send_page(render_page("Compare building responses", body, extra_css="drift-check.css"), 422 if limit_error else 200)

    def show_project_response(self, query_string: str) -> None:
        try:
            query = parse_qs(query_string, max_num_fields=5, keep_blank_values=True)
            if not {"name", "result"} <= query.keys() or any(len(v) != 1 for v in query.values()):
                raise ValueError("Choose a case and a saved result.")
            name, key = query.pop("name")[0], query.pop("result")[0]
            case = self.stored_case_folder(name, {})
            if case is None or not is_case_file(case / "stl-summary.json"):
                self.send_error(404)
                return
            folder = project_response.saved_folder(case, key)
            raw = project_response.read_saved_file(folder / project_response.RECORD, key)
            report = json.loads(raw)
            if query == {"edit": ["1"]}:
                stories = project_response.variant_stories(report)
                values = project_response.variant_values(report["model"], stories)
                form = project_response.setup_form(name, key, self.token, stories, values, variant=True)
                back = escape(project_response.response_url(name, key))
                heading = f'<nav class="case-nav"><a href="{back}">← Baseline response</a></nav><h1>Edit a model copy</h1>'
                self.send_page(render_page("Edit a model copy", heading + form))
                return
            if "file" in query:
                if len(query) != 1:
                    raise ValueError("Choose one response file.")
                filename = query["file"][0]
                if filename == project_response.HISTORY:
                    data = response_csv(report).encode()
                elif filename == project_response.RECORD:
                    data = raw
                elif filename in project_response.INPUT_HASHES:
                    saved_name = next(k for k in project_response.INPUT_HASHES if k == filename)
                    digest = report["sha256"][project_response.INPUT_HASHES[saved_name]]
                    data = project_response.read_saved_file(folder / saved_name, digest)
                else:
                    raise ValueError("Unknown response file.")
                mime = "text/csv" if filename.endswith(".csv") else "application/json"
                self.send_content(data, mime + "; charset=utf-8", 200, attachment=filename)
                return
            changed = sha256((case / "stl-summary.json").read_bytes()).hexdigest() != report["sha256"]["source_summary"]
            body = response_view(report, urlencode(query, doseq=True), project=(name, key), source_changed=changed)
        except FileNotFoundError:
            self.send_error(404, "Saved response unavailable")
            return
        except (ValueError, OSError, KeyError, TypeError):
            self.send_error(400, "Invalid saved response request")
            return
        self.send_page(render_page("Building response", body))

    def check_structural_import(self, values: dict[str, str]) -> None:
        name, key = values.get("name", ""), values.get("key", "")
        folder = self.story_target(name, False)
        if folder is None:
            self.send_error(404)
            return
        loads, schedule, record = (self.story_exports.get(name, key, part) for part in ("csv", "schedule", "json"))
        if loads is None or schedule is None or record is None:
            self.show_story(name, error="The export has expired. Calculate the story loads again.", status=410)
            return
        try:
            report = run_structural_import(folder, loads, schedule)
            if report["sha256"]["source_summary"] != json.loads(record)["source_summary_sha256"]:
                raise ValueError("The pressure case has changed. Calculate the story loads again.")
        except (OSError, ValueError) as error:
            self.show_story(name, error=str(error), status=422)
            return
        urls = self.story_exports.save_files(name, report, None, record_type="opensees")
        body = render_structural_import(report, urls.get("opensees", ""), case_url(name))
        self.send_page(render_page(IMPORT_TITLE, body))

    def show_story_directions(self, query: dict) -> None:
        if any(len(values) != 1 for values in query.values()):
            self.send_error(400)
            return
        if "example" in query:
            if query["example"] != ["1"] or set(query) - {"example", "case", "format"}:
                self.send_error(400)
                return
            name = "Tower and surroundings"
            folder = EXAMPLE_ROOT / EXAMPLE_NAME
            report = read_report(folder / "directional-story-loads.json")
            data = (folder / "directional-story-loads.csv").read_bytes()
            base = "/story-directions?example=1"
            exports = {ext: f"/download?name=tower&example=1&file=directional-story-loads.{ext}" for ext in ("csv", "json")}
            back = "/studies"
        else:
            name, key = query.get("name", [""])[0], query.get("key", [""])[0]
            record = self.story_exports.get(name, key, "json")
            data = self.story_exports.get(name, key, "csv")
            if record is None or data is None:
                self.send_error(404, "Export unavailable. Calculate the story loads again.")
                return
            report = json.loads(record)
            base = "/story-directions?" + urlencode({"name": name, "key": key})
            exports = story_export_urls(name, key, ("csv", "json"))
            back = "/study?" + urlencode({"name": name})
        if report.get("kind") != "stl_structural_load_cases":
            self.send_error(404)
            return
        selected = query.get("case", [None])[0]
        if "format" in query and (query["format"] != ["csv"] or selected is None):
            self.send_error(400)
            return
        if selected is None:
            body = (f'<nav class="case-nav" aria-label="Study navigation"><a href="{escape(back)}">← Wind direction study</a></nav>'
                    f'<div class="intro"><div><h1>Structural loads by direction</h1><p class="path">{escape(name)}</p></div></div>')
            body += render_study_story_result(report, {**exports, "directions": base})
            self.send_page(render_page("Structural loads by direction", body))
            return
        case = next((item for item in report["load_cases"] if item["id"] == selected), None)
        if case is None:
            self.send_error(404)
            return
        rows, subset = selected_csv(data, selected)
        if "format" in query:
            self.send_content(subset, "text/csv; charset=utf-8", 200, attachment=f"{selected}-story-loads.csv")
        else:
            self.send_page(render_page("Simultaneous story loads", render_direction(case, rows, base)))

    def send_story_export(self, name: str, query: dict) -> None:
        extension = query.get("format", [""])[0]
        key = query.get("key", [""])[0]
        content_types = {"csv": "text/csv; charset=utf-8", "json": "application/json; charset=utf-8",
                         "opensees": "application/json; charset=utf-8"}
        data = self.story_exports.get(name, key, extension) if extension in content_types else None
        if data is None:
            self.send_error(404)
            return
        filename = "structural-import.json" if extension == "opensees" else f"story-loads.{extension}"
        self.send_content(data, content_types[extension], 200, attachment=filename)

    def send_setup_error(self, values: dict[str, str], error: str, status: int) -> None:
        tower = self.path == "/new-tower"
        title = "Run the tower example" if tower else "Create rectangular case"
        self.send_page(render_page(title, setup_form(self.token, values, error, tower=tower)), status)

    def send_page(self, page: str, status: int = 200) -> None:
        try:
            path = urlsplit(self.path).path
        except ValueError:
            path = "/"
        self.send_content(mark_current(page, path).encode("utf-8", errors="replace"), "text/html; charset=utf-8", status)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        if self.command == "HEAD" or code < 400 or not hasattr(self, "root"):
            super().send_error(code, message, explain)
            return
        try:
            reason, detail = self.responses[code]
        except KeyError:
            reason, detail = "Error", ""
        self.log_error("code %d, message %s", code, message or reason)
        page = render_error(code, reason, message or detail)
        self.send_content(page.encode("utf-8", errors="replace"), "text/html; charset=utf-8", code)

    def send_content(self, content: bytes, content_type: str, status: int, *, attachment: str | None = None,
                     cache_control: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        if attachment is not None:
            if attachment.isascii():
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            else:
                self.send_header("Content-Disposition", 'attachment; filename="pressure-report.html"; '
                                 f"filename*=UTF-8''{quote(attachment, safe='')}")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_case_index(self) -> None:
        entries = []
        try:
            for folder in case_folders(self.root)[:400]:
                entries.append({"label": folder.name, "url": case_url(folder.name), "group": "Case"})
            for study in study_library(self.root)[:100]:
                name = study.directory.name
                entries.append({"label": name, "url": case_url(name).replace("/case?", "/study?", 1), "group": "Direction study"})
        except OSError:
            entries = []
        self.send_content(json.dumps(entries, ensure_ascii=False).encode("utf-8", errors="replace"),
                          "application/json; charset=utf-8", 200)

    def send_solver_progress(self, name: str, since: int = 0) -> None:
        folder = named_case_folder(self.root, name)
        with self.runs.unchanged():
            case = load_case(folder) if folder is not None else None
            progress = None if case is None else self.runs.progress(folder, case[0].status, since)
        if progress is None:
            self.send_error(404)
            return
        self.send_content(json.dumps(progress, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", 200)

    def send_activity(self) -> None:
        activity = self.runs.activity()
        for run in activity.values():
            url = case_url(run["name"])
            run["url"] = url.replace("/case?", "/study?", 1) if run["kind"] == "study" else url
        self.send_content(json.dumps(activity, ensure_ascii=False).encode("utf-8", errors="replace"),
                          "application/json; charset=utf-8", 200)

    def send_study_progress(self, study: DirectionStudy, since: int = 0) -> None:
        with self.runs.unchanged():
            reported = 0
            for name, _ in study.cases:
                case = load_case(study.directory / name)
                if case is not None and case[0].status in ("passed", "review"):
                    reported += 1
            progress = self.runs.study_progress(study.directory.name, reported, len(study.cases), since)
        self.send_content(json.dumps(progress, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", 200)

    def scoped_case(self, name: str, query: dict) -> Path | None:
        studies = query.get("study", [])
        if not studies:
            return named_case_folder(self.root, name)
        study = named_study(self.root, studies[0]) if len(studies) == 1 else None
        if study is None or not any(case == name for case, _ in study.cases):
            return None
        return named_case_folder(study.directory, name)

    def case_page(self, name: str, query: dict) -> str | None:
        folder = self.stored_case_folder(name, {"study": query["study"]} if "study" in query else {})
        if folder is None:
            return None
        studies = query.get("study", [])
        if studies:
            study = studies[0]
            return_url = case_url(study).replace("/case?", "/study?", 1)
            return render_case(folder.parent, name, return_url=return_url, study=study)
        try:
            saved = project_response.saved_links(folder, name)
        except (ValueError, OSError):
            saved = '<p class="form-error">Saved building responses are unavailable.</p>'
        try:
            saved += workspace_frame.saved_links(folder, name)
        except (ValueError, OSError):
            saved += '<p class="form-error">Saved frame analyses are unavailable.</p>'
        return render_case(self.root, name, self.runs, self.token, return_url=listing_url(*listing_options(query)), saved_responses=saved)

    def result_folder(self, name: str, query: dict) -> Path | None:
        if "example" in query:
            if query["example"] == ["1"] and name == EXAMPLE_NAME and "study" not in query:
                return named_case_folder(EXAMPLE_ROOT, EXAMPLE_NAME)
            return None
        return self.scoped_case(name, query)

    def calculate_coherence(self) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        fields = {}
        try:
            body = self.read_post_body(2 * WIND_RECORD_LIMIT + 8192)
            if body is None:
                return
            keys = ("source", "kind", "separation", "orientation", "segment")
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token, ("probe_a", "probe_b", *keys))
            if any(len(values.get(key, b"")) > 1200 for key in keys):
                raise ValueError("Instrument metadata is too long.")
            fields = {key: values.get(key, b"").decode("utf-8") for key in keys}
            if not all(names.get(key) for key in ("probe_a", "probe_b")) or len(fields["source"]) > 300:
                raise ValueError("Choose both CSV files and provide a source of up to 300 characters.")
            report = analyze_coherence(values["probe_a"], values["probe_b"], fields["source"], fields["kind"],
                                       float(fields["separation"]), fields["orientation"],
                                       int(fields["segment"]) if fields["segment"] else None)
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except (ValueError, csv.Error, OverflowError) as error:
            self.send_page(render_page("Paired wind probes", coherence_form(self.token, fields, error=str(error))), 422)
            return
        self.send_page(render_page("Paired wind probes", coherence_form(self.token, fields, report)))

    def calculate_wind_record(self) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        fields = {}
        try:
            body = self.read_post_body(WIND_RECORD_LIMIT + 8192)
            if body is None:
                return
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token,
                                             ("record", "source", "kind", "height", "window"))
            fields = {key: values.get(key, b"").decode("utf-8") for key in ("source", "kind", "height", "window")}
            if not names.get("record") or len(fields["source"]) > 300:
                raise ValueError("Choose a velocity CSV and provide a source of up to 300 characters.")
            report = analyze_wind_record(values["record"], fields["source"], fields["kind"], float(fields["height"]),
                                         float(fields["window"]) if fields["window"] else None,
                                         preview=True)
        except PermissionError:
            self.send_error(403)
            return
        except TimeoutError:
            self.send_error(408)
            return
        except (ValueError, csv.Error, OverflowError) as error:
            self.send_page(render_page("Wind record", record_form(self.token, fields, error=str(error))), 422)
            return
        self.send_page(render_page("Wind record", record_form(self.token, fields, report)))

    def stored_case_folder(self, name: str, query: dict) -> Path | None:
        if "example" in query:
            if query["example"] != ["1"] or name != EXAMPLE_NAME or "study" in query:
                return None
            return named_case_folder(EXAMPLE_ROOT, EXAMPLE_NAME)
        root = self.root
        if "study" in query:
            study = next((read_study(entry) for entry in root.iterdir() if [entry.name] == query["study"]), None)
            if study is None or not any(case == name for case, _ in study.cases):
                return None
            root = study.directory
        return next((entry for entry in root.iterdir() if entry.name == name and is_case_folder(entry)), None)

    def send_pressure_report(self, name: str, query: dict) -> None:
        folder = self.stored_case_folder(name, query)
        case = load_case(folder) if folder is not None else None
        if case is None or case[1].get("kind") != "stl_steady_rans":
            self.send_error(404, "A solved steady STL case is required")
            return
        entry, report = case
        try:
            page = pressure_report(folder, report, STATUS_LABELS[entry.status], study=query.get("study", [None])[0])
        except (ValueError, csv.Error) as error:
            self.send_page(render_page("Pressure report unavailable", f'<p role="alert">{escape(str(error))}</p>'), 422)
            return
        except (KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            self.send_error(422, "The case summary is incomplete or invalid")
            return
        label = "".join(c for c in folder.name[:63] if c.isalnum() or c in "-_") or "case"
        self.send_content(page.encode("utf-8"), "text/html; charset=utf-8", 200, attachment=f"{label}-pressure-report.html")

    def send_shape(self, name: str, query: dict) -> None:
        layer = query.get("layer", ["geometry"])
        if layer not in (["geometry"], ["pressure"]):
            self.send_error(400)
            return
        folder = self.result_folder(name, query)
        surface = preview_surface(folder) if folder is not None else None
        if surface is None:
            self.send_error(404)
            return
        try:
            data = shape_preview(surface)
        except (OverflowError, ValueError) as error:
            body = json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8")
            self.send_content(body, "application/json; charset=utf-8", 422)
            return
        frame = (data["center_m"], data["span_m"])
        context_surface = preview_surface(folder, Path(CONTEXT_SURFACE))
        pressure_files = {}
        if is_case_file(folder / "stl-summary.json"):
            if is_case_file(folder / PRESSURE_FILENAME):
                pressure_files["pressure"] = folder / PRESSURE_FILENAME
            if context_surface is not None and is_case_file(folder / "context_pressure.csv"):
                pressure_files["context_pressure"] = folder / "context_pressure.csv"
        if layer == ["pressure"]:
            data = {}
            for key, path in pressure_files.items():
                try:
                    data[key] = pressure_preview(path, *frame)
                except (OSError, ValueError, OverflowError, csv.Error) as error:
                    data[f"{key}_error"] = str(error)
        else:
            try:
                wind = Job.read_case(folder).wind
            except (OSError, ValueError, OverflowError, RecursionError):
                pass
            else:
                data["wind_from_deg"] = wind.from_deg
                data["wind_towards_xy"] = wind.direction
            if context_surface is not None:
                try:
                    data["surroundings"] = shape_preview(context_surface, frame=frame)
                except (OSError, ValueError, OverflowError) as error:
                    data["context_error"] = str(error)
            data["pressure_available"] = "pressure" in pressure_files or (
                "surroundings" in data and "context_pressure" in pressure_files
            )
        body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_content(body, "application/json; charset=utf-8", 200)

    def send_surface(self, name: str, query: dict) -> None:
        folder = self.stored_case_folder(name, query)
        if folder is None:
            self.send_error(404)
            return
        sample = sample_iteration(query)
        try:
            scene = (surface_scene(folder) if sample is None
                     else live_surface(folder, sample, geometry=query.get("values") != ["1"]))
            body = json.dumps(scene, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except FileNotFoundError:
            self.send_error(404)
            return
        except (OSError, OverflowError, ValueError) as error:
            body = json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8")
            self.send_content(body, "application/json; charset=utf-8", 422)
            return
        self.send_content(body, "application/json; charset=utf-8", 200)

    def send_history(self, name: str, query: dict) -> None:
        folder = self.result_folder(name, query)
        if folder is None or not is_case_file(folder / HISTORY_FILE):
            self.send_error(404)
            return
        try:
            data = residual_history_preview(folder / HISTORY_FILE)
        except (ValueError, csv.Error) as error:
            body = json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8")
            self.send_content(body, "application/json; charset=utf-8", 422)
            return
        body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_content(body, "application/json; charset=utf-8", 200)

    def download(self, query_string: str) -> None:
        try:
            query = parse_qs(query_string, errors="surrogatepass", max_num_fields=16)
        except ValueError:
            self.send_error(400)
            return
        names, filenames = query.get("name", []), query.get("file", [])
        folder = self.result_folder(names[0], query) if len(names) == 1 else None
        filename = filenames[0] if len(filenames) == 1 else ""
        public_file = filename in EXPORTS or (query.get("example") == ["1"] and filename in EXAMPLE_EXPORTS)
        if folder is None or not public_file or not is_case_file(folder / filename):
            self.send_error(404)
            return
        try:
            stream = (folder / filename).open("rb")
        except OSError:
            self.send_error(404)
            return
        with stream:
            length = fstat(stream.fileno()).st_size
            content_type = "text/csv" if filename.endswith(".csv") else "application/json"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            remaining = length
            while remaining and (part := stream.read(min(remaining, 65536))):
                self.wfile.write(part)
                remaining -= len(part)


def workspace_server(root: Path, port: int, launcher: str | None = None) -> ThreadingHTTPServer:
    if not 0 <= port <= 65535:
        raise ValueError("workspace port must be between 0 and 65535")
    root = root.resolve()
    if root.exists() and not root.is_dir():
        raise ValueError("workspace root must be a directory")
    root.mkdir(parents=True, exist_ok=True)
    handler = partial(WorkspaceHandler, root=root, token=token_urlsafe(32), runs=LocalRuns(resolve_launcher(launcher)),
                      exports=StoryExports())
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve_workspace(root: Path, port: int, launcher: str | None = None) -> None:
    with workspace_server(root, port, launcher) as server:
        print(f"Windforma workspace: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
