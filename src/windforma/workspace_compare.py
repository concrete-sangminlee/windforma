"""Present matched imported-case comparisons using native solve evidence."""

from html import escape
from urllib.parse import urlencode


MODES = {"loads": "하중과 격자", "context": "주변 건물 영향"}


def comparison_form(baseline: str, cases: list[str], selected: str, mode: str, back: str,
                    report: dict | None = None, error: str = "") -> str:
    options = "".join(f'<option value="{escape(name)}"{" selected" if name == selected else ""}>{escape(name)}</option>'
                      for name in cases)
    modes = "".join(f'<option value="{key}"{" selected" if key == mode else ""}>{label}</option>'
                    for key, label in MODES.items())
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    controls = f'''
    <form action="/compare-cases" method="get" class="panel setup">
      <input type="hidden" name="name" value="{escape(baseline)}">
      {alert}
      <fieldset><legend>비교 설정</legend>
        <div class="setup-fields">
          <label>비교 케이스<select name="candidate" required><option value="">선택</option>{options}</select></label>
          <label>비교 유형<select name="mode">{modes}</select></label>
        </div>
        <p class="path">주변 건물 영향 비교는 대상 STL, 풍향, 계산 영역, 격자·솔버 설정이 같아야 합니다.</p>
      </fieldset>
      <button class="primary" type="submit">결과 비교</button>
    </form>''' if cases else '<p class="path">비교할 STL 해석 결과를 작업 폴더에 추가하세요.</p>'
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(back)}">← 기준 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>STL 케이스 비교</h1><p class="path">기준 케이스 · {escape(baseline)}</p></div></div>
    {controls}
    {comparison_results(report, baseline, selected, mode) if report is not None else ""}'''


def comparison_results(report: dict, baseline: str, candidate: str, mode: str) -> str:
    values = (
        ("격자 셀", "mesh_cells", 1, 0, ""),
        ("대상 벽면 평균 y⁺", "building_mean_y_plus", 1, 2, ""),
        ("순풍 하중", "along_wind_force_n", 1000, 3, "kN"),
        ("전도 모멘트", "overturning_moment_nm", 1000, 3, "kN·m"),
    )
    rows = []
    for label, key, factor, precision, unit in values:
        change = report["changes"][key]
        if change is None:
            continue
        data = difference_cells(change, factor, precision)
        relative = change["percent_change"]
        shown = f'{relative:+.2f}%' if relative is not None else '—'
        name = f'{label} ({unit})' if unit else label
        rows.append(f'<tr><th scope="row">{name}</th>{data}<td>{shown}</td></tr>')
    states = {"screening_checks_passed": "수치 검사 통과", "review_required": "수치 검사 검토"}
    status = report["screening_status"]
    query = urlencode({"name": baseline, "candidate": candidate, "mode": mode, "format": "json"})
    components = component_table(report["component_changes"]) if "component_changes" in report else ""
    return f'''
    <section class="diagnostics" aria-labelledby="comparison-result">
      <h2 id="comparison-result">{MODES[mode]}</h2>
      <p class="path">{escape(baseline)} · {states.get(status["baseline"], "상태 확인 필요")}<br>
        {escape(candidate)} · {states.get(status["candidate"], "상태 확인 필요")}</p>
      <div class="panel table-scroll" tabindex="0" role="region" aria-label="STL 하중과 격자 비교">
        <table><thead><tr><th scope="col">지표</th><th scope="col">기준</th><th scope="col">비교</th>
          <th scope="col">비교 − 기준</th><th scope="col">변화율</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
      {components}
      <p><a class="secondary" href="/compare-cases?{escape(query)}">비교 결과 JSON</a></p>
    </section>'''


def difference_cells(change: dict, factor: float, precision: int) -> str:
    return "".join(f'<td>{change[column] / factor:,.{precision}f}</td>'
                   for column in ("baseline", "candidate", "difference"))


def component_table(components: dict) -> str:
    rows = []
    for quantity, name, units in (("force_n", "힘", "kN"), ("base_moment_nm", "기초 모멘트", "kN·m")):
        for key, part in (("xyz", "전체"), ("pressure_xyz", "압력"), ("viscous_xyz", "점성")):
            for axis in "xyz":
                cells = difference_cells(components[quantity][key][axis], 1000, 3)
                rows.append(f'<tr><th scope="row">{part} {name} {axis.upper()} ({units})</th>{cells}</tr>')
    return f'''
    <details class="case-inputs panel">
      <summary>대상 건물의 힘과 모멘트 성분</summary>
      <div class="table-scroll" tabindex="0" role="region" aria-label="축별 전체·압력·점성 성분">
        <table><thead><tr><th scope="col">성분</th><th scope="col">기준</th>
          <th scope="col">비교</th><th scope="col">비교 − 기준</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </details>'''
