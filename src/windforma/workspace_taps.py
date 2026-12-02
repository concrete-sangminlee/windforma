"""Sample local wall pressures from an uploaded tap coordinate table."""

from hashlib import sha256
from html import escape
from pathlib import Path

from .pressure_taps import parse_taps, sample_coordinates
from .stl_taps import sample_stl_coordinates


TAP_LIMIT = 1024 * 1024


def tap_report(case: Path, data: bytes, imported: bool, distance: str) -> dict:
    if not 0 < len(data) <= TAP_LIMIT:
        raise ValueError("1 MiB 이하의 압력 탭 CSV를 선택하세요.")
    taps, _ = parse_taps(data.decode("utf-8-sig"), facade_required=not imported)
    if imported:
        try:
            maximum = float(distance)
        except ValueError as error:
            raise ValueError("벽면까지 허용할 최대 거리를 미터로 입력하세요.") from error
        report = sample_stl_coordinates(case, taps, maximum)
    else:
        report = sample_coordinates(case, taps)
        report.update(schema_version=1, kind="box_facade_pressure_taps")
    return {**report, "taps_sha256": sha256(data).hexdigest()}


def render_tap_form(name: str, back: str, token: str, imported: bool, study: str | None, *,
                    distance: str = "", error: str = "", report: dict | None = None) -> str:
    columns = "id,x_m,y_m,z_m" if imported else "id,facade,x_m,y_m,z_m"
    scoped = f'<input type="hidden" name="study" value="{escape(study)}">' if study else ""
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    offset = (f'<label>벽면까지 최대 허용 거리 (m)<input name="distance" type="number" step="any" min="0" '
              f'required value="{escape(distance)}"></label>' if imported else "")
    frame = ("정규화된 건물 좌표계를 사용합니다. 원점은 대상 건물 바닥의 중앙입니다." if imported else
             "건물 바닥의 중앙을 원점으로 사용합니다. 외벽은 east, west, north, south, 지붕은 roof로 입력하세요.")
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(back)}">← 해석 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>압력 탭 검사</h1><p class="path">{escape(name)}</p></div></div>
    <form action="/pressure-taps" method="post" enctype="multipart/form-data" class="panel setup">
      <input type="hidden" name="token" value="{escape(token)}">
      <input type="hidden" name="name" value="{escape(name)}">
      {scoped}
      {alert}
      <fieldset><legend>압력 탭 좌표</legend>
        <p class="path" id="tap-columns">미터 단위 CSV 열 <code>{columns}</code> · 최대 1 MiB. {frame}</p>
        <div class="setup-fields">
          <label>압력 탭 CSV<input name="taps" type="file" accept=".csv,text/csv" required aria-describedby="tap-columns"></label>
          {offset}
        </div>
      </fieldset>
      <div class="intro-actions">
        <button class="primary" type="submit" name="format" value="view">탭 압력 확인</button>
        <button class="secondary" type="submit" name="format" value="json">탭 결과 JSON 받기</button>
      </div>
    </form>
    {render_tap_samples(report, imported) if report is not None else ""}'''


def render_tap_samples(report: dict, imported: bool) -> str:
    rows = []
    samples = report["samples"]
    for sample in samples[:40]:
        offset = f'<td>{sample["wall_distance_m"]:.7g}</td>' if imported else f'<td>{escape(sample["facade"])}</td>'
        rows.append(f'<tr><th scope="row">{escape(sample["id"])}</th>{offset}'
                    f'<td>{sample["pressure_pa"]:.7g}</td><td>{sample["cp"]:.7g}</td></tr>')
    label = "벽면 거리 (m)" if imported else "표면"
    count = f'탭 {len(samples):,}개' + (" · 처음 40개 표시" if len(samples) > 40 else "")
    return f'''
    <section class="diagnostics" aria-labelledby="tap-output">
      <h2 id="tap-output">탭 압력 결과</h2><p class="path">{count}</p>
      <div class="panel table-scroll" role="region" aria-label="탭 압력과 계수" tabindex="0">
        <table><thead><tr><th scope="col">탭 ID</th><th scope="col">{label}</th><th scope="col">압력 (Pa)</th>
          <th scope="col">Cp</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
      </div>
    </section>'''
