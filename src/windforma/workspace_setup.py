"""Read the browser's rectangular building setup as an existing Windforma Job."""

from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .abl_observations import read_inlet_observations
from .case import prepare_case
from .config import Job
from .stl import decode_stl, vertex_bounds
from .stl_context import CONTEXT_SURFACE
from .stl_copy import copy_stl_mesh
from .stl_mesh import NearWallRefinement, WallLayers, prepare_stl_mesh
from .stl_mesh_report import stl_mesh_report
from .stl_transform import normalize_stl, normalize_stl_context
from .workspace_geometry import UNIT_SCALES, geometry_fields
from .workspace_runs import STL_MESH_REPORT, STL_PREPARATION, record_workspace_box, record_workspace_stl, verify_workspace_stl_solve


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
AIR_FIELDS = (
    ("ground_roughness_length_m", "지면 거칠기 길이 (m)", ""),
    ("air_density_kg_m3", "공기 밀도 (kg/m³)", "1.225"),
)
SOLVER_FIELDS = (
    ("cells_per_height", "높이 기준 셀 수", "8"),
    ("iterations", "최대 반복 횟수", "400"),
    ("ranks", "MPI 프로세스 수", "1"),
)
DOMAIN_FIELDS = (
    ("upstream_h", "상류 여유 (H)", "5"),
    ("downstream_h", "하류 여유 (H)", "15"),
    ("lateral_h", "측면 여유 (H)", "5"),
    ("above_roof_h", "지붕 위 여유 (H)", "5"),
)
SURFACE_FIELDS = (
    ("refinement_level", "대상 표면 세분화 레벨", "2"),
    ("context_refinement_level", "주변 표면 세분화 레벨", ""),
)
WAKE_LENGTH = (("wake_length_h", "후류 길이 (H)", ""),)
WAKE_LEVEL = (("wake_level", "후류 세분화 레벨", ""),)
WALL_DISTANCE = (("wall_refine_distance_m", "대상 벽면 세분화 거리 (m)", ""),)
WALL_LEVEL = (("wall_refine_level", "벽면 근접 세분화 레벨", ""),)
LAYER_COUNT = (("wall_layers", "벽면 층 수", ""),)
LAYER_FIELDS = (
    ("first_layer_m", "첫 층 두께 (m)", ""),
    ("layer_expansion", "층 팽창비", ""),
)
STL_GRID_FIELDS = SURFACE_FIELDS + WAKE_LENGTH + WAKE_LEVEL + WALL_DISTANCE + WALL_LEVEL + LAYER_COUNT + LAYER_FIELDS
CASE_NAME = re.compile(r"[a-zA-Z0-9\uac00-\ud7a3][a-zA-Z0-9\uac00-\ud7a3_-]{0,63}")
INLET_CSV_LIMIT = 2400
STL_SETUP_FIELDS = {
    "name": 128,
    **{key: 128 for key, _, _ in WIND_FIELDS + AIR_FIELDS + SOLVER_FIELDS + DOMAIN_FIELDS + STL_GRID_FIELDS},
    "inlet_csv": INLET_CSV_LIMIT,
}


def setup_name(values: dict[str, str]) -> str:
    name = values.get("name", "").strip()
    if not CASE_NAME.fullmatch(name):
        raise ValueError("케이스 이름은 한글, 영문, 숫자로 시작하는 1–64자여야 합니다. 하이픈과 밑줄을 사용할 수 있습니다.")
    return name


def integer_settings(values: dict[str, str], fields: tuple, minimum: int) -> dict[str, int]:
    settings = {}
    for key, label, _ in fields:
        value = values.get(key, "").strip()
        if value:
            try:
                settings[key] = int(value)
                if settings[key] < minimum:
                    raise ValueError(value)
            except ValueError as error:
                raise ValueError(f"{label}에 {minimum} 이상의 정수를 입력하세요.") from error
    return settings


