"""Local browser workspace for Windforma case folders."""

import csv
from dataclasses import dataclass
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from io import StringIO
import json
from math import isfinite
from os import fstat
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from urllib.parse import parse_qs, urlencode, urlsplit
from xml.etree.ElementTree import ParseError

from .abl_profile import inlet_profile
from .case import prepare_case
from .config import Job, Wind
from .directional_envelope import directional_envelope
from .stl_comparison import compare_stl_solves
from .stl_context import CONTEXT_SURFACE
from .stl_direction_envelope import stl_direction_envelope
from .stl_story_loads import collect_story_load_cases, transfer_story_loads_data
from .transient import PLAN_FILE as TRANSIENT_PLAN, SUMMARY_FILE as TRANSIENT_SUMMARY
from .transient_loads import export_load_series, load_window
from .workspace_compare import MODES, comparison_form
from .workspace_geometry import STL_LIMIT, geometry_upload, inspect_geometry, multipart_upload, render_geometry_form
from .workspace_history import HISTORY_FILE, render_residual_history, residual_history_preview
from .workspace_runs import STL_MESH_REPORT, STL_PREPARATION, LocalRuns, record_workspace_box
from .workspace_setup import (
    STL_SETUP_FIELDS, duplicate_case_form, duplicate_workspace_case, prepare_workspace_stl, setup_form, setup_job,
)
from .workspace_story import STORY_LIMIT, StoryExports, render_story_form
from .workspace_studies import DirectionStudy, named_study, prepare_workspace_study, render_new_study, study_library
from .workspace_taps import TAP_LIMIT, render_tap_form, tap_report
from .workspace_transient import model_time_form, requested_window
from .workspace_view import PRESSURE_FILENAME, pressure_preview, preview_surface, render_shape_preview, shape_preview
from .workspace_yplus import wall_range_form


ASSETS = files("windforma").joinpath("workspace_assets")
REPORTS = (
    ("stl-summary.json", "STL 건물"),
    ("abl-summary.json", "빈 대기경계층"),
    ("summary.json", "직육면체"),
)
TRANSIENT_GEOMETRY = "직육면체 · 비정상"
TRANSIENT_STL_GEOMETRY = "STL 건물 · 비정상"
REPORT_LIMIT = 1024 * 1024
PAGE_SIZE = 40
STATUS_LABELS = {
    "passed": "수치 검사 통과", "review": "수치 검사 검토", "unavailable": "보고서 확인 필요",
    "meshed": "격자 검사 완료", "prepared": "입력 준비",
    "transient_complete": "비정상 실행 완료", "transient_pending": "비정상 결과 대기",
}
PATCH_LABELS = {
    "ground": "지면", "building": "대상 건물", "context": "주변 건물", "roof": "지붕",
    "east": "동쪽 외벽", "west": "서쪽 외벽", "north": "북쪽 외벽", "south": "남쪽 외벽",
}
EXPORTS = {
    "facade_pressure.csv": "외벽 압력",
    "building_pressure.csv": "대상 건물 압력",
    "context_pressure.csv": "주변 건물 압력",
    "convergence.csv": "수렴 이력",
    "summary.json": "계산 요약",
    "stl-summary.json": "계산 요약",
    "abl-summary.json": "대기경계층 요약",
    TRANSIENT_SUMMARY: "비정상 해석 요약",
    TRANSIENT_PLAN: "모형 시간 계획",
    "inputs.json": "해석 입력",
    "geometry-import.json": "STL 원본과 좌표 변환 기록",
    "target-transform.json": "대상 건물 좌표 변환",
    STL_MESH_REPORT: "격자 검사 결과",
}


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
    return (not folder.name.startswith(".") and not folder.is_symlink() and folder.is_dir()
            and is_case_file(folder / "inputs.json"))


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
        status = "transient_complete" if report.get("kind") == "transient_urans_execution" else "unavailable"
        geometry = TRANSIENT_STL_GEOMETRY if report.get("geometry") == "stl" else TRANSIENT_GEOMETRY
        return CaseEntry(folder.name, geometry, status), report
    if is_case_file(folder / TRANSIENT_PLAN):
        report = read_report(folder / TRANSIENT_PLAN)
        status = "transient_pending" if report.get("kind") == "transient_urans_plan" else "unavailable"
        geometry = TRANSIENT_STL_GEOMETRY if report.get("geometry") == "stl" else TRANSIENT_GEOMETRY
        return CaseEntry(folder.name, geometry, status), {"plan": report}
    for filename, geometry in REPORTS:
        if is_case_file(folder / filename):
            report = read_report(folder / filename)
            return CaseEntry(folder.name, geometry, case_status(report)), report
    if is_case_file(folder / "stl-checked-mesh.json"):
        mesh = folder / STL_MESH_REPORT
        return CaseEntry(folder.name, "STL 건물", "meshed"), read_report(mesh) if is_case_file(mesh) else {}
    if is_case_file(folder / "stl-mesh.json"):
        return CaseEntry(folder.name, "STL 건물", "prepared"), {}
    if is_case_file(folder / ".windforma-empty-abl"):
        return CaseEntry(folder.name, "빈 대기경계층", "prepared"), {}
    if is_case_file(folder / "run-openfoam.sh"):
        return CaseEntry(folder.name, "직육면체", "prepared"), {}
    return CaseEntry(folder.name, "유형 미확인", "prepared"), {}


