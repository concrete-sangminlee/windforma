"""Display tributary pressure transfer to structural nodes on the workbench."""

from html import escape


STORY_LIMIT = 1024 * 1024


def render_story_form(name: str, return_url: str, token: str, *, report: dict | None = None, error: str = "") -> str:
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    result = render_story_result(report) if report is not None else ""
    return f'''
      <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(return_url)}">← 케이스 결과</a></nav>
      <div class="intro detail-intro"><div><h1>층별 구조 하중</h1><p class="path">{escape(name)}</p></div></div>
      <form class="setup panel" action="/story" method="post" enctype="multipart/form-data">
        <input type="hidden" name="token" value="{escape(token)}">
        <input type="hidden" name="name" value="{escape(name)}">
        {error_note}
        <label>층 구간과 구조 절점 CSV<input name="schedule" type="file" accept=".csv" required aria-describedby="story-format"></label>
        <p id="story-format" class="path">Windforma 모델 좌표계에서 층 구간이 연속되도록 지정합니다. CSV는 1 MiB 이하입니다.</p>
        <p class="path csv-columns"><code>id,z_min_m,z_max_m,node_x_m,node_y_m,node_z_m</code></p>
        <button class="primary geometry-submit" type="submit">층별 하중 계산</button>
      </form>
      {result}'''


def render_story_result(report: dict) -> str:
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
      <div class="panel table-scroll" role="region" aria-label="층별 절점 힘과 모멘트 표" tabindex="0">
        <table><thead><tr><th scope="col">층</th><th scope="col">절점 X, Y, Z (m)</th>
          <th scope="col">F<sub>x</sub> (kN)</th><th scope="col">F<sub>y</sub> (kN)</th><th scope="col">F<sub>z</sub> (kN)</th>
          <th scope="col">M<sub>x</sub> (kN·m)</th><th scope="col">M<sub>y</sub> (kN·m)</th><th scope="col">M<sub>z</sub> (kN·m)</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table>
      </div>
      <p class="path">힘과 모멘트를 같은 절점에 함께 적용해야 원래 외벽 압력의 합력이 보존됩니다.</p>
    </section>'''