def float_settings(values: dict[str, str], fields: tuple) -> dict[str, float]:
    settings = {}
    for key, label, _ in fields:
        value = values.get(key, "").strip()
        if value:
            try:
                settings[key] = float(value)
            except ValueError as error:
                raise ValueError(f"{label}에 숫자를 입력하세요.") from error
    return settings


def setup_job(values: dict[str, str], dimensions: tuple[float, ...] | None = None) -> tuple[str, Job]:
    name = setup_name(values)
    inputs = {}
    for section, fields in (("building", BUILDING_FIELDS), ("wind", WIND_FIELDS)):
        if section == "building" and dimensions is not None:
            inputs[section] = dict(zip((key for key, _, _ in fields), dimensions, strict=True))
            continue
        section_values = {}
        for key, label, _ in fields:
            try:
                section_values[key] = float(values.get(key, ""))
            except ValueError as error:
                raise ValueError(f"{label}에 숫자를 입력하세요.") from error
        inputs[section] = section_values
    inputs["wind"].update(float_settings(values, AIR_FIELDS))
    inputs["domain"] = float_settings(values, DOMAIN_FIELDS)
    solver = integer_settings(values, SOLVER_FIELDS, 1)
    if solver:
        inputs["solver"] = solver
    inlet_csv = values.get("inlet_csv", "").strip()
    if inlet_csv:
        if len(inlet_csv) > INLET_CSV_LIMIT:
            raise ValueError(f"실측 접근류 CSV는 최대 {INLET_CSV_LIMIT:,}자까지 입력할 수 있습니다.")
        try:
            rows = read_inlet_observations(inlet_csv.encode("utf-8"))
        except ValueError as error:
            raise ValueError(f"실측 접근류 CSV의 열과 값을 확인하세요. {error}") from error
        inputs["wind"]["inlet_velocity_profile"] = [(height, speed) for height, speed, _ in rows]
        if rows[0][2] is not None:
            inputs["wind"]["inlet_tke_profile"] = [(height, k) for height, _, k in rows]
    try:
        return name, Job.from_mapping(inputs)
    except ValueError as error:
        raise ValueError(f"입력값을 확인하세요. {error}") from error


def publish_prepared_directory(case: Path, destination: Path, manifest: str) -> None:
    destination.mkdir()
    for item in case.iterdir():
        if item.name != manifest:
            item.replace(destination / item.name)
    (case / manifest).replace(destination / manifest)


def duplicate_checked_stl(source: Path, prepared: Path) -> None:
    assets = ("geometry-source.stl", "geometry-import.json")
    if (source / CONTEXT_SURFACE).is_file():
        assets += ("context-source.stl", "target-transform.json")
    if any((source / file).is_symlink() or not (source / file).is_file() for file in assets):
        raise ValueError("원본 STL과 좌표 변환 기록을 확인하세요.")
    data = {file: (source / file).read_bytes() for file in assets}
    snapshot = json.loads((source / STL_PREPARATION).read_bytes())
    expected = snapshot.get("sha256") if isinstance(snapshot, dict) and snapshot.get("schema_version") == 1 else None
    if not isinstance(expected, dict):
        raise ValueError("원본 STL 체크섬 기록을 확인하세요.")
    if any(sha256(raw).hexdigest() != expected.get(file) for file, raw in data.items()):
        raise ValueError("원본 형상 파일 또는 좌표 변환 기록이 변경됐습니다.")
    copy_stl_mesh(source, prepared)
    if sha256((prepared / "system/fvSchemes").read_bytes()).hexdigest() != expected.get("system/fvSchemes"):
        raise ValueError("원본 격자의 계산 설정 파일이 변경됐습니다.")
    for file, raw in data.items():
        (prepared / file).write_bytes(raw)
    record_workspace_stl(prepared)
    verify_workspace_stl_solve(prepared)
    report = stl_mesh_report(prepared)
    (prepared / STL_MESH_REPORT).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def duplicate_workspace_case(root: Path, source: Path, values: dict[str, str], *, imported: bool) -> str:
    name = setup_name(values)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(prefix=".windforma-copy-", dir=root) as folder:
        prepared = Path(folder) / "case"
        if imported:
            duplicate_checked_stl(source, prepared)
        else:
            prepare_case(Job.read_case(source), prepared)
            record_workspace_box(prepared)
        publish_prepared_directory(prepared, destination, "inputs.json")
    return name