def case_folders(root: Path) -> list[Path]:
    return sorted((folder for folder in root.iterdir() if is_case_folder(folder)),
                  key=lambda path: (path.name.casefold(), path.name))


def scan_cases(folders: list[Path]) -> list[CaseEntry]:
    return [case[0] for folder in folders if (case := load_case(folder)) is not None]


def status_badge(entry: CaseEntry) -> str:
    return f'<span class="status {entry.status}">{STATUS_LABELS[entry.status]}</span>'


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
            '<table><caption class="visually-hidden">해석 케이스</caption><thead><tr>'
            '<th scope="col">케이스</th><th scope="col">해석 유형</th><th scope="col">상태</th>'
            f'</tr></thead><tbody>{rows}</tbody></table>'
        )
    elif folders:
        cases = '<p class="empty">조건에 맞는 케이스가 없습니다. <a href="/">검색 조건 지우기</a></p>'
    else:
        cases = '<p class="empty">이 폴더에 해석 케이스가 없습니다. 기존 케이스의 상위 폴더를 지정해 실행하세요.</p>'
    filters = ""
    if folders:
        options = ['<option value="">모든 상태</option>']
        for value, label in STATUS_LABELS.items():
            selected = " selected" if value == status else ""
            options.append(f'<option value="{value}"{selected}>{label}</option>')
        filters = f'''
        <form action="/" role="search" aria-label="케이스 검색" class="filters">
          <label>케이스 이름 <input type="search" name="q" maxlength="160" value="{escape(search)}"></label>
          <label>상태 <select name="status">{"".join(options)}</select></label>
          <button type="submit">찾기</button>
        </form>'''
    total = f"{total_matches:,} / {len(folders):,}" if keyword or status else f"{total_matches:,}"
    pager = ""
    if page_count > 1:
        previous = f'<a href="{escape(listing_url(search, status, page - 1))}" rel="prev">← 이전</a>' if page > 1 else ""
        following = (f'<a href="{escape(listing_url(search, status, page + 1))}" rel="next">다음 →</a>'
                     if page < page_count else "")
        pager = (f'<nav class="pager" aria-label="케이스 페이지">{previous}<span aria-current="page">'
                 f'{page:,} / {page_count:,} 페이지</span>{following}</nav>')
    return render_page("해석 케이스", f'''
    <div class="intro"><div><h1>해석 케이스</h1><p class="path">{escape(str(root))}</p></div>
      <div class="intro-actions"><a class="secondary" href="/studies">풍향 연구</a>
        <a class="secondary" href="/geometry">STL 검사</a>
        <a class="primary" href="/new">케이스 만들기</a></div></div>
    {filters}
    <p class="count">{total}개 케이스</p>
    <section class="panel" aria-label="케이스 목록">{cases}</section>
    {pager}''')


def render_studies(root: Path) -> str:
    rows = []
    for study in study_library(root):
        name = study.directory.name
        url = case_url(name).replace("/case?", "/study?", 1)
        rows.append(f'<tr><th scope="row"><a href="{url}">{escape(name)}</a></th>'
                    f'<td>{study.geometry}</td><td>{len(study.cases):,}개 풍향</td></tr>')
    table = ('<table><thead><tr><th scope="col">연구</th><th scope="col">해석 유형</th>'
             f'<th scope="col">설정 풍향</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')
    body = table if rows else '<p class="empty">이 폴더에 저장된 풍향 연구가 없습니다.</p>'
    return render_page("풍향 연구", f'''
      <nav class="case-nav" aria-label="연구 탐색"><a href="/">← 해석 케이스</a></nav>
      <div class="intro detail-intro"><div><h1>풍향 연구</h1><p class="path">{escape(str(root))}</p></div></div>
      <section class="panel" aria-label="풍향 연구 목록">{body}</section>''')


