"""Build a portable surface pressure report from a solved steady STL case."""

from functools import cache
from hashlib import sha256
from html import escape
from importlib.metadata import distribution
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
import tomllib

from .abl_profile import inlet_speed
from .config import Job
from .pressure_resultant import pressure_axis
from .stl_context import CONTEXT_SURFACE
from .workspace_static import static_asset
from .workspace_view import (
    BUILDING_SURFACE, PRESSURE_FILENAME, PRESSURE_LIMIT, PREVIEW_LIMIT,
    pressure_stream_preview, preview_surface, render_shape_preview, shape_preview_data,
)


REPOSITORY = "https://github.com/concrete-sangminlee/windforma"


@cache
def distribution_notices() -> tuple[str, str]:
    root = Path(__file__).resolve().parents[2]
    names = ("NOTICE", "LICENSE", "LICENSES/MIT-legacy.txt")
    if (root / "src/windforma/workspace_offline.py").resolve() == Path(__file__).resolve():
        version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        texts = [(root / name).read_text(encoding="utf-8") for name in names]
    else:
        package = distribution("windforma")
        version = package.version
        texts = [package.read_text(f"licenses/{name}") for name in names]
    if not all(texts):
        raise ValueError("Windforma license files are missing. Reinstall the release wheel.")
    return version, "\n\n".join(text.strip() for text in texts)


def report_source(path: Path, limit: int, expected: str | None) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} is missing from the case.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds the {limit // (1024 * 1024)} MiB report limit.")
    if expected is not None and sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name} differs from the file recorded by the solve.")
    return data