def duplicate_case_form(source: str, back: str, token: str, study: str | None,
                        name: str = "", error: str = "", *, imported: bool) -> str:
    alert = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    scope = f'<input type="hidden" name="study" value="{escape(study)}">' if study else ""
    description = "원본 입력과 검사를 마친 STL 격자를 사용해 새 케이스를 준비합니다." if imported else "원본 입력으로 새 OpenFOAM 케이스를 준비합니다."
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="{escape(back)}">← 원본 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>케이스 복제</h1><p class="path">{escape(source)}</p></div></div>
    <form action="/duplicate" method="post" class="panel setup">
      <input type="hidden" name="token" value="{escape(token)}">
      <input type="hidden" name="source" value="{escape(source)}">{scope}
      {alert}
      <label class="case-name">새 케이스 이름<input name="name" maxlength="64" required value="{escape(name)}"></label>
      <p class="path">{description}</p>
      <button class="primary" type="submit">새 케이스 만들기</button>
    </form>'''


def prepare_workspace_stl(root: Path, filename: str, unit: str, data: bytes, values: dict[str, str],
                          surroundings: tuple[str, bytes] | None = None) -> str:
    name = setup_name(values)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    surfaces = integer_settings(values, SURFACE_FIELDS, 0)
    target_level = surfaces.get("refinement_level", 2)
    context_level = surfaces.get("context_refinement_level")
    if context_level is not None and surroundings is None:
        raise ValueError("주변 표면 세분화 레벨을 지정하려면 주변 건물 STL을 함께 선택하세요.")
    wake_length = float_settings(values, WAKE_LENGTH).get("wake_length_h")
    wake_level = integer_settings(values, WAKE_LEVEL, 0).get("wake_level")
    if wake_length is None and wake_level is not None:
        raise ValueError("후류 세분화 레벨을 지정하려면 후류 길이를 입력하세요.")
    wall_distance = float_settings(values, WALL_DISTANCE).get("wall_refine_distance_m")
    wall_level = integer_settings(values, WALL_LEVEL, 0).get("wall_refine_level")
    if wall_distance is None and wall_level is not None:
        raise ValueError("벽면 근접 세분화 레벨을 지정하려면 대상 벽면 세분화 거리를 입력하세요.")
    near_wall = (NearWallRefinement(wall_distance, target_level if wall_level is None else wall_level)
                 if wall_distance is not None else None)
    layer_count = integer_settings(values, LAYER_COUNT, 1).get("wall_layers")
    layer_settings = float_settings(values, LAYER_FIELDS)
    if layer_count is None and layer_settings:
        raise ValueError("층 두께나 팽창비를 지정하려면 벽면 층 수를 입력하세요.")
    if layer_count is not None and "first_layer_m" not in layer_settings:
        raise ValueError("벽면 층을 만들려면 첫 층 두께를 입력하세요.")
    layers = (WallLayers(layer_count, layer_settings["first_layer_m"], layer_settings.get("layer_expansion", 1.25))
              if layer_count is not None else None)
    with TemporaryDirectory(prefix=".windforma-import-", dir=root) as directory:
        staging = Path(directory)
        source, normalized = staging / "source.stl", staging / "normalized.stl"
        source.write_bytes(data)
        transform = normalize_stl(source, normalized, UNIT_SCALES[unit])
        transform["output"] = "constant/triSurface/building.stl"
        context = None
        context_record = None
        if surroundings is not None:
            name_context, raw_context = surroundings
            context_source = staging / "context-source.stl"
            context_source.write_bytes(raw_context)
            transform_file = staging / "target-transform.json"
            transform_file.write_text(json.dumps(transform, indent=2) + "\n", encoding="utf-8")
            context = staging / "context.stl"
            context_record = normalize_stl_context(context_source, transform_file, context)
            context_record.update(source_name=name_context, output="constant/triSurface/context.stl")
        _, triangles = decode_stl(normalized.read_bytes())
        lower, upper = vertex_bounds(triangles)
        _, job = setup_job(values, tuple(high - low for low, high in zip(lower, upper, strict=True)))
        case = staging / "case"
        mesh = prepare_stl_mesh(job, normalized, case, target_level, wake_length, wake_level,
                                layers=layers, near_wall=near_wall,
                                context=context, context_level=context_level)
        if mesh["canonical_sha256"] != transform["output_sha256"]:
            raise ValueError("정규화한 STL과 격자 입력의 체크섬이 다릅니다.")
        source.replace(case / "geometry-source.stl")
        metadata = {**transform, "source_name": filename, "source_unit": unit}
        if context_record is not None:
            context_source.replace(case / "context-source.stl")
            transform_file.replace(case / "target-transform.json")
            metadata["surroundings"] = context_record
        (case / "geometry-import.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        record_workspace_stl(case)
        publish_prepared_directory(case, destination, "inputs.json")
    return name


def setup_form(token: str, values: dict[str, str] | None = None, error: str = "", *, imported: bool = False) -> str:
    values = {} if values is None else values

    def fields(items, *, constraints: str = 'required step="any"'):
        return "".join(f'<label>{label}<input type="number" {constraints} name="{key}" '
                       f'value="{escape(values.get(key, initial))}"></label>' for key, label, initial in items)

    error_note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    heading = "STL 케이스 만들기" if imported else "직육면체 케이스 만들기"
    action = '/new-stl' if imported else '/new'
    enctype = ' enctype="multipart/form-data"' if imported else ''
    setup_hint = ("원본 단위를 지정하면 형상을 미터로 변환하고 건물 중심과 바닥을 정렬합니다." if imported
                  else "예제 값을 편집해 OpenFOAM 입력 파일을 준비하세요.")
    geometry = (f'<fieldset><legend>건물 STL</legend>{geometry_fields(values.get("unit", "m"), context=True)}</fieldset>' if imported
                else f'<fieldset><legend>건물 치수</legend><div class="setup-fields">{fields(BUILDING_FIELDS)}</div></fieldset>')
    inlet_csv = values.get("inlet_csv", "")
    profile_open = " open" if inlet_csv else ""
    air_open = " open" if any(values.get(key, initial) not in ("", initial) for key, _, initial in AIR_FIELDS) else ""
    solver_fields = SOLVER_FIELDS + (STL_GRID_FIELDS if imported else ())
    solver_open = " open" if any(values.get(key, initial) not in ("", initial) for key, _, initial in solver_fields) else ""
    domain_open = " open" if any(values.get(key, initial) not in ("", initial) for key, _, initial in DOMAIN_FIELDS) else ""
    surfaces = f'''
      <div class="setup-fields">{fields(SURFACE_FIELDS, constraints='step="1" min="0"')}</div>
      <p class="path">주변 레벨을 비우면 대상과 같은 표면 세분화 레벨을 적용합니다.</p>''' if imported else ""
    wake = f'''
      <div class="setup-fields">{fields(WAKE_LENGTH, constraints='step="any" min="0"')}
        {fields(WAKE_LEVEL, constraints='step="1" min="0"')}</div>
      <p class="path">후류 길이를 입력하면 풍하측을 세분화합니다. 레벨을 비우면 1로 설정합니다.</p>''' if imported else ""
    wall = f'''
      <div class="setup-fields">{fields(WALL_DISTANCE, constraints='step="any" min="0"')}
        {fields(WALL_LEVEL, constraints='step="1" min="0"')}</div>
      <p class="path">지정한 거리 안에서 대상 벽면 근처의 격자를 세분화합니다. 레벨을 비우면 대상 표면 레벨을 사용합니다.</p>''' if imported else ""
    layer_open = " open" if any(values.get(key, "").strip() for key, _, _ in LAYER_COUNT + LAYER_FIELDS) else ""
    layers = f'''
      <details{layer_open}>
        <summary>벽면 층 격자</summary>
        <div class="setup-fields">{fields(LAYER_COUNT, constraints='step="1" min="1"')}
          {fields(LAYER_FIELDS, constraints='step="any" min="0"')}</div>
        <p class="path">대상 건물 벽면에 격자 층을 추가합니다. 팽창비를 비우면 1.25를 사용합니다.</p>
      </details>''' if imported else ""
    return f'''
    <nav class="case-nav" aria-label="케이스 탐색"><a href="/">← 해석 케이스</a></nav>
    <div class="intro detail-intro"><div><h1>{heading}</h1><p class="path">{setup_hint}</p></div></div>
    <nav class="setup-types" aria-label="건물 형상">
      <a href="/new"{' aria-current="page"' if not imported else ''}>직육면체</a>
      <a href="/new-stl"{' aria-current="page"' if imported else ''}>STL 가져오기</a>
    </nav>
    <form action="{action}" method="post"{enctype} class="setup panel">
      <input type="hidden" name="token" value="{escape(token)}">
      {error_note}
      <label class="case-name">케이스 이름<input name="name" required maxlength="64"
        value="{escape(values.get('name', ''))}"></label>
      {geometry}
      <fieldset><legend>접근류</legend><div class="setup-fields">{fields(WIND_FIELDS)}</div>
        <p class="path">북쪽에서 시계방향으로 잽니다. 270°는 서쪽에서 오는 바람입니다.</p>
        <details class="air-setup"{air_open}>
          <summary>지면과 공기 설정</summary>
          <div class="setup-fields">{fields(AIR_FIELDS, constraints='step="any" min="0"')}</div>
          <p class="path">지면 값을 비우면 유입 거칠기 길이를 사용합니다. 공기 밀도를 적용해 압력과 힘을 계산합니다.</p>
        </details>
        <details class="inlet-setup"{profile_open}>
          <summary>실측 접근류 사용 (선택)</summary>
          <label for="inlet-csv">높이별 접근류 CSV</label>
          <p class="path" id="inlet-csv-help">첫 줄에 <code>height_m,mean_speed_m_s</code>를 넣고
            높이(m)와 평균 풍속(m/s)을 붙여넣으세요. 난류에너지(m²/s²)는 <code>k_m2_s2</code> 열에 입력합니다.
            풍속은 위 기준 높이와 기준 풍속에 맞춰 조정됩니다.</p>
          <textarea id="inlet-csv" name="inlet_csv" rows="5" maxlength="{INLET_CSV_LIMIT}"
            spellcheck="false" aria-describedby="inlet-csv-help">{escape(inlet_csv)}</textarea>
        </details>
      </fieldset>
      <details class="solver-setup"{solver_open}>
        <summary>격자와 계산 설정</summary>
        <div class="setup-fields">{fields(SOLVER_FIELDS, constraints='step="1" min="1"')}</div>
        {surfaces}
        {wake}
        {wall}
        {layers}
        <p class="path">높이 기준 셀 수를 늘리면 기본 격자가 촘촘해집니다. MPI 프로세스 수는 실행 환경에 맞춰 지정하세요.</p>
      </details>
      <details class="solver-setup"{domain_open}>
        <summary>계산 영역 설정</summary>
        <div class="setup-fields">{fields(DOMAIN_FIELDS, constraints='step="any" min="0"')}</div>
        <p class="path">H는 대상 건물 높이입니다. 지붕에서 계산 영역 상단까지의 간격을 지정할 수 있습니다.</p>
      </details>
      <button class="primary" type="submit">케이스 만들기</button>
    </form>'''