def render_study(study: DirectionStudy, runs: LocalRuns, token: str, error: str = "") -> str:
    rows = []
    reported = passed = 0
    for name, angle in study.cases:
        case = load_case(study.directory / name)
        if case is not None:
            entry, _ = case
            reported += entry.status in ("passed", "review")
            passed += entry.status == "passed"
            status = status_badge(entry)
            case_link = escape(case_url(name, study.directory.name))
            label = f'<a href="{case_link}">{name}</a>'
        else:
            status = '<span class="status unavailable">케이스 확인 필요</span>'
            label = name
        rows.append(f'<tr><th scope="row">{angle:g}°</th><td>{label}</td><td>{status}</td></tr>')
    title = study.directory.name
    actions = []
    if reported == len(study.cases):
        url = case_url(title).replace("/case?", "/study-loads?", 1)
        actions.append(f'<a class="secondary" href="{url}">풍향별 하중 비교</a>')
        if study.imported:
            url = case_url(title).replace("/case?", "/study-story?", 1)
            actions.append(f'<a class="secondary" href="{url}">풍향별 구조 하중</a>')
    links = f'<div class="intro-actions study-actions">{"".join(actions)}</div>' if actions else ""
    study_url = case_url(title).replace("/case?", "/study?", 1)
    controls = runs.study_controls(study.directory, token, reported, len(study.cases), study_url)
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return render_page(title, f'''
      <nav class="case-nav" aria-label="연구 탐색"><a href="/studies">← 풍향 연구</a></nav>
      <div class="intro detail-intro"><div><h1>{escape(title)}</h1><p class="path">{study.geometry}</p></div></div>
      <p class="count">결과 {reported:,} / {len(study.cases):,}개 · 수치 검사 통과 {passed:,}개</p>
      {alert}
      {controls}
      {links}
      <section class="panel" aria-label="풍향별 상태">
        <table><thead><tr><th scope="col">불어오는 풍향</th><th scope="col">케이스</th>
          <th scope="col">저장 상태</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </section>''')


