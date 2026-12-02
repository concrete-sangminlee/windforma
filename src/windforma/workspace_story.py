"""Display tributary pressure transfer to structural nodes on the workbench."""

from collections import OrderedDict
from html import escape
import json
from secrets import token_urlsafe
from threading import Lock
from urllib.parse import urlencode

from .stl_story_loads import story_load_csv


STORY_LIMIT = 1024 * 1024
EXPORT_CACHE_BYTES = 16 * 1024 * 1024


class StoryExports:
    def __init__(self):
        self.lock = Lock()
        self.items: OrderedDict[str, tuple[str, dict[str, bytes]]] = OrderedDict()

    def save(self, name: str, report: dict) -> dict[str, str]:
        csv_data = story_load_csv([(name, report)]) if report["conservation"]["matches_pressure_audit"] else None
        return self.save_files(name, report, csv_data)

    def save_files(self, name: str, report: dict, csv_data: bytes | None) -> dict[str, str]:
        files = {"json": (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")}
        if csv_data is not None:
            files["csv"] = csv_data
        size = sum(map(len, files.values()))
        if size > EXPORT_CACHE_BYTES:
            return {}
        key = token_urlsafe(18)
        with self.lock:
            while (len(self.items) >= 8 or size + sum(len(data) for _, saved in self.items.values()
                                                       for data in saved.values()) > EXPORT_CACHE_BYTES):
                self.items.popitem(last=False)
            self.items[key] = name, files
        return {extension: "/story-export?" + urlencode({"name": name, "key": key, "format": extension})
                for extension in files}

    def get(self, name: str, key: str, extension: str) -> bytes | None:
        with self.lock:
            record = self.items.get(key)
            if record is None or record[0] != name:
                return None
            self.items.move_to_end(key)
            return record[1].get(extension)


def render_story_form(name: str, return_url: str, token: str, *, report: dict | None = None,
                      exports: dict[str, str] | None = None, error: str = "", study: bool = False) -> str:
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    result = ""
    if report is not None:
        renderer = render_study_story_result if study else render_story_result
        result = renderer(report, exports or {})
    heading = "풍향별 구조 하중" if study else "층별 구조 하중"
    label = "풍향 연구" if study else "케이스 결과"
    action = "/study-story" if study else "/story"
    return f'''
      <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(return_url)}">← {label}</a></nav>
      <div class="intro detail-intro"><div><h1>{heading}</h1><p class="path">{escape(name)}</p></div></div>
      <form class="setup panel" action="{action}" method="post" enctype="multipart/form-data">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="name" value="{escape(name)}">
        {error_note}
        <label>층 구간과 구조 절점 CSV<input name="schedule" type="file" accept=".csv" required aria-describedby="story-format"></label>
        <p id="story-format" class="path">Windforma 모델 좌표계에서 층 구간이 연속되도록 지정합니다. CSV는 1 MiB 이하입니다.</p>
        <p class="path csv-columns"><code>id,z_min_m,z_max_m,node_x_m,node_y_m,node_z_m</code></p>
        <button class="primary geometry-submit" type="submit">층별 하중 계산</button>
      </form>
      {result}'''


def story_downloads(exports: dict[str, str]) -> str:
    if not exports:
        return ""
    labels = {"csv": "구조 하중 CSV", "json": "검증 기록 JSON"}
    links = "".join(f'<a class="secondary" href="{escape(exports[extension])}">{label}</a>'
                    for extension, label in labels.items() if extension in exports)
    return f'<div class="intro-actions">{links}</div>'


def render_story_result(report: dict, exports: dict[str, str]) -> str:
    conservation = report["conservation"]
    passed = conservation["matches_pressure_audit"]
    state, badge = ("passed", "힘과 모멘트 보존 확인") if passed else ("review", "힘과 모멘트 보존 검토")
    numerical = "수치 검사 통과" if report["screening_status"] == "screening_checks_passed" else "수치 검사 검토"
    rows = []
    for row in report["stories"]:
        positions = ", ".join(f"{value:g}" for value in row["node_xyz_m"])
        loads = "".join(f"<td>{value / 1000:,.3f}</td>" for value in (*row["force_xyz_n"], *row["couple_xyz_nm"]))
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th><td>{positions}</td>{loads}</tr>')
    return f'''
    <section class="diagnostics" aria-labelledby="transfer-result">
      <h2 id="transfer-result">압력 하중 전달 결과</h2>
      <p><span class="status {state}">{badge}</span> · {numerical} · 불어오는 풍향 {report['wind_from_deg']:g}°</p>
      {story_downloads(exports)}
      <div class="panel table-scroll" role="region" aria-label="층별 절점 힘과 모멘트 표" tabindex="0">
        <table><thead><tr><th scope="col">층</th><th scope="col">절점 X, Y, Z (m)</th>
          <th scope="col">F<sub>x</sub> (kN)</th><th scope="col">F<sub>y</sub> (kN)</th><th scope="col">F<sub>z</sub> (kN)</th>
          <th scope="col">M<sub>x</sub> (kN·m)</th><th scope="col">M<sub>y</sub> (kN·m)</th><th scope="col">M<sub>z</sub> (kN·m)</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table>
      </div>
      <p class="path">힘과 모멘트를 같은 절점에 함께 적용해야 원래 외벽 압력의 합력이 보존됩니다.</p>
    </section>'''


def render_study_story_result(report: dict, exports: dict[str, str]) -> str:
    rows = []
    for entry in report["load_cases"]:
        status = "수치 검사 통과" if entry["screening_status"] == "screening_checks_passed" else "수치 검사 검토"
        rows.append(f'<tr><th scope="row">{entry["wind_from_deg"]:g}°</th><td>{escape(entry["id"])}</td>'
                    f'<td>{entry["story_count"]}</td><td>{status}</td></tr>')
    return f'''
    <section class="diagnostics" aria-labelledby="transfer-result">
      <h2 id="transfer-result">풍향별 구조 하중 결과</h2>
      <p><span class="status passed">모든 풍향에서 힘과 모멘트 보존 확인</span></p>
      {story_downloads(exports)}
      <div class="panel"><table><thead><tr><th scope="col">불어오는 풍향</th><th scope="col">하중 케이스</th>
        <th scope="col">층 수</th><th scope="col">수치 상태</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
      <p class="path">같은 풍향에서 계산된 힘과 모멘트를 하나의 하중 케이스로 내보냅니다.</p>
    </section>'''
