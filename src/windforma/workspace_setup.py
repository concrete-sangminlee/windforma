"""Read the browser's rectangular building setup as an existing Windforma Job."""

from html import escape
import re

from .config import Job


BUILDING_FIELDS = (
    ("width_m", "동–서 폭 (m)", "20"),
    ("depth_m", "남–북 깊이 (m)", "15"),
    ("height_m", "건물 높이 (m)", "40"),
)
WIND_FIELDS = (
    ("from_deg", "불어오는 풍향 (°)", "270"),
    ("reference_speed_m_s", "기준 평균 풍속 (m/s)", "20"),
    ("reference_height_m", "풍속 기준 높이 (m)", "40"),
    ("roughness_length_m", "유입 거칠기 길이 (m)", "0.1"),
)
CASE_NAME = re.compile(r"[a-zA-Z0-9\uac00-\ud7a3][a-zA-Z0-9\uac00-\ud7a3_-]{0,63}")


def setup_job(values: dict[str, str]) -> tuple[str, Job]:
    name = values.get("name", "").strip()
    if not CASE_NAME.fullmatch(name):
        raise ValueError("케이스 이름은 한글, 영문, 숫자로 시작하는 1–64자여야 합니다. 하이픈과 밑줄을 사용할 수 있습니다.")
    inputs = {}
    for section, fields in (("building", BUILDING_FIELDS), ("wind", WIND_FIELDS)):
        section_values = {}
        for key, label, _ in fields:
            try:
                section_values[key] = float(values.get(key, ""))
            except ValueError as error:
                raise ValueError(f"{label}에 숫자를 입력하세요.") from error
        inputs[section] = section_values
    try:
        return name, Job.from_mapping(inputs)
    except ValueError as error:
        raise ValueError(f"입력값을 확인하세요. {error}") from error


def setup_form(token: str, values: dict[str, str] | None = None, error: str = "") -> str:
    values = {} if values is None else values

    def fields(items):
        return "".join(f'<label>{label}<input required type="number" step="any" name="{key}" '
                       f'value="{escape(values.get(key, initial))}"></label>' for key, label, initial in items)

    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="/">← 해석 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>직육면체 케이스 만들기</h1>
      <p class="path">예제 값을 편집해 OpenFOAM 입력 파일을 준비하세요.</p></div></div>
    <form action="/new" method="post" class="setup panel">
      <input type="hidden" name="token" value="{escape(token)}">
      {error_note}
      <label class="case-name">케이스 이름<input name="name" required maxlength="64"
        value="{escape(values.get('name', ''))}"></label>
      <fieldset><legend>건물 치수</legend><div class="setup-fields">{fields(BUILDING_FIELDS)}</div></fieldset>
      <fieldset><legend>접근류</legend><div class="setup-fields">{fields(WIND_FIELDS)}</div>
        <p class="path">북쪽에서 시계방향으로 잽니다. 270°는 서쪽에서 오는 바람입니다.</p></fieldset>
      <button class="primary" type="submit">케이스 만들기</button>
    </form>'''