def render_study_loads(study: DirectionStudy) -> str:
    name = study.directory.name
    back = case_url(name).replace("/case?", "/study?", 1)
    try:
        report = (stl_direction_envelope(study.directory, saved_only=True) if study.imported
                  else directional_envelope(study.directory))
        gap = report["angular_coverage"]["widest_gap"]["gap_deg"]
        quantities = (("순풍 하중", "along_wind_force_n", "kN"), ("횡풍 하중", "cross_wind_force_n", "kN"),
                      ("전도 모멘트", "overturning_moment_nm", "kN·m"), ("비틀림", "base_torsion_nm", "kN·m"))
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
            status = "통과" if sample["screening_status"] == "screening_checks_passed" else "검토"
            values = "".join(f'<td>{sample["loads"][key] / 1000:,.3f}</td>' for _, key, _ in quantities)
            angles.append(f'<tr><th scope="row"><a href="{url}">{sample["wind_from_deg"]:g}°</a></th>{values}<td>{status}</td></tr>')
        body = f'''
          <p class="count">해석한 풍향 {len(angles)}개 · 수치 검사 통과 {report['screening_pass_count']}개 · 최대 풍향 간격 {gap:g}°</p>
          <section class="panel geometry-bounds" aria-label="하중 범위">
            <table><caption>계산한 풍향의 최소·최대</caption><thead><tr><th scope="col">항목</th>
              <th scope="col">최소 (풍향)</th><th scope="col">최대 (풍향)</th></tr></thead>
              <tbody>{"".join(extremes)}</tbody></table>
          </section>
          <div class="panel table-scroll" role="region" aria-label="풍향별 하중" tabindex="0">
            <table><thead><tr><th scope="col">풍향</th><th scope="col">순풍 (kN)</th><th scope="col">횡풍 (kN)</th>
              <th scope="col">전도 (kN·m)</th><th scope="col">비틀림 (kN·m)</th><th scope="col">수치 검사</th></tr></thead>
              <tbody>{"".join(angles)}</tbody></table>
          </div>'''
    except (KeyError, OSError, TypeError, ValueError) as error:
        body = f'<p class="form-error" role="alert">풍향별 하중을 읽을 수 없습니다. {escape(str(error))}</p>'
    return render_page("풍향별 하중 비교", f'''
      <nav class="case-nav" aria-label="연구 탐색"><a href="{back}">← 풍향 연구</a></nav>
      <div class="intro detail-intro"><div><h1>풍향별 하중 비교</h1><p class="path">{escape(name)}</p></div></div>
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
        ("최대 초기 잔차", max(residual_values, default=None), quality.get("residual_limit"), ".3g", False),
        ("힘 계수 최대 변동폭", max(forces, default=None), quality.get("relative_load_variation_limit"), ".3g", False),
        ("모멘트 계수 최대 변동폭", max(moments, default=None), quality.get("relative_load_variation_limit"), ".3g", False),
        ("하중 검사에 사용한 반복 수", quality.get("load_window_samples"),
         quality.get("required_load_window_samples"), ".0f", True),
    )
    rows = []
    for label, actual, limit, precision, exact_match in checks:
        if not is_finite_number(actual) or not is_finite_number(limit):
            continue
        comparison = "=" if exact_match else "≤"
        passed = actual == limit if exact_match else actual <= limit
        state, badge = ("passed", "통과") if passed else ("review", "검토")
        rows.append(f'<tr><th scope="row">{label}</th><td>{actual:{precision}}</td>'
                    f'<td>{comparison} {limit:{precision}}</td><td><span class="status {state}">{badge}</span></td></tr>')
    if not rows:
        return ""
    return f'''
    <section class="diagnostics" aria-labelledby="diagnostics-heading">
      <h2 id="diagnostics-heading">수치 검사 상세</h2>
      <div class="panel"><table>
        <thead><tr><th scope="col">항목</th><th scope="col">계산값</th>
          <th scope="col">기준</th><th scope="col">결과</th></tr></thead>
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
        <table><thead><tr><th scope="col">검사 항목</th><th scope="col">계산값</th></tr></thead>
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
    return render_mesh_metric_table("벽면 층 생성 결과", "wall-layer-checks", coverage, (
        ("요청한 층 셀", "requested_layer_cells", "", 0),
        ("유지된 층 셀", "retained_layer_cells", "", 0),
        ("층 셀 유지율", "cell_coverage_percent", "%", 1),
        ("마지막 압출 벽면 비율", "last_reported_face_coverage_percent", "%", 1),
    ))


def render_mesh_checks(report: dict) -> str:
    mesh = field(report, "mesh")
    mesh = mesh if isinstance(mesh, dict) else report
    quality = field(mesh, "mesh_quality")
    if not isinstance(quality, dict):
        return ""
    measured = {**quality, "removed_volume_error_percent": mesh.get("removed_volume_error_percent")}
    return render_mesh_metric_table("OpenFOAM 격자 진단", "mesh-checks", measured, (
        ("최대 비직교 각도", "max_non_orthogonality_deg", "°", 2),
        ("평균 비직교 각도", "mean_non_orthogonality_deg", "°", 2),
        ("최대 종횡비", "max_aspect_ratio", "", 2),
        ("최대 비대칭도 (skewness)", "max_skewness", "", 3),
        ("최소 셀 체적", "min_cell_volume_m3", "m³", None),
        ("등가 평균 셀 길이", "equivalent_cell_size_m", "m", None),
        ("제외된 고체 체적의 상대 오차", "removed_volume_error_percent", "%", 2),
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
      <h2 id="wall-yplus-checks">벽면 y⁺</h2>
      <div class="panel table-scroll" role="region" aria-label="벽면별 최종 y⁺" tabindex="0">
        <table><thead><tr><th scope="col">벽면</th><th scope="col">최소</th>
          <th scope="col">평균</th><th scope="col">최대</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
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
      <h2 id="facade-pressures">외벽과 지붕의 압력 계수</h2>
      <div class="panel table-scroll" role="region" aria-label="표면별 평균류 압력 계수" tabindex="0">
        <table><thead><tr><th scope="col">표면</th><th scope="col">면적 (m²)</th><th scope="col">최소 Cp</th>
          <th scope="col">면적 가중 평균 Cp</th><th scope="col">최대 Cp</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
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
    velocity_note = (f'풍속표 {len(velocity):,}점 · {velocity[0][0]:.6g}–{velocity[-1][0]:.6g} m · '
                     f'기준 풍속 환산 배율 {profile["velocity_profile_scale"]:.6g}×'
                     if velocity else '풍속 로그 법칙')
    energy_note = (f'난류에너지표 {len(energy):,}점 · {energy[0][0]:.6g}–{energy[-1][0]:.6g} m'
                   if energy else '난류에너지 중립 대기경계층 모델')
    rows = "".join(f'<tr><th scope="row">{row["height_m"]:.6g}</th><td>{row["mean_speed_m_s"]:.6g}</td>'
                   f'<td>{row["k_m2_s2"]:.6g}</td></tr>' for row in profile["samples"])
    return f'''
    <div class="inlet-preview">
      <p class="path">{velocity_note} · {energy_note}. 표 높이 범위 밖에서는 가장 가까운 끝값을 적용합니다.</p>
      <div class="table-scroll" tabindex="0" role="region" aria-labelledby="inlet-preview-caption"><table>
        <caption id="inlet-preview-caption">설정된 유입 경계의 대표 높이별 값</caption>
        <thead><tr><th scope="col">높이 (m)</th><th scope="col">적용 평균 풍속 (m/s)</th>
          <th scope="col">적용 난류에너지 (m²/s²)</th></tr></thead><tbody>{rows}</tbody>
      </table></div>
    </div>'''


def render_case_inputs(folder: Path, expanded: bool, *, transient: bool = False) -> str:
    try:
        job = Job.read_case(folder)
        building, wind, solver = job.building, job.wind, job.solver
        fields = (
            ("동–서 폭", building.width_m, "m"), ("남–북 깊이", building.depth_m, "m"),
            ("건물 높이", building.height_m, "m"), ("불어오는 풍향", wind.from_deg, "°"),
            ("기준 평균 풍속", wind.reference_speed_m_s, "m/s"), ("풍속 기준 높이", wind.reference_height_m, "m"),
            ("유입 거칠기 길이", wind.roughness_length_m, "m"),
            ("지면 거칠기 길이", wind.effective_ground_roughness_length_m, "m"),
            ("공기 밀도", wind.air_density_kg_m3, "kg/m³"),
            ("기준 동압", wind.dynamic_pressure_pa, "Pa"),
            ("상류 여유", job.domain.upstream_h, "H"), ("하류 여유", job.domain.downstream_h, "H"),
            ("측면 여유", job.domain.lateral_h, "H"), ("지붕 위 여유", job.domain.above_roof_h, "H"),
            ("높이 기준 셀 수", solver.cells_per_height, ""),
            ("MPI 프로세스", solver.ranks, ""),
        )
        if not transient:
            fields += (("반복 횟수", solver.iterations, ""),)
        mesh_path = folder / "stl-mesh.json"
        if is_case_file(mesh_path):
            mesh = read_report(mesh_path)
            for key, label in (("refinement_level", "대상 표면 세분화 레벨"),
                               ("context_refinement_level", "주변 표면 세분화 레벨")):
                value = mesh.get(key)
                if type(value) is int and value >= 0:
                    fields += ((label, value, ""),)
            wake = field(mesh, "wake_refinement", "refinement_level")
            if type(wake) is int and wake >= 0:
                fields += (("후류 세분화 레벨", wake, ""),)
            wall_distance = field(mesh, "near_wall_refinement", "distance_m")
            wall_level = field(mesh, "near_wall_refinement", "level")
            if is_finite_number(wall_distance) and type(wall_level) is int:
                fields += (("대상 벽면 세분화 거리", wall_distance, "m"), ("벽면 근접 세분화 레벨", wall_level, ""))
            for key, label, unit in (("count", "요청한 벽면 층 수", ""), ("first_layer_m", "첫 층 두께", "m"),
                                     ("expansion_ratio", "층 팽창비", "")):
                value = field(mesh, "wall_layers", key)
                if is_finite_number(value):
                    fields += ((label, value, unit),)
        rows = "".join(f'<div><dt>{label}</dt><dd>{value:,.7g} {unit}</dd></div>' for label, value, unit in fields)
        body = f'<dl>{rows}</dl>{render_inlet_preview(wind)}'
    except (OSError, ValueError, OverflowError, RecursionError):
        body = '<p class="empty">저장된 입력을 읽을 수 없습니다. 케이스 파일의 해석 입력 JSON을 확인하세요.</p>'
    open_attribute = ' open' if expanded else ''
    return f'<details class="case-inputs panel"{open_attribute}><summary>해석 입력</summary>{body}</details>'


def render_case(root: Path, name: str, runs: LocalRuns | None = None, token: str = "", error: str = "", *,
                return_url: str = "/", study: str | None = None) -> str | None:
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
        ("불어오는 풍향", report.get("wind_from_deg"), "°", 1, 1),
        ("격자 셀", cells, "", 1, 0),
        ("순풍 하중", field(report, "force_n", "along_wind"), "kN", 1000, 2),
        ("전도 모멘트", field(report, "base_moment_nm", "overturning_resultant"), "kN·m", 1000, 2),
    )
    if transient:
        metrics += (
            ("모형 시간 간격", field(report, "plan", "time_step_s"), "s", 1, None),
            ("모형 시간 길이", field(report, "plan", "duration_s"), "s", 1, None),
            ("계획 시간 스텝", field(report, "plan", "steps"), "", 1, 0),
            ("저장 하중 표본", report.get("sample_count"), "", 1, 0),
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
        body = '<div class="panel"><p class="empty">이 케이스에서 표시할 계산 지표가 없습니다.</p></div>'
    relative_url = case_url(name, study)
    query_base = relative_url.removeprefix("/case?")
    exports = "".join(
        f'<li><a href="/download?{escape(query_base)}&amp;file={filename}">'
        f'{label} <span>{Path(filename).suffix.upper()[1:]}</span></a></li>'
        for filename, label in EXPORTS.items()
        if is_case_file(folder / filename)
    )
    controls = runs.controls(folder, token, case_url(name), entry.status) if runs is not None else ""
    preview = render_shape_preview(f"/shape?{query_base}") if preview_surface(folder) else ""
    history = (render_residual_history(f"/history?{query_base}")
               if is_case_file(folder / HISTORY_FILE) else "")
    time_loads = (f'<p><a class="secondary" href="/transient-loads?{escape(query_base)}">시간 구간 하중</a></p>'
                  if entry.status == "transient_complete" else "")
    wall_range = (f'<p><a class="secondary" href="/wall-range?{escape(query_base)}">y⁺ 면적 분포</a></p>'
                  if report.get("kind") == "stl_steady_rans" and (folder / "VTK").is_dir() else "")
    taps = (f'<p><a class="secondary" href="/pressure-taps?{escape(query_base)}">압력 탭 검사</a></p>'
            if tap_geometry(report) is not None and (folder / "VTK").is_dir() else "")
    transfer = ""
    if study is None and report.get("kind") == "stl_steady_rans":
        url = case_url(name).replace("/case?", "/story?", 1)
        transfer = f'<p><a class="secondary" href="{url}">층별 구조 하중</a></p>'
    create_study = ""
    if study is None and entry.geometry in ("직육면체", "STL 건물"):
        url = case_url(name).replace("/case?", "/new-study?", 1)
        create_study = f'<p><a class="secondary" href="{url}">이 케이스로 풍향 연구 만들기</a></p>'
    duplicate = (f'<p><a class="secondary" href="/duplicate?{escape(query_base)}">케이스 복제</a></p>'
                 if duplicate_mode(folder, entry.geometry) is not None else "")
    compare = (f'<p><a class="secondary" href="/compare-cases?{escape(query_base)}">STL 케이스 비교</a></p>'
               if study is None and report.get("kind") == "stl_steady_rans" else "")
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return_label = "풍향 연구" if study is not None else "해석 케이스"
    case_context = f"{escape(study)} · {entry.geometry}" if study is not None else entry.geometry
    return render_page(f'{entry.name} · 해석 케이스', f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(return_url)}">← {return_label}</a></nav>
    <div class="intro detail-intro"><div><h1>{escape(entry.name)}</h1><p class="path">{case_context}</p></div>
      <div>{status_badge(entry)}</div></div>
    {error_note}
    {controls}
    {body}
    {preview}
    {render_facade_pressures(report)}
    {taps}
    {time_loads}
    {transfer}
    {create_study}
    {duplicate}
    {compare}
    {render_case_inputs(folder, entry.status in ('prepared', 'meshed', 'transient_pending'), transient=transient)}
    {render_mesh_checks(report)}
    {render_wall_layer_checks(report)}
    {render_wall_y_plus(report)}
    {wall_range}
    {render_numerical_checks(report)}
    {history}
    <section class="exports" aria-labelledby="exports-heading">
      <h2 id="exports-heading">케이스 파일</h2><ul>{exports}</ul>
    </section>''')


def render_page(title: str, content: str) -> str:
    return f'''<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} · Windforma</title>
  <link rel="stylesheet" href="/workspace.css">
</head>
<body>
  <header class="masthead"><div class="frame brand"><span aria-hidden="true"></span>Windforma</div></header>
  <main class="frame">
    {content}
    <p class="scope">수치 검사는 계산 결과의 상태를 나타냅니다. 설계에 적용하려면 별도의 물리 검증이 필요합니다.</p>
  </main>
</body>
</html>'''


def tap_geometry(report: dict) -> bool | None:
    if report.get("kind") == "stl_steady_rans":
        return True
    if report.get("analysis") == "steady_incompressible_rans_k_epsilon":
        return False
    return None


def duplicate_mode(case: Path, geometry: str) -> bool | None:
    if geometry == "직육면체":
        return False
    if geometry == "STL 건물" and all(is_case_file(case / file) for file in (STL_PREPARATION, "stl-checked-mesh.json")):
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
        if route.path == "/download":
            self.download(route.query)
            return
        if route.path in ("/new", "/new-stl"):
            imported = route.path == "/new-stl"
            title = "STL 케이스 만들기" if imported else "직육면체 케이스 만들기"
            self.send_page(render_page(title, setup_form(self.token, imported=imported)))
        elif route.path == "/geometry":
            self.send_page(render_page("STL 형상 검사", render_geometry_form(self.token)))
        elif route.path in ("/", "/case", "/solve-status", "/shape", "/history", "/story", "/study-story",
                            "/story-export", "/studies", "/study", "/new-study", "/study-loads", "/study-progress",
                            "/transient-loads", "/wall-range", "/pressure-taps", "/duplicate", "/compare-cases"):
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
                            self.send_study_progress(study)
                        else:
                            page = (render_study_loads(study) if route.path == "/study-loads"
                                    else render_study(study, self.runs, self.token))
                            self.send_page(page)
                        return
                    if route.path == "/solve-status":
                        self.send_solver_progress(names[0] if len(names) == 1 else "")
                        return
                    if route.path == "/shape":
                        self.send_shape(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/history":
                        self.send_history(names[0] if len(names) == 1 else "", query)
                        return
                    if route.path == "/transient-loads":
                        self.show_time_loads(names[0] if len(names) == 1 else "", query)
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
                    if route.path in ("/story", "/study-story"):
                        self.show_story(names[0] if len(names) == 1 else "", study=route.path == "/study-story")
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
        elif route.path == "/workspace.css":
            content = ASSETS.joinpath("workspace.css").read_bytes()
            self.send_content(content, "text/css; charset=utf-8", 200)
        elif route.path in ("/workspace.js", "/shape.js", "/history.js"):
            content = ASSETS.joinpath(route.path.removeprefix("/")).read_bytes()
            self.send_content(content, "text/javascript; charset=utf-8", 200)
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
        if self.path == "/pressure-taps":
            self.calculate_taps()
            return
        run_routes = ("/solve", "/mesh", "/solve-stl")
        if self.path not in ("/new", "/new-study", "/run-study", "/duplicate", *run_routes):
            self.send_error(404)
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.send_error(415)
            return
        try:
            body = self.read_post_body(8192)
            if body is None:
                return
            query = parse_qs(body.decode("utf-8"), errors="strict", max_num_fields=24 if self.path == "/new" else 16,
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
            name, job = setup_job(values)
            folder = self.root / name
            prepare_case(job, folder)
            record_workspace_box(folder)
        except FileExistsError:
            self.send_setup_error(values, "같은 이름의 케이스나 폴더가 있습니다. 다른 이름을 입력하세요.", 409)
            return
        except (OverflowError, ValueError) as error:
            self.send_setup_error(values, str(error), 422)
            return
        except OSError:
            self.send_setup_error(values, "케이스 파일을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.", 503)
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
        title = "시간 구간 하중"
        self.send_page(render_page(title, f'''
        <nav class="case-nav" aria-label="케이스 탐색"><a href="{back}">← 해석 케이스</a></nav>
        <div class="intro detail-intro"><div><h1>{title}</h1><p class="path">{escape(name)}</p></div></div>
        {details}'''), 200 if valid else 422)

    def show_wall_range(self, name: str, query: dict) -> None:
        case = self.scoped_case(name, query)
        summary = case / "stl-summary.json" if case is not None else None
        if summary is None or not is_case_file(summary) or read_report(summary).get("kind") != "stl_steady_rans":
            self.send_error(404)
            return
        study = query.get("study", [None])[0]
        details, valid = wall_range_form(case, query, study)
        back = escape(case_url(name, study))
        title = "y⁺ 면적 분포"
        self.send_page(render_page(title, f'''
        <nav class="case-nav" aria-label="케이스 탐색"><a href="{back}">← 해석 케이스</a></nav>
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
                    raise ValueError("다른 STL 해석 케이스를 선택하세요.")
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
        self.send_page(render_page("STL 케이스 비교", body), 422 if error else 200)

    def show_duplicate(self, source: str, query: dict, name: str = "", error: str = "", status: int = 200) -> None:
        target = self.duplicate_target(source, query)
        if target is None:
            self.send_error(404)
            return
        study = query.get("study", [None])[0]
        body = duplicate_case_form(source, case_url(source, study), self.token, study, name, error, imported=target[1])
        self.send_page(render_page("케이스 복제", body), status)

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
            self.show_duplicate(source, query, values.get("name", ""), "같은 이름의 케이스나 폴더가 있습니다.", 409)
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
        self.send_page(render_page("압력 탭 검사", form), 422 if error else 200)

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
                raise ValueError("압력 탭 좌표 CSV를 선택하세요.")
            if any(not path.resolve().is_relative_to(folder.resolve()) for path in (folder / "VTK").rglob("*.vtp")):
                raise ValueError("압력 표면 파일의 위치를 확인하세요.")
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
                self.send_page(render_page("STL 형상 검사", form))
        except FileExistsError:
            self.send_geometry_error(imported, unit, values, "같은 이름의 케이스나 폴더가 있습니다.", 409)
        except (ValueError, OverflowError) as error:
            self.send_geometry_error(imported, unit, values, str(error), 422)
        except OSError:
            self.send_geometry_error(imported, unit, values, "케이스 폴더를 쓸 수 없습니다.", 503)

    def send_geometry_error(self, imported: bool, unit: str, values: dict[str, str], message: str, status: int) -> None:
        if imported:
            form = setup_form(self.token, {**values, "unit": unit}, error=message, imported=True)
            self.send_page(render_page("STL 케이스 만들기", form), status)
        else:
            form = render_geometry_form(self.token, unit, error=message)
            self.send_page(render_page("STL 형상 검사", form), status)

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
        self.send_page(render_page("풍향 연구 만들기", form), status)

    def create_study(self, values: dict[str, str]) -> None:
        source_name = values.get("source", "")
        source = named_case_folder(self.root, source_name)
        if source is None:
            self.send_error(404)
            return
        try:
            name = prepare_workspace_study(self.root, source, values)
        except FileExistsError:
            self.show_new_study(source_name, values, "같은 이름의 연구나 폴더가 있습니다.", 409)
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
                   error: str = "", status: int = 200, study: bool = False) -> None:
        if self.story_target(name, study) is None:
            self.send_error(404)
            return
        return_url = case_url(name)
        if study:
            return_url = return_url.replace("/case?", "/study?", 1)
        form = render_story_form(name, return_url, self.token, report=report, exports=exports, error=error, study=study)
        self.send_page(render_page("풍향별 구조 하중" if study else "층별 구조 하중", form), status)

    def transfer_story(self, *, study: bool) -> None:
        if self.headers.get_content_type() != "multipart/form-data":
            self.send_error(415)
            return
        try:
            body = self.read_post_body(STORY_LIMIT + 8192)
            if body is None:
                return
            values, names = multipart_upload(self.headers["Content-Type"], body, self.token, ("name", "schedule"))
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
        if not (names.get("schedule") or "").lower().endswith(".csv") or not 0 < len(schedule) <= STORY_LIMIT:
            self.show_story(name, error="1 MiB 이하의 층 및 절점 CSV를 선택하세요.", status=422, study=study)
            return
        try:
            if study:
                data, report = collect_story_load_cases(folder, schedule)
                exports = self.story_exports.save_files(name, report, data)
            else:
                report = transfer_story_loads_data(folder, schedule)
                exports = self.story_exports.save(name, report)
        except (OSError, ValueError, OverflowError, csv.Error) as error:
            self.show_story(name, error=str(error), status=422, study=study)
            return
        self.show_story(name, report=report, exports=exports, study=study)

    def send_story_export(self, name: str, query: dict) -> None:
        extension = query.get("format", [""])[0]
        key = query.get("key", [""])[0]
        content_types = {"csv": "text/csv; charset=utf-8", "json": "application/json; charset=utf-8"}
        data = self.story_exports.get(name, key, extension) if extension in content_types else None
        if data is None:
            self.send_error(404)
            return
        self.send_content(data, content_types[extension], 200, attachment=f"story-loads.{extension}")

    def send_setup_error(self, values: dict[str, str], error: str, status: int) -> None:
        self.send_page(render_page("직육면체 케이스 만들기", setup_form(self.token, values, error)), status)

    def send_page(self, page: str, status: int = 200) -> None:
        self.send_content(page.encode("utf-8", errors="replace"), "text/html; charset=utf-8", status)

    def send_content(self, content: bytes, content_type: str, status: int, *, attachment: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        if attachment is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_solver_progress(self, name: str) -> None:
        folder = named_case_folder(self.root, name)
        case = load_case(folder) if folder is not None else None
        if case is None:
            self.send_error(404)
            return
        progress = self.runs.progress(folder, case[0].status)
        self.send_content(json.dumps(progress, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", 200)

    def send_study_progress(self, study: DirectionStudy) -> None:
        reported = 0
        for name, _ in study.cases:
            case = load_case(study.directory / name)
            if case is not None and case[0].status in ("passed", "review"):
                reported += 1
        progress = self.runs.study_status(study.directory.name, reported, len(study.cases))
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
        folder = self.scoped_case(name, query)
        if folder is None:
            return None
        studies = query.get("study", [])
        if studies:
            study = studies[0]
            return_url = case_url(study).replace("/case?", "/study?", 1)
            return render_case(folder.parent, name, return_url=return_url, study=study)
        return render_case(self.root, name, self.runs, self.token, return_url=listing_url(*listing_options(query)))

    def send_shape(self, name: str, query: dict) -> None:
        folder = self.scoped_case(name, query)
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
        try:
            wind = Job.read_case(folder).wind
        except (OSError, ValueError, OverflowError, RecursionError):
            pass
        else:
            data["wind_from_deg"] = wind.from_deg
            data["wind_towards_xy"] = wind.direction
        pressure = folder / PRESSURE_FILENAME
        context_surface = preview_surface(folder, Path(CONTEXT_SURFACE))
        if context_surface is not None:
            try:
                data["surroundings"] = shape_preview(context_surface, frame=(data["center_m"], data["span_m"]))
            except (OSError, ValueError, OverflowError) as error:
                data["context_error"] = str(error)
        if is_case_file(folder / "stl-summary.json") and is_case_file(pressure):
            try:
                data["pressure"] = pressure_preview(pressure, data["center_m"], data["span_m"])
            except (OSError, ValueError, OverflowError, csv.Error) as error:
                data["pressure_error"] = str(error)
        context_pressure = folder / "context_pressure.csv"
        if "surroundings" in data and is_case_file(folder / "stl-summary.json") and is_case_file(context_pressure):
            try:
                data["context_pressure"] = pressure_preview(context_pressure, data["center_m"], data["span_m"])
            except (OSError, ValueError, OverflowError, csv.Error) as error:
                data["context_pressure_error"] = str(error)
        body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_content(body, "application/json; charset=utf-8", 200)

    def send_history(self, name: str, query: dict) -> None:
        folder = self.scoped_case(name, query)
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
        folder = self.scoped_case(names[0], query) if len(names) == 1 else None
        filename = filenames[0] if len(filenames) == 1 else ""
        if folder is None or filename not in EXPORTS or not is_case_file(folder / filename):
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


def serve_workspace(root: Path, port: int, launcher: str | None = None) -> None:
    if not 0 <= port <= 65535:
        raise ValueError("workspace port must be between 0 and 65535")
    root = root.resolve()
    if root.exists() and not root.is_dir():
        raise ValueError("workspace root must be a directory")
    root.mkdir(parents=True, exist_ok=True)
    handler = partial(WorkspaceHandler, root=root, token=token_urlsafe(32), runs=LocalRuns(launcher), exports=StoryExports())
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"Windforma workspace: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
