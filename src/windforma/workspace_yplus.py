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
                raise ValueError("Enter one minimum and one maximum.")
            surfaces = [path for path in (case / "VTK").rglob("building.vtp")
                        if path.is_file() and path.resolve().is_relative_to(case.resolve())]
            if len(surfaces) != 1:
                raise ValueError("Check the final wall y⁺ file for the target building.")
            report = audit_stl_yplus(case, float(minimum), float(maximum), surfaces[0])
            result = wall_range_table(report)
        except (OSError, ValueError, OverflowError, RuntimeError, ParseError) as problem:
            error = f'<p class="form-error" role="alert">Check the range and wall surface file. {escape(str(problem))}</p>'
    study_field = f'<input type="hidden" name="study" value="{escape(study)}">' if study is not None else ""
    return f'''
    <form method="get" action="/wall-range" class="panel setup">
      <input type="hidden" name="name" value="{escape(case.name)}">
      {study_field}
      {error}
      <fieldset><legend>Target building y⁺ range</legend>
        <div class="setup-fields">
          <label>Minimum y⁺<input name="minimum" type="number" step="any" min="0" required value="{escape(minimum)}"></label>
          <label>Maximum y⁺<input name="maximum" type="number" step="any" min="0" required value="{escape(maximum)}"></label>
        </div>
        <p class="path">Calculate the wall area within the selected range, including its endpoints.</p>
      </fieldset>
      <button class="primary" type="submit">Calculate wall area</button>
    </form>
    {result}''', not error


def wall_range_table(report: dict) -> str:
    ratios = report["wall_area_percent"]
    rows = "".join(f'<tr><th scope="row">{label}</th><td>{ratios[key]:.2f}%</td></tr>'
                   for key, label in (("below", "Below minimum"), ("within", "Within range"), ("above", "Above maximum")))
    return f'''
    <section class="diagnostics" aria-labelledby="wall-range-title">
      <h2 id="wall-range-title">Wall area distribution</h2>
      <p class="path">{report["face_count"]:,} wall faces · area {report["wall_area_m2"]:.7g} m² ·
        Area-weighted mean y⁺ {report["area_weighted_y_plus"]:.7g}</p>
      <div class="panel"><table>
        <thead><tr><th scope="col">y⁺ range</th><th scope="col">Target wall area</th></tr></thead>
        <tbody>{rows}</tbody>
      </table></div>
    </section>'''
