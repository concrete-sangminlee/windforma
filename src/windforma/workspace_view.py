"""Send a bounded visual preview of the normalized STL mesh."""

from html import escape
from math import isfinite
from pathlib import Path

from .stl import decode_stl, vertex_bounds


PREVIEW_LIMIT = 32 * 1024 * 1024
PREVIEW_TRIANGLES = 3000
BUILDING_SURFACE = Path("constant/triSurface/building.stl")


def preview_surface(case: Path) -> Path | None:
    surface = case / BUILDING_SURFACE
    if (surface.is_symlink() or surface.parent.is_symlink() or surface.parent.parent.is_symlink()
            or not surface.is_file()):
        return None
    return surface


def shape_preview(surface: Path) -> dict:
    with surface.open("rb") as stream:
        data = stream.read(PREVIEW_LIMIT + 1)
    if len(data) > PREVIEW_LIMIT:
        raise ValueError("STL이 32 MiB보다 커서 미리 보기를 표시할 수 없습니다.")
    _, triangles = decode_stl(data)
    lower, upper = vertex_bounds(triangles)
    width = max(end - start for start, end in zip(lower, upper, strict=True))
    if not isfinite(width) or width <= 0:
        raise ValueError("형상의 좌표 범위를 표시할 수 없습니다.")
    center = tuple(start / 2 + end / 2 for start, end in zip(lower, upper, strict=True))
    count = min(len(triangles), PREVIEW_TRIANGLES)
    return {
        "model_triangles": len(triangles),
        "triangles": [
            [[round((value - origin) / width, 5) for value, origin in zip(point, center, strict=True)]
             for point in triangles[index * len(triangles) // count]]
            for index in range(count)
        ],
    }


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
      <p class="shape-caption wind-caption" data-wind-caption hidden></p>
      <p class="shape-caption" data-shape-status role="status">형상 읽는 중</p>
      <noscript><p class="empty">형상 미리 보기에는 JavaScript가 필요합니다.</p></noscript>
    </section>
    <script src="/shape.js" defer></script>'''
