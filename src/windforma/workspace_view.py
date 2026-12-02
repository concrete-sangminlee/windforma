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
        raise ValueError("The STL exceeds the 32 MiB preview limit.")
    _, triangles = decode_stl(data)
    if frame is None:
        lower, upper = vertex_bounds(triangles)
        width = max(end - start for start, end in zip(lower, upper, strict=True))
        if not isfinite(width) or width <= 0:
            raise ValueError("Unable to display the geometry bounds.")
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
        raise ValueError("The pressure file exceeds the 16 MiB preview limit. Use the original CSV.")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = ("x_m", "y_m", "z_m", "area_x_m2", "area_y_m2", "area_z_m2", "cp")
        if not set(columns).issubset(reader.fieldnames or ()):
            raise ValueError("Unable to read face centres and Cp from the pressure file.")
        for row in reader:
            try:
                x, y, z, nx, ny, nz, cp = (float(row[key]) for key in columns)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Unable to read pressure row {reader.line_num}.") from error
            normal = hypot(nx, ny, nz)
            point = tuple((value - origin) / scale for value, origin in zip((x, y, z), center, strict=True))
            if not all(map(isfinite, (*point, cp, normal))) or normal <= 0:
                raise ValueError(f"Invalid face data in pressure row {reader.line_num}.")
            coordinates = (*point, nx / normal, ny / normal, nz / normal)
            rows.append((*(round(value, 5) for value in coordinates), cp))
    if not rows:
        raise ValueError("The pressure file contains no samples to display.")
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
      <div class="shape-bar"><h2 id="shape-heading">Building geometry</h2>
        <div class="shape-views" role="group" aria-label="Geometry view">
          <button type="button" data-view="iso" aria-pressed="true">Isometric</button>
          <button type="button" data-view="top" aria-pressed="false">Plan</button>
          <button type="button" data-view="south" aria-pressed="false">South</button>
          <button type="button" data-view="east" aria-pressed="false">East</button>
        </div>
      </div>
      <canvas role="img" aria-label="Isometric view of the STL building" width="640" height="360">STL building geometry</canvas>
      <div class="shape-pressure" data-shape-surroundings hidden>
        <label><input type="checkbox" data-context-layer checked>Surroundings</label>
        <span>Teal target building · grey surroundings</span>
      </div>
      <div class="shape-pressure" data-shape-pressure hidden>
        <label><input type="checkbox" data-pressure-layer>Surface Cp samples</label>
        <label data-pressure-surface-control hidden>Pressure surface<select data-pressure-surface>
          <option value="target">Target building</option><option value="context">Surroundings</option>
        </select></label>
        <p data-pressure-legend role="status" hidden></p>
        <div class="pressure-scale" data-pressure-scale role="group" aria-label="Pressure coefficient colour scale" hidden>
          <div class="pressure-gradient" aria-hidden="true"></div>
          <div class="pressure-ticks"><span data-pressure-low></span><span>0</span><span data-pressure-high></span></div>
          <div class="pressure-ticks"><span>Suction</span><span>Positive pressure</span></div>
        </div>
      </div>
      <p class="shape-caption wind-caption" data-wind-caption hidden></p>
      <p class="shape-caption" data-shape-status role="status">Loading geometry</p>
      <noscript><p class="empty">The geometry preview requires JavaScript.</p></noscript>
    </section>
    <script src="/shape.js" defer></script>'''
