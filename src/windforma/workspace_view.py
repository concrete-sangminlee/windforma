"""Send a bounded visual preview of the normalized STL mesh."""

import csv
from html import escape
from math import hypot, isfinite
from pathlib import Path

from .stl import decode_stl, vertex_bounds


PREVIEW_LIMIT = 32 * 1024 * 1024
PREVIEW_TRIANGLES = 3000
BUILDING_SURFACE = Path("constant/triSurface/building.stl")
PRESSURE_FILENAME = "building_pressure.csv"


def preview_surface(case: Path, relative: Path = BUILDING_SURFACE) -> Path | None:
    surface = case / relative
    if (surface.is_symlink() or surface.parent.is_symlink() or surface.parent.parent.is_symlink()
            or not surface.is_file()):
        return None
    return surface


def shape_preview(surface: Path, *, frame: tuple[tuple, float] | None = None) -> dict:
    with surface.open("rb") as stream:
        data = stream.read(PREVIEW_LIMIT + 1)
    if len(data) > PREVIEW_LIMIT:
        raise ValueError("STL이 32 MiB보다 커서 미리 보기를 표시할 수 없습니다.")
    _, triangles = decode_stl(data)
    if frame is None:
        lower, upper = vertex_bounds(triangles)
        width = max(end - start for start, end in zip(lower, upper, strict=True))
        if not isfinite(width) or width <= 0:
            raise ValueError("형상의 좌표 범위를 표시할 수 없습니다.")
        center = tuple(start / 2 + end / 2 for start, end in zip(lower, upper, strict=True))
    else:
        center, width = frame
    count = min(len(triangles), PREVIEW_TRIANGLES)
    return {
        "model_triangles": len(triangles),
        "triangles": [
            [[round((value - origin) / width, 5) for value, origin in zip(point, center, strict=True)]
             for point in triangles[index * len(triangles) // count]]
            for index in range(count)
        ],
        "center_m": center, "span_m": width,
    }


def pressure_preview(path: Path, center: tuple, scale: float) -> dict:
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("외벽 압력 파일이 16 MiB보다 큽니다. 원본 CSV를 사용하세요.")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = ("x_m", "y_m", "z_m", "area_x_m2", "area_y_m2", "area_z_m2", "cp")
        if not set(columns).issubset(reader.fieldnames or ()):
            raise ValueError("외벽 압력 파일에서 면 중심과 Cp를 읽을 수 없습니다.")
        for row in reader:
            try:
                x, y, z, nx, ny, nz, cp = (float(row[key]) for key in columns)
            except (TypeError, ValueError) as error:
                raise ValueError(f"외벽 압력 {reader.line_num}행을 읽을 수 없습니다.") from error
            normal = hypot(nx, ny, nz)
            point = tuple((value - origin) / scale for value, origin in zip((x, y, z), center, strict=True))
            if not all(map(isfinite, (*point, cp, normal))) or normal <= 0:
                raise ValueError(f"외벽 압력 {reader.line_num}행에서 잘못된 면 데이터를 찾았습니다.")
            coordinates = (*point, nx / normal, ny / normal, nz / normal)
            rows.append((*(round(value, 5) for value in coordinates), cp))
    if not rows:
        raise ValueError("표시할 외벽 압력 표본이 없습니다.")
    low = min(rows, key=lambda row: row[-1])
    high = max(rows, key=lambda row: row[-1])
    count = min(len(rows), PREVIEW_TRIANGLES)
    indices = {index * len(rows) // count for index in range(count)}
    if count < len(rows):
        indices.update((rows.index(low), rows.index(high)))
    return {"sample_count": len(rows), "cp_range": (low[-1], high[-1]),
            "samples": [rows[index] for index in sorted(indices)]}


def render_shape_preview(url: str) -> str:
    return f'''
    <section class="shape-preview panel" aria-labelledby="shape-heading" data-shape-url="{escape(url)}">
      <div class="shape-bar"><h2 id="shape-heading">건물 형상</h2>
        <div class="shape-views" role="group" aria-label="형상 보기 방향">
          <button type="button" data-view="iso" aria-pressed="true">입체</button>
          <button type="button" data-view="top" aria-pressed="false">평면</button>
          <button type="button" data-view="south" aria-pressed="false">남측</button>
          <button type="button" data-view="east" aria-pressed="false">동측</button>
        </div>
      </div>
      <canvas role="img" aria-label="STL 건물의 입체 보기" width="640" height="360">STL 건물의 형상</canvas>
      <div class="shape-pressure" data-shape-surroundings hidden>
        <label><input type="checkbox" data-context-layer checked>주변 건물</label>
        <span>청록색 대상 건물 · 회색 주변 건물</span>
      </div>
      <div class="shape-pressure" data-shape-pressure hidden>
        <label><input type="checkbox" data-pressure-layer>외벽 Cp 표본</label>
        <label data-pressure-surface-control hidden>압력 표면<select data-pressure-surface>
          <option value="target">대상 건물</option><option value="context">주변 건물</option>
        </select></label>
        <span data-pressure-legend></span>
      </div>
      <p class="shape-caption wind-caption" data-wind-caption hidden></p>
      <p class="shape-caption" data-shape-status role="status">형상 읽는 중</p>
      <noscript><p class="empty">형상 미리 보기에는 JavaScript가 필요합니다.</p></noscript>
    </section>
    <script src="/shape.js" defer></script>'''