def pressure_report(case: Path, report: dict, status: str, *, study: str | None = None) -> str:
    if report.get("kind") != "stl_steady_rans":
        raise ValueError("The pressure report requires a solved steady STL case.")
    mesh = report["mesh"]
    inputs = report.get("execution_inputs", {}).get("sha256", {})
    job = Job.from_mapping(json.loads(report_source(case / "inputs.json", 1024 * 1024, inputs.get("inputs.json"))))
    geometry = {}
    pressures = {}
    sources = {}
    load_sections = []
    frame = None
    surfaces = [(BUILDING_SURFACE, mesh.get("canonical_sha256"), "pressure", PRESSURE_FILENAME, "pressure_integration")]
    if mesh.get("context") or report.get("context_pressure_integration"):
        context_hash = (mesh.get("context") or {}).get("sha256")
        surfaces.append((Path(CONTEXT_SURFACE), context_hash, "context_pressure", "context_pressure.csv", "context_pressure_integration"))
    verified = bool(inputs.get("inputs.json"))
    for relative, surface_hash, layer, filename, integration in surfaces:
        path = preview_surface(case, relative)
        if path is None:
            raise ValueError(f"{relative.name} is missing from the case.")
        surface_hash = surface_hash or inputs.get(relative.as_posix())
        surface = shape_preview_data(report_source(path, PREVIEW_LIMIT, surface_hash), frame=frame)
        if frame is None:
            geometry = surface
            frame = geometry["center_m"], geometry["span_m"]
        else:
            geometry["surroundings"] = surface
        verified = verified and bool(surface_hash)
        audit = report.get(integration) or {}
        if layer == "context_pressure" and not audit:
            continue
        table_hash = audit.get("table_sha256")
        raw = report_source(case / filename, PRESSURE_LIMIT, table_hash)
        with TextIOWrapper(BytesIO(raw), encoding="utf-8-sig", newline="") as stream:
            pressures[layer] = pressure_stream_preview(stream, *frame)
        if audit.get("face_count", pressures[layer]["sample_count"]) != pressures[layer]["sample_count"]:
            raise ValueError(f"{filename} has a different face count from the solve.")
        label = "Target building" if layer == "pressure" else "Surroundings"
        if audit:
            load_sections.append(surface_loads(job, audit, label))
        sources[filename] = raw.decode("utf-8")
        verified = verified and bool(table_hash)
    geometry.update(wind_from_deg=job.wind.from_deg, wind_towards_xy=job.wind.direction, pressure_available=True)
    data = json.dumps({"geometry": geometry, "pressure": pressures, "files": sources},
                      allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return render_report(case.name, study, job, mesh, status, verified, data, "".join(load_sections))


def surface_loads(job: Job, audit: dict, label: str) -> str:
    force = audit.get("integrated_pressure_force_xyz_n")
    moment = audit.get("integrated_pressure_moment_xyz_nm")
    if force is None or moment is None:
        return ""
    wx, wy = job.wind.direction
    area = job.building.height_m * (abs(wx) * job.building.depth_m + abs(wy) * job.building.width_m)
    axis = pressure_axis(force, moment, area * job.wind.dynamic_pressure_pa)

    def xyz(values, scale):
        return ", ".join(f"{value / scale:,.3f}" for value in values)

    if axis is None:
        axis_text = "<p>The resultant is too small to locate a stable force axis. Retain the full force and moment.</p>"
    else:
        closest, torque = axis
        axis_text = (f"<p>Closest point on the force axis to the case origin (m): <strong>{xyz(closest, 1)}</strong>. "
                     f"Signed torque about that axis: <strong>{torque / 1000:,.3f} kN·m</strong>.</p>")
    return (f"<h3>{label}</h3><p>Pressure force XYZ (kN): <strong>{xyz(force, 1000)}</strong><br>"
            f"Moment XYZ about the case origin (kN·m): <strong>{xyz(moment, 1000)}</strong></p>{axis_text}")


def inflow_details(job: Job) -> str:
    wind = job.wind
    model = "tabulated" if wind.inlet_velocity_profile is not None else "neutral logarithmic"
    return f"""<details class="panel"><summary>Wind and terrain inputs</summary>
    <p>The solver uses a {model} mean velocity profile. At roof height ({job.building.height_m:g} m),
    the prescribed inlet speed is {inlet_speed(wind, job.building.height_m):.2f} m/s.</p>
    <p>Inlet roughness length z₀ = {wind.roughness_length_m:g} m. Ground roughness length z₀ = {wind.effective_ground_roughness_length_m:g} m.
    Reference air density = {wind.air_density_kg_m3:g} kg/m³. Reference dynamic pressure = {wind.dynamic_pressure_pa:g} Pa.</p>
    <p>These are the case inputs. A design gust, averaging period and return period require separate wind-climate evidence.</p></details>"""


def render_report(name: str, study: str | None, job: Job, mesh: dict, status: str, verified: bool, data: str, loads: str) -> str:
    version, notices = distribution_notices()
    title = escape(f"{study} / {name}" if study else name)
    css = static_asset("workspace.css")[0].decode()
    script = static_asset("shape.js")[0].decode()
    cells = mesh["mesh_quality"]["cells"]
    if type(cells) is not int or cells <= 0:
        raise ValueError("The solve summary has no valid mesh cell count.")
    integrity = ("Source files match the SHA-256 digests recorded by the solve." if verified
                 else "Some source files have no recorded SHA-256 digest in this solve.")
    loads_panel = (f'<details class="panel"><summary>Pressure forces and moments</summary>{loads}'
                   '<p>Components use the case axes. The force acts along the resultant direction, and the signed '
                   'torque acts about that direction. Both are needed to reproduce the moment at the origin.</p></details>'
                   if loads else "")
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Surface pressures · Windforma</title>
<style>{css}
#licenses pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
.intro h1 {{ overflow-wrap: anywhere; }}
</style></head><body>
<a class="skip-link" href="#case-geometry">Skip to pressure viewer</a>
<header class="masthead"><div class="frame workbar">
<a class="brand" href="{REPOSITORY}"><span aria-hidden="true"></span>Windforma</a>
<nav aria-label="Project"><a href="{REPOSITORY}/blob/v{version}/docs/user-guide.md">User guide</a></nav>
</div></header><main class="frame">
<div class="intro"><div><h1>{title}</h1>
<p>Surface pressures from a steady OpenFOAM v{escape(str(mesh["openfoam_version"]))} solution. Select Minimum Cp or Maximum Cp to locate a face and download its source table.</p>
<p><strong>{escape(status)}</strong> · {integrity}</p></div></div>
<dl class="metrics">
<div><dt>Building height</dt><dd>{job.building.height_m:g}<small> m</small></dd></div>
<div><dt>Wind from</dt><dd>{job.wind.from_deg:g}°</dd></div>
<div><dt>Wind at {job.wind.reference_height_m:g} m</dt><dd>{job.wind.reference_speed_m_s:g}<small> m/s</small></dd></div>
<div><dt>Mesh cells</dt><dd>{cells:,}</dd></div>
</dl>
{render_shape_preview(None, pressure=True)}
<p>Minimum and maximum Cp compare faces at one wind direction in a steady solution. Coordinates use east (+X), north (+Y) and up (+Z).</p>
{inflow_details(job)}
{loads_panel}
<details id="licenses"><summary>Windforma {version} · License and notices</summary><pre>{escape(notices)}</pre></details>
</main><script type="application/json" id="pressure-report-data">{data}</script>
<script>{script}</script></body></html>
'''
