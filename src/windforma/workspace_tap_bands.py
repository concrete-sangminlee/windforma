"""Show pressure-tap discrepancies across the height and width of a facade."""

from html import escape
from math import isfinite

from .facade_stl_benchmark import INLET_CP_DEFINITION
from .stl_observations import CP_DEFINITION


TITLE = "Pressure tap validation"
ORDER = ("north", "south", "east", "west")


def number(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("The report contains an invalid tap statistic.")
    return value


def stat_table(title, position_heading, slices, position) -> str:
    rows = "".join(
        f'<tr><th scope="row">{position(group)}</th><td>{number(group["count"]):g}</td>'
        f'<td>{number(group["mean_observed_cp"]):+.3f}</td><td>{number(group["mean_modeled_cp"]):+.3f}</td>'
        f'<td>{number(group["bias_cp"]):+.3f}</td><td>{number(group["rmse_cp"]):.3f}</td></tr>'
        for group in slices
    )
    return f'''
      <div class="panel table-scroll" role="region" aria-label="{title}" tabindex="0">
        <table>
          <thead><tr><th scope="col">{position_heading}</th><th scope="col">Taps</th>
            <th scope="col">Observed Cp</th><th scope="col">Modeled Cp</th><th scope="col">Mean ΔCp</th>
            <th scope="col">RMSE</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>'''


def render_tap_bands(models: list[dict], query: dict, *, file_based=False) -> str:
    indices = query.get("run", ["0"])
    if len(indices) != 1 or indices[0] not in {str(i) for i in range(len(models))}:
        raise ValueError("Choose a valid pressure-tap run.")
    selected = int(indices[0])
    record = models[selected]
    data = record["report"]
    if data["kind"] != "rotated_stl_tap_band_benchmark" or data["schema_version"] != 1:
        raise ValueError("Use a report from benchmark-stl-tap-bands.")
    faces = data["facades"]
    available = [wall for wall in ORDER if wall in faces]
    walls = query.get("wall", available[:1])
    if len(walls) != 1 or walls[0] not in ORDER or walls[0] not in faces:
        raise ValueError("Choose a facade present in the pressure-tap report.")
    wall = walls[0]
    face = faces[wall]
    options = "".join(
        f'<option value="{index}"{" selected" if index == selected else ""}>{escape(model["name"])}</option>'
        for index, model in enumerate(models)
    )
    wall_options = "".join(
        f'<option value="{name}"{" selected" if name == wall else ""}>{name.title()}</option>'
        for name in ORDER if name in faces
    )
    overall = data["metrics_equal_tap_weight"]
    reference = data["pressure_reference"]
    if reference not in (INLET_CP_DEFINITION, CP_DEFINITION):
        raise ValueError("The report must identify its pressure reference.")
    ref = "Inlet pressure at the tap height" if reference == INLET_CP_DEFINITION else "Outlet gauge pressure"
    source = '<input type="hidden" name="source" value="local">' if file_based else ""
    local = ('<a class="secondary" href="/tap-validation">Open TPU example</a>' if file_based else
             '<a class="secondary" href="/tap-validation?source=local">Open workspace report</a>')
    span = ("west to east" if wall in ("north", "south") else "south to north")
    height_table = stat_table("Pressure taps by elevation", "Elevation (m)", face["bands"],
                              lambda b: f'{number(b["z_min_m"]):g}–{number(b["z_max_m"]):g}')
    span_table = stat_table("Pressure taps by horizontal span", "Span", face.get("span_strips", []),
                            lambda b: f'{number(b["start_percent"]):g}–{number(b["end_percent"]):g}%')
    status = {"screening_checks_passed": "Passed", "review_required": "Review"}.get(data["screening_status"], "Unavailable")
    return f'''
      <nav class="case-nav" aria-label="Tap validation navigation"><a href="/validation">← Pressure validation</a></nav>
      <div class="intro detail-intro"><div><h1>{TITLE}</h1><p class="path">{ref} · Numerical checks {status}</p></div>
        {local}
      </div>
      <form action="/tap-validation" class="filters" aria-label="Choose a model and facade">
        {source}
        <label>OpenFOAM run <select name="run">{options}</select></label>
        <label>Facade <select name="wall" aria-label="Facade">{wall_options}</select></label>
        <button type="submit">Show facade</button>
      </form>
      <dl class="metrics">
        <div><dt>All taps · RMSE</dt><dd>{number(overall["rmse_cp"]):.3f}<small>Cp</small></dd></div>
        <div><dt>{wall.title()} · RMSE</dt><dd>{number(face["rmse_cp"]):.3f}<small>Cp</small></dd></div>
        <div><dt>{wall.title()} · Mean ΔCp</dt><dd>{number(face["bias_cp"]):+.3f}<small>Cp</small></dd></div>
        <div><dt>Maximum tap offset</dt><dd>{1000 * number(data["max_wall_distance_m"]):.3g}<small>mm</small></dd></div>
      </dl>
      <section class="diagnostics" aria-labelledby="tap-elevation-heading">
        <h2 id="tap-elevation-heading">{wall.title()} facade by elevation</h2>{height_table}
      </section>
      <section class="diagnostics" aria-labelledby="tap-span-heading">
        <h2 id="tap-span-heading">{wall.title()} facade by span</h2>
        <p class="path wind-equation">The span increases from building-frame {span}.</p>{span_table}
      </section>
      <p class="path">Mean ΔCp weights taps equally. The CFD tap mean was {number(face["mean_modeled_cp"]):+.3f} Cp.
        The CFD area-weighted facade mean was {number(face["modeled_area_mean_cp"]):+.3f} Cp.</p>
      <p class="path validation-citation">{escape(data["observation_source"])}</p>'''
