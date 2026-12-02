"""Explore steady wall y+ by surface area at a user-selected range."""

from html import escape
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .stl_yplus import audit_stl_yplus


def wall_range_form(case: Path, query: dict, study: str | None) -> tuple[str, bool]:
    selected = "minimum" in query or "maximum" in query
    minimum = query.get("minimum", ["30"])[0]
    maximum = query.get("maximum", ["300"])[0]
    error, result = "", ""
    if selected:
        try:
            if any(len(query.get(key, [])) != 1 for key in ("minimum", "maximum")):
                raise ValueError("최소값과 최대값을 한 번씩 입력하세요.")
            surfaces = [path for path in (case / "VTK").rglob("building.vtp")
                        if path.is_file() and path.resolve().is_relative_to(case.resolve())]
            if len(surfaces) != 1:
                raise ValueError("대상 건물의 최종 벽면 y⁺ 파일을 확인하세요.")
            report = audit_stl_yplus(case, float(minimum), float(maximum), surfaces[0])
            result = wall_range_table(report)
        except (OSError, ValueError, OverflowError, RuntimeError, ParseError) as problem:
            error = f'<p class="form-error" role="alert">입력 범위와 벽면 파일을 확인하세요. {escape(str(problem))}</p>'
    study_field = f'<input type="hidden" name="study" value="{escape(study)}">' if study is not None else ""
    return f'''
    <form method="get" action="/wall-range" class="panel setup">
      <input type="hidden" name="name" value="{escape(case.name)}">
      {study_field}
      {error}
      <fieldset><legend>대상 건물의 y⁺ 범위</legend>
        <div class="setup-fields">
          <label>최소 y⁺<input name="minimum" type="number" step="any" min="0" required value="{escape(minimum)}"></label>
          <label>최대 y⁺<input name="maximum" type="number" step="any" min="0" required value="{escape(maximum)}"></label>
        </div>
        <p class="path">선택한 범위에 속하는 벽면 면적을 계산합니다. 범위의 양끝을 포함합니다.</p>
      </fieldset>
      <button class="primary" type="submit">면적 분포 확인</button>
    </form>
    {result}''', not error


def wall_range_table(report: dict) -> str:
    ratios = report["wall_area_percent"]
    rows = "".join(f'<tr><th scope="row">{label}</th><td>{ratios[key]:.2f}%</td></tr>'
                   for key, label in (("below", "최소값 미만"), ("within", "선택 범위"), ("above", "최대값 초과")))
    return f'''
    <section class="diagnostics" aria-labelledby="wall-range-title">
      <h2 id="wall-range-title">벽면 면적 분포</h2>
      <p class="path">벽면 {report["face_count"]:,}개 · 면적 {report["wall_area_m2"]:.7g} m² ·
        면적 가중 평균 y⁺ {report["area_weighted_y_plus"]:.7g}</p>
      <div class="panel"><table>
        <thead><tr><th scope="col">y⁺ 구간</th><th scope="col">대상 벽면 면적 비율</th></tr></thead>
        <tbody>{rows}</tbody>
      </table></div>
    </section>'''
