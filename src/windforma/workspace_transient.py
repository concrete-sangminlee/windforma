"""Render an accessible model-time load window for a completed transient case."""

from html import escape
from pathlib import Path
from urllib.parse import urlencode

from .transient import LOADS_FOLDER, read_transient_execution
from .transient_loads import load_window


def requested_window(case: Path, query: dict) -> tuple[float, float]:
    if any(len(query.get(name, [])) != 1 for name in ("start_s", "end_s")):
        raise ValueError("시작과 종료 시간을 한 번씩 입력하세요.")
    if any(not (case / LOADS_FOLDER / name).resolve().is_relative_to(case.resolve())
           for name in ("force.dat", "moment.dat")):
        raise ValueError("하중 파일의 위치를 확인하세요.")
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
            error = f'<p class="form-error" role="alert">모형 시간 또는 하중 파일을 확인하세요. {escape(str(problem))}</p>'
    return f'''
    <form method="get" action="/transient-loads" class="panel setup">
      <input type="hidden" name="name" value="{escape(case.name)}">
      {error}
      <fieldset><legend>모형 시간 구간</legend>
        <p class="path">총 {plan.duration_s:.7g} s · 시간 간격 {plan.time_step_s:.7g} s</p>
        <div class="setup-fields">
          <label>시작 시간 (s)<input name="start_s" type="number" step="any" min="0" required value="{escape(start)}"></label>
          <label>종료 시간 (s)<input name="end_s" type="number" step="any" min="0" required value="{escape(end)}"></label>
        </div>
      </fieldset>
      <button class="primary" type="submit">구간 하중 확인</button>
    </form>
    {result}''', not error


def model_time_table(report: dict, export_url: str) -> str:
    rows = []
    for key, label, unit in (("force_n", "힘", "N"), ("base_moment_nm", "기초 모멘트", "N·m")):
        for axis, sample in report[key].items():
            limits = "".join(f'<td>{sample[end]["value"]:.6g} <span class="path">'
                             f'({sample[end]["time_s"]:.7g} s)</span></td>' for end in ("minimum", "maximum"))
            rows.append(f'<tr><th scope="row">{label} {axis.upper()} ({unit})</th>'
                        f'<td>{sample["mean"]:.6g}</td>{limits}</tr>')
    first, last = report["sampled_time_range_s"]
    return f'''
    <section class="diagnostics" aria-labelledby="time-load-title">
      <h2 id="time-load-title">선택 구간의 해석 하중</h2>
      <p class="path">{first:.7g}–{last:.7g} s · {report["sample_count"]:,}개 표본</p>
      <div class="panel table-scroll" role="region" aria-label="모형 시간별 하중 범위" tabindex="0">
        <table><thead><tr><th scope="col">하중 성분</th><th scope="col">평균</th>
          <th scope="col">최소 (시간)</th><th scope="col">최대 (시간)</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table>
      </div>
      <div class="intro-actions">
        <a class="secondary" href="{escape(export_url)}&amp;format=json">구간 하중 요약 JSON</a>
        <a class="secondary" href="{escape(export_url)}&amp;format=csv">시계열 하중 CSV</a>
      </div>
    </section>'''
