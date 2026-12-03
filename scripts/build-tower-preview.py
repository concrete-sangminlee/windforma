"""Build the downloadable, self-contained viewer from the packaged tower case."""

import argparse
from base64 import b64encode
from html import escape
import json
from pathlib import Path
import tomllib

from windforma.config import Job
from windforma.workspace_example import TOWER
from windforma.workspace_static import static_asset
from windforma.workspace_view import BUILDING_SURFACE, PRESSURE_FILENAME, pressure_preview, render_shape_preview, shape_preview


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/concrete-sangminlee/windforma"


def build_preview() -> str:
    job = Job.read_case(TOWER)
    mesh = json.loads((TOWER / "stl-summary.json").read_bytes())["mesh"]
    geometry = shape_preview(TOWER / BUILDING_SURFACE)
    frame = geometry["center_m"], geometry["span_m"]
    geometry.update(surroundings=shape_preview(TOWER / BUILDING_SURFACE.with_name("context.stl"), frame=frame),
                    wind_from_deg=job.wind.from_deg, wind_towards_xy=job.wind.direction, pressure_available=True)
    pressures = {}
    sources = {}
    for key, name in (("pressure", PRESSURE_FILENAME), ("context_pressure", "context_pressure.csv")):
        source = TOWER / name
        pressures[key] = pressure_preview(source, *frame)
        sources[name] = "data:text/csv;base64," + b64encode(source.read_bytes()).decode("ascii")
    data = json.dumps({"geometry": geometry, "pressure": pressures, "files": sources},
                      allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    css = static_asset("workspace.css")[0].decode()
    script = static_asset("shape.js")[0].decode()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    notices = "\n\n".join((ROOT / name).read_text(encoding="utf-8").strip()
                          for name in ("NOTICE", "LICENSE", "LICENSES/MIT-legacy.txt"))
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tower surface pressures · Windforma</title>
<style>{css}
#licenses pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
</style></head><body>
<a class="skip-link" href="#case-geometry">Skip to pressure viewer</a>
<header class="masthead"><div class="frame workbar">
  <a class="brand" href="{REPOSITORY}"><span aria-hidden="true"></span>Windforma</a>
  <nav aria-label="Project"><a href="{REPOSITORY}/blob/v{version}/docs/workspace.md#inspect-a-solved-case">Case guide</a>
  <a href="{REPOSITORY}/releases/tag/v{version}">Get the full workspace</a></nav>
</div></header>
<main class="frame">
  <div class="intro"><div><h1>Tower surface pressures</h1>
  <p>Explore a steady OpenFOAM v{mesh["openfoam_version"]} solution for the tower and its neighbour.
  Select Minimum Cp or Maximum Cp to locate a face and inspect its recorded pressure.</p></div></div>
  <dl class="metrics">
    <div><dt>Tower height</dt><dd>{job.building.height_m:g}<small> m</small></dd></div>
    <div><dt>Wind from</dt><dd>{job.wind.from_deg:g}°</dd></div>
    <div><dt>Wind at {job.wind.reference_height_m:g} m</dt><dd>{job.wind.reference_speed_m_s:g}<small> m/s</small></dd></div>
    <div><dt>Mesh cells</dt><dd>{mesh["mesh_quality"]["cells"]:,}</dd></div>
  </dl>
  {render_shape_preview(None, pressure=True)}
  <p>Minimum and maximum Cp compare faces in this steady solution. Coordinates use east (+X), north (+Y) and up (+Z).</p>
  <details id="licenses"><summary>Windforma {version} · License and notices</summary><pre>{escape(notices)}</pre></details>
</main>
<script type="application/json" id="tower-preview-data">{data}</script>
<script>{script}</script></body></html>
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="destination HTML file")
    args = parser.parse_args()
    args.output.write_text(build_preview(), encoding="utf-8", newline="\n")
