"""Check STL geometry submitted by the local workspace form."""

from email import policy
from email.parser import BytesParser
from html import escape
from math import isfinite
from secrets import compare_digest

from .stl import decode_stl, vertex_bounds
from .stl_topology import shell_topology


STL_LIMIT = 12 * 1024 * 1024
UNIT_SCALES = {"m": 1.0, "cm": 0.01, "mm": 0.001, "ft": 0.3048}
TOPOLOGY_FIELDS = (
    ("open_edges", "열린 모서리"), ("nonmanifold_edges", "세 면 이상이 공유하는 모서리"),
    ("same_direction_shared_edges", "방향이 맞지 않는 공유 모서리"),
    ("pinched_vertices", "한 점에서만 이어진 면 그룹"),
    ("duplicate_faces", "중복 삼각형"), ("degenerate_faces", "면적이 0인 삼각형"),
)


def multipart_upload(content_type: str, body: bytes, token: str,
                     fields: tuple[str, ...]) -> tuple[dict[str, bytes], dict[str, str | None]]:
    if "\r" in content_type or "\n" in content_type:
        raise ValueError("올바른 업로드 양식을 사용하세요.")
    header = f"Content-Type: {content_type}\r\n\r\n".encode("ascii")
    message = BytesParser(policy=policy.default).parsebytes(header + body)
    if message.defects or not message.is_multipart():
        raise ValueError("업로드 내용을 읽을 수 없습니다.")
    values = {}
    filenames = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if (name not in ("token", *fields) or name in values or part.is_multipart() or part.defects
                or part.get_content_disposition() != "form-data" or part.get("Content-Transfer-Encoding") is not None):
            raise ValueError("올바른 업로드 양식을 사용하세요.")
        data = part.get_payload(decode=True)
        if not isinstance(data, bytes):
            raise ValueError("업로드 내용을 읽을 수 없습니다.")
        values[name] = data
        filenames[name] = part.get_filename()
    if not compare_digest(values.get("token", b""), token.encode("ascii")):
        raise PermissionError("Invalid workspace form token")
    return values, filenames


def geometry_upload(content_type: str, body: bytes, token: str,
                    fields: dict[str, int], *, context: bool = False) -> tuple:
    controls = ("unit", "geometry", *fields, "surroundings") if context else ("unit", "geometry", *fields)
    values, filenames = multipart_upload(content_type, body, token, controls)
    unit = values.get("unit", b"").decode("ascii")
    data = values.get("geometry", b"")
    filename = filenames.get("geometry") or ""
    if unit not in UNIT_SCALES or not filename.lower().endswith(".stl") or not data or len(data) > STL_LIMIT:
        raise ValueError("12 MiB 이하의 STL 파일 한 개와 모델 단위를 선택하세요.")
    form = {name: values.get(name, b"").decode("utf-8") for name in fields}
    if any(len(value) > fields[name] for name, value in form.items()):
        raise ValueError("입력 항목의 길이를 확인하세요.")
    surrounds = None
    context_name = filenames.get("surroundings") or ""
    context_data = values.get("surroundings", b"")
    if context_name or context_data:
        if not context_name.lower().endswith(".stl") or not 0 < len(context_data) <= STL_LIMIT:
            raise ValueError("주변 건물 파일은 12 MiB 이하의 STL이어야 합니다.")
        surrounds = context_name, context_data
    return filename, unit, data, form, surrounds


def geometry_fields(unit: str, *, context: bool = False) -> str:
    options = "".join(f'<option value="{item}"{" selected" if item == unit else ""}>{item}</option>'
                      for item in UNIT_SCALES)
    surroundings = '''
      <label class="context-upload">주변 건물 STL (선택)<input type="file" name="surroundings" accept=".stl"
        aria-describedby="context-frame"></label>
      <p id="context-frame" class="path">주변 STL에는 대상과 같은 원본 단위와 좌표계를 사용하세요.</p>''' if context else ""
    return f'''
      <div class="setup-fields">
        <label>STL 파일<input type="file" name="geometry" accept=".stl" required aria-describedby="stl-size"></label>
        <label>모델 단위<select name="unit">{options}</select></label>
      </div>
      <p id="stl-size" class="path">ASCII 또는 바이너리 STL, 파일당 최대 12 MiB</p>
      {surroundings}'''


def render_geometry_form(token: str, unit: str = "m", result: str = "", error: str = "") -> str:
    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="/">← 해석 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>STL 형상 검사</h1>
      <p class="path">모서리와 삼각형의 연결 상태를 확인하고 격자 생성 전에 모델을 정리하세요.</p></div></div>
    <form action="/geometry" method="post" enctype="multipart/form-data" class="setup panel">
      <input type="hidden" name="token" value="{escape(token)}">
      {error_note}
      {geometry_fields(unit)}
      <button class="primary geometry-submit" type="submit">형상 검사</button>
    </form>
    {result}'''


def inspect_geometry(filename: str, unit: str, data: bytes) -> str:
    scale = UNIT_SCALES[unit]
    encoding, triangles = decode_stl(data)
    report = shell_topology(triangles, scale)
    passed = report["outward_nonzero_shells"]
    state, text = ("passed", "기본 형상 검사 통과") if passed else ("review", "형상 검토 필요")
    rows = "".join(f'<tr><th scope="row">{label}</th><td>{report[key]:,}</td></tr>'
                   for key, label in TOPOLOGY_FIELDS)
    volumes = [component["signed_volume_m3"] for component in report["components"]]
    result_text = (f'닫힌 형상 {len(volumes):,}개 · 체적 합계 {sum(volumes):,.6g} m³' if passed else
                   '아래 항목을 확인하고 모델을 다시 내보내세요. 닫힌 모델도 법선이 바깥쪽을 향해야 합니다.')
    lower, upper = (tuple(value * scale for value in point) for point in vertex_bounds(triangles))
    extents = []
    for axis, start, end in zip("XYZ", lower, upper, strict=True):
        span = end - start
        if not all(map(isfinite, (start, end, span))):
            raise ValueError("형상 좌표가 계산 범위를 벗어났습니다. 모델 단위를 확인하세요.")
        extents.append(f'<tr><th scope="row">{axis}</th><td>{start:,.6g}</td>'
                       f'<td>{end:,.6g}</td><td>{span:,.6g}</td></tr>')
    return f'''
      <section class="diagnostics" aria-labelledby="geometry-result">
        <h2 id="geometry-result">{escape(filename)}</h2>
        <p><span class="status {state}">{text}</span></p>
        <p>{result_text}</p>
        <p class="path">{encoding.upper()} · 삼각형 {len(triangles):,}개 · 입력 단위 {unit}</p>
        <div class="panel geometry-bounds"><table>
          <caption>원본의 좌표 범위 (m)</caption>
          <thead><tr><th scope="col">축</th><th scope="col">최소</th><th scope="col">최대</th>
            <th scope="col">길이</th></tr></thead>
          <tbody>{"".join(extents)}</tbody>
        </table></div>
        <div class="panel"><table><thead><tr><th scope="col">검사 항목</th><th scope="col">개수</th></tr></thead>
          <tbody>{rows}</tbody></table></div>
        <p class="path">표면끼리 교차하는지는 OpenFOAM의 격자 전 검사에서 확인할 수 있습니다.</p>
      </section>'''
