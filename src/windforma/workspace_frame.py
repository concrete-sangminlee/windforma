"""Collect a frame model, run OpenSees outside the server process and present the saved analysis."""

from errno import EEXIST, ENOTEMPTY
from hashlib import sha256
from html import escape
import json
from math import hypot, isfinite
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from .frame_analysis import MAX_LINES, element_count, read_frame_model
from . import building_checks, workspace_bar_layout, workspace_beam_design, workspace_column_design, workspace_joint_design, workspace_snow
from .workspace_combinations import check_item, facts_row
from .workspace_wind_combinations import COMBINATION_FILE, FILE_LABEL, combinations_section, present
from .workspace_shell import icon, report_actions, report_sheet
from .workspace_static import static_url


STORE = "frame-analyses"
RECORD = "frame-response.json"
MODEL = "frame-model.json"
LOADS = "story-loads.csv"
SCHEDULE = "node-schedule.csv"
HISTORY = "frame-history.csv"
MEMBERS = "frame-members.csv"
INPUT_HASHES = {MODEL: "model", LOADS: "structural_csv", SCHEDULE: "schedule_csv"}
WORKSPACE_ELEMENTS = 1500
WORKSPACE_STEPS = 4000
TIME_LIMIT_S = 420
GEOMETRY = (
    ("lines_x", "Column lines along X (m)", "", "text"),
    ("lines_y", "Column lines along Y (m)", "", "text"),
)
SECTIONS = (
    ("young", "Young’s modulus (GPa)", "30", "number"),
    ("poisson", "Poisson ratio", "0.2", "number"),
    ("column_x", "Column width along X (m)", "0.7", "number"),
    ("column_y", "Column depth along Y (m)", "0.7", "number"),
    ("beam_width", "Beam width (m)", "0.4", "number"),
    ("beam_depth", "Beam depth (m)", "0.7", "number"),
)
DYNAMICS = (
    ("damping", "First-mode damping (%)", "2", "number"),
    ("ramp", "Time to full load (s)", "1.5", "number"),
    ("duration", "Record duration (s)", "6", "number"),
    ("steps", "Time steps", "1200", "number"),
    ("modes", "Modes to report", "6", "number"),
    ("drift_limit", "Drift limit (%, optional)", "", "number"),
)
COMBINATION = (
    ("live_load", "Live load of the floors (kN/m², optional)", "", "number"),
    ("roof_live_load", "Roof live load (kN/m²)", "", "number"),
    ("wind_multiplier", "Design wind load ÷ CFD load", "", "number"),
)
LOADS_FIELDS = tuple(row[0] for row in COMBINATION)
OPTIONAL = ("drift_limit", *LOADS_FIELDS, *workspace_beam_design.NAMES, *workspace_column_design.NAMES)
CHECKS = (
    ("support_equilibrium", "Support equilibrium", "Reactions balance every applied story load."),
    ("story_shear_equilibrium", "Story shear equilibrium", "Column shears in each story equal the loads above it."),
    ("diaphragm_kinematics", "Rigid floor kinematics", "Every joint follows its floor translation and rotation."),
    ("flexibility_reciprocity", "Flexibility reciprocity", "Unit-load deflections form a symmetric matrix."),
    ("modal_frequencies", "Modal frequencies", "OpenSees frequencies match the condensed reference model."),
    ("displacement_time_history", "Displacement history", "Newmark displacements match the closed-form modal response."),
    ("drift_time_history", "Edge drift history", "Edge drifts match the closed-form modal response."),
)
TRANSFER_CHECKS = (
    ("all_story_components", "Story load import", "Each imported story force and couple matches the pressure field."),
    ("pressure_integration", "Pressure integration", "Surface pressures integrate to the story loads."),
    ("support_equilibrium", "Imported support reactions", "The imported loads balance at the supports."),
    ("openfoam_pressure_resultant", "OpenFOAM resultant", "Story loads sum to the OpenFOAM pressure force."),
)


def frame_url(name, key=None, **options):
    query = {"name": name}
    if key is not None:
        query["result"] = key
    return "/frame-analysis?" + urlencode({**query, **options})


def setup_form(name, key, token, stories, values=None, error="", *, embedded=False):
    values = values or {}

    def field(key_name, label, default, kind):
        attributes = 'type="text" inputmode="decimal" placeholder="-9, -3, 3"' if kind == "text" else 'type="number" step="any"'
        if key_name in ("steps", "modes"):
            attributes = 'type="number" step="1" min="1"'
        if key_name in workspace_column_design.NAMES:
            attributes = 'type="number" step="1" min="2" max="12"'
        required = "" if key_name in OPTIONAL else " required"
        if key_name in LOADS_FIELDS or key_name in workspace_beam_design.NAMES:
            attributes += ' min="0"'
        return (f'<label>{escape(label)}<input name="{key_name}" {attributes}{required} '
                f'value="{escape(values.get(key_name, default))}"></label>')

    note = f'<p class="form-error" role="alert">{escape(error)}</p>' if error else ""
    parking, roof_used = (" checked" if values.get(key) == "yes" else "" for key in ("parking_or_assembly", "roof_in_use"))
    masses = "".join(field(f"mass_{i}", f'{row["id"]} · {row["node_xyz_m"][2]:g} m · mass (t)', "", "number")
                     for i, row in enumerate(stories))
    shell = 'class="setup"' if embedded else 'class="panel setup"'
    heading = "" if embedded else "<h2>OpenSees frame analysis</h2>"
    return f'''<form method="post" action="/frame-analysis" {shell} id="frame-setup">
    {heading}
    <p>Describe a regular moment frame. Each story node becomes a rigid floor; columns stand at every crossing of the
    column lines and beams join neighbouring columns at each floor. All loads rise together to full strength, then hold.</p>
    {note}<input type="hidden" name="name" value="{escape(name)}"><input type="hidden" name="key" value="{escape(key)}">
    <input type="hidden" name="token" value="{escape(token)}">
    <fieldset><legend>Column lines</legend><div class="setup-fields">{"".join(field(*f) for f in GEOMETRY)}</div>
      <p class="path">Enter at least two positions per direction in case coordinates, separated by commas.</p></fieldset>
    <fieldset><legend>Material and sections</legend><div class="setup-fields">{"".join(field(*f) for f in SECTIONS)}</div></fieldset>
    <fieldset><legend>Damping and load history</legend><div class="setup-fields">{"".join(field(*f) for f in DYNAMICS)}</div></fieldset>
    <fieldset><legend>Floor masses</legend>
      <label class="fill-all">Same mass on every floor (t)<input type="number" step="any" min="0" data-fill-all="mass_"></label>
      <div class="setup-fields">{masses}</div></fieldset>
    <fieldset><legend>Load combinations with gravity (optional)</legend>
      <p class="path">A column or a beam is designed for the wind together with the weight it carries. Enter the live
      load of the floors and the multiplier of the wind loads, and Windforma puts the floor weight and the live loads
      on the beams, solves the frame and combines the member forces with the wind by the strength design combinations
      of KDS 41 12 00, 1.7.1. The CFD story loads are mean loads at the reference speed of the case. The design wind
      load W is those loads times the multiplier: enter the gust effect factor of your wind load calculation, times
      (design wind speed ÷ reference speed of the case)² when the two speeds differ. Take the live load of your use
      from the design load code. Leave both empty to skip.</p>
      <div class="setup-fields">{"".join(field(*f) for f in COMBINATION)}
        <label class="check-row"><input type="checkbox" name="parking_or_assembly" value="yes"{parking}>Parking or
          public assembly</label>
        <label class="check-row"><input type="checkbox" name="roof_in_use" value="yes"{roof_used}>The roof is used: garden,
          terrace, walkway, assembly or helipad. For assembly also tick the box above</label></div>
      {workspace_snow.fields(values)}</fieldset>
    <fieldset><legend>Beam and column reinforcement (optional)</legend>
      <p class="path">For a reinforced concrete frame Windforma can size the steel of every beam for the load
      combinations above, by KDS 14 20 20 and KDS 14 20 22: the main bars at the top and the bottom, and the
      stirrups. Enter the strengths from your drawings or your specification, and how far the centre of the main bars
      lies inside the concrete face: the cover, plus the stirrup, plus half a main bar. Needs the load combinations
      above. Leave all four empty to skip. To size the columns as well, enter how many main bars stand along each face
      of a column, for example 4 for twelve bars in all. Windforma then places real bars; you can choose their sizes.</p>
      <div class="setup-fields">{"".join(field(*f) for f in (*workspace_beam_design.FIELDS, *workspace_column_design.FIELDS))}{workspace_bar_layout.fields(values)}</div></fieldset>
    <button class="primary" type="submit">Run frame analysis</button>
    <p class="path">Requires the structural extra. Results and replay inputs are saved with the case.</p></form>'''


def positions(text):
    parts = [part for part in re.split(r"[,\s;]+", text.strip()) if part]
    if not 2 <= len(parts) <= MAX_LINES:
        raise ValueError(f"Enter between 2 and {MAX_LINES} column line positions in each direction.")
    return [float(part) for part in parts]


def model_bytes(values, stories):
    try:
        model = {
            "schema_version": 1,
            "column_lines_x_m": positions(values["lines_x"]), "column_lines_y_m": positions(values["lines_y"]),
            "youngs_modulus_pa": float(values["young"]) * 1e9, "poisson_ratio": float(values["poisson"]),
            "column_width_x_m": float(values["column_x"]), "column_depth_y_m": float(values["column_y"]),
            "beam_width_m": float(values["beam_width"]), "beam_depth_m": float(values["beam_depth"]),
            "mass_kg_by_story": {row["id"]: float(values[f"mass_{i}"]) * 1000 for i, row in enumerate(stories)},
            "first_mode_damping_ratio": float(values["damping"]) / 100, "ramp_s": float(values["ramp"]),
            "duration_s": float(values["duration"]), "time_steps": int(values["steps"]), "modes": int(values["modes"]),
        }
    except (KeyError, OverflowError) as error:
        raise ValueError("Complete every frame input and floor mass.") from error
    except ValueError as error:
        if "column line positions" in str(error):
            raise
        raise ValueError("Enter a number for each frame input and floor mass, and whole numbers of steps and modes.") from error
    raw = (json.dumps(model, indent=2) + "\n").encode()
    read_frame_model(raw, [row["id"] for row in stories])
    elements = element_count(len(model["column_lines_x_m"]), len(model["column_lines_y_m"]), len(stories))
    if elements > WORKSPACE_ELEMENTS or model["time_steps"] > WORKSPACE_STEPS:
        raise ValueError(f"The workspace runs frames up to {WORKSPACE_ELEMENTS:,} members and {WORKSPACE_STEPS:,} time steps. "
                         "Use the analyze-frame command for larger models.")
    return raw


def drift_limit(values):
    text = values.get("drift_limit", "").strip()
    if not text:
        return None
    try:
        limit = float(text)
    except ValueError as error:
        raise ValueError("Enter the drift limit as a percentage, or leave it empty.") from error
    if not 0 < limit <= 100:
        raise ValueError("The drift limit must be above 0 % and at most 100 %.")
    return text


def loads_number(values, key, label):
    try:
        value = float(values[key])
    except ValueError as error:
        raise ValueError(f"The {label} must be a number, in kN/m².") from error
    if not isfinite(value) or value < 0:
        raise ValueError(f"The {label} must be zero or more, in kN/m².")
    return value


def combination_options(values):
    live, roof, wind = (values.get(key, "").strip() for key in LOADS_FIELDS)
    snow = workspace_snow.options(values, bool(live))
    if not live and not wind:
        if roof or values.get("parking_or_assembly") or values.get("roof_in_use"):
            raise ValueError("Enter the live load of the floors and the multiplier of the wind loads to combine the member "
                             "forces with gravity, or clear the roof live load and the boxes beside it.")
        return []
    if not live or not wind:
        raise ValueError("Load combinations need both the live load of the floors and the multiplier of the wind loads. "
                         "Enter both, or clear both.")
    options = ["--live-load", str(loads_number(values, "live_load", "live load"))]
    if roof:
        options += ["--roof-live-load", str(loads_number(values, "roof_live_load", "roof live load"))]
    try:
        multiplier = float(wind)
    except ValueError as error:
        raise ValueError("The multiplier of the wind loads must be a number.") from error
    if not isfinite(multiplier) or multiplier <= 0:
        raise ValueError("The multiplier of the wind loads must be above zero.")
    options += ["--wind-load-multiplier", str(multiplier)]
    if values.get("roof_in_use") == "yes":
        if not roof:
            raise ValueError("Enter the load of people on the roof: 3 kN/m² for a walkway and 5 kN/m² for a garden or assembly "
                             "(KDS 41 12 00, Table 3.2-1).")
        options.append("--roof-in-use")
    return options + (["--parking-or-assembly"] if values.get("parking_or_assembly") == "yes" else []) + snow


def analysis_options(values):
    combined = combination_options(values)
    beams = workspace_beam_design.options(values, bool(combined))
    columns = workspace_column_design.options(values, beams)
    return combined + beams + columns + workspace_bar_layout.options(values, beams, columns)


def saved_root(case):
    root = case / STORE
    if root.is_symlink():
        raise ValueError("The frame analysis folder must be inside the project case.")
    return root


def saved_folder(case, key):
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Unknown frame analysis.")
    root = saved_root(case)
    path = next((entry for entry in root.iterdir() if entry.name == key), None) if root.is_dir() else None
    if path is None or path.is_symlink() or not path.is_dir():
        raise FileNotFoundError("This saved frame analysis is unavailable.")
    return path


def read_saved_file(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError("A saved frame analysis file is missing.")
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("A saved frame analysis file differs from its verification fingerprint.")
    return data


def run_frame_analysis(case, loads, schedule, model, source_digest, limit=None, options=()):
    root = saved_root(case)
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=".calculating-") as directory:
        staging = Path(directory)
        for filename, raw in ((MODEL, model), (LOADS, loads), (SCHEDULE, schedule)):
            (staging / filename).write_bytes(raw)
        command = [sys.executable, "-m", "windforma", "analyze-frame", "--case", str(case.resolve()),
                   "--loads", str(staging / LOADS), "--schedule", str(staging / SCHEDULE), "--model", str(staging / MODEL)]
        if limit is not None:
            command += ["--drift-limit-pct", limit]
        command += options
        try:
            process = subprocess.run(command, capture_output=True, timeout=TIME_LIMIT_S)
        except subprocess.TimeoutExpired as error:
            raise ValueError("OpenSees did not finish in time. Use fewer members or time steps, or the analyze-frame command.") from error
        if process.returncode not in (0, 2):
            details = process.stderr.decode(errors="replace").splitlines()
            raise ValueError(next((line.removeprefix("windforma: ") for line in details if line.startswith("windforma: ")),
                                  "OpenSees could not complete the frame analysis."))
        report = json.loads(process.stdout)
        if report["sha256"]["source_summary"] != source_digest:
            raise ValueError("The pressure case has changed. Calculate the story loads again.")
        key = sha256(process.stdout).hexdigest()
        (staging / RECORD).write_bytes(process.stdout)
        try:
            staging.rename(root / key)
        except OSError as error:
            if error.errno not in (EEXIST, ENOTEMPTY):
                raise
            existing = saved_folder(case, key)
            read_saved_file(existing / RECORD, key)
            for filename, digest_name in INPUT_HASHES.items():
                read_saved_file(existing / filename, report["sha256"][digest_name])
    return key


def saved_frames(case):
    root = saved_root(case)
    if not root.is_dir():
        return []
    rows = []
    for entry in root.iterdir():
        if not re.fullmatch(r"[0-9a-f]{64}", entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        path = entry / MODEL
        if path.is_symlink() or not path.is_file():
            continue
        try:
            model = json.loads(path.read_bytes())
            bays = f'{len(model["column_lines_x_m"]) - 1} × {len(model["column_lines_y_m"]) - 1} bays'
            label = (f'{bays} · columns {model["column_width_x_m"]:g} × {model["column_depth_y_m"]:g} m · '
                     f'{model["youngs_modulus_pa"] / 1e9:g} GPa · {entry.name[:10]}')
            rows.append((entry.stat().st_mtime_ns, entry.name, label))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return [(key, label) for _, key, label in sorted(rows, reverse=True)]


def saved_links(case, name):
    frames = saved_frames(case)
    if not frames:
        return ""
    rows = "".join(f'<li><a href="{escape(frame_url(name, key))}">{icon("frame", 16)}{escape(label)}</a></li>'
                   for key, label in frames)
    return (f'<section class="diagnostics" aria-labelledby="saved-frames"><h2 id="saved-frames">Saved frame analyses</h2>'
            f'<ul class="link-list">{rows}</ul></section>')


def bar(percent):
    width = max(0., min(100., percent))
    return (f'<svg class="bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
            f'<rect class="bar-track" width="100" height="6" rx="3"/><rect class="bar-fill" width="{width:.2f}" height="6" rx="3"/></svg>')


def peak(levels, quantity):
    best = None
    for level in levels:
        for axis in ("x", "y"):
            value = level[quantity][axis]["signed"]
            if best is None or abs(value) > abs(best[0]):
                best = (value, level["id"], axis.upper())
    return best


def metric_tiles(report):
    levels = report["levels"]
    roof = levels[-1]
    roof_value, roof_axis = max(((roof["peak_displacement_m"][axis]["signed"], axis.upper()) for axis in ("x", "y")),
                                key=lambda item: abs(item[0]))
    drift, story, axis = peak(levels, "peak_drift_ratio")
    mode = report["modes"][0]
    tiles = (
        ("Base shear", f'{report["base_shear_n"] / 1000:,.1f}', "kN", "sum of story loads"),
        ("Overturning moment", f'{report["overturning_moment_nm"] / 1e6:,.2f}', "MN·m", "about the base"),
        ("Peak roof displacement", f"{roof_value * 1000:+,.2f}", "mm", f"{roof_axis} direction"),
        ("Peak story drift", f"{drift * 100:+.4f}", "%", f"{escape(story)} · {axis} direction"),
        ("First mode", f'{mode["period_s"]:.3f}', "s", f'{mode["frequency_hz"]:.3f} Hz'),
        ("Dynamic amplification", f'{report["roof_dynamic_amplification"]:.3f}', "", "roof peak ÷ static"),
    )
    return '<dl class="metrics">' + "".join(
        f'<div><dt>{label}</dt><dd>{value}<small>{unit}</small><span class="metric-note">{note}</span></dd></div>'
        for label, value, unit, note in tiles) + "</dl>"


def story_table(report):
    check = report.get("drift_check")
    usage = {}
    if check:
        for row in check["intervals"]:
            usage[row["id"]] = max(usage.get(row["id"], 0.), row["utilization_pct"])
    rows = []
    for level in reversed(report["levels"]):
        shear = level["story_shear_xy_n"]
        cells = [
            f'{level["z_m"]:g}', f"{shear[0] / 1000:,.1f}", f"{shear[1] / 1000:,.1f}",
            f'{level["static"]["ux_m"] * 1000:+.3f}', f'{level["static"]["uy_m"] * 1000:+.3f}',
            f'{level["peak_displacement_m"]["x"]["signed"] * 1000:+.3f}', f'{level["peak_displacement_m"]["y"]["signed"] * 1000:+.3f}',
            f'{level["peak_drift_ratio"]["x"]["signed"] * 100:+.4f}', f'{level["peak_drift_ratio"]["y"]["signed"] * 100:+.4f}',
        ]
        extra = ""
        if check:
            percent = usage.get(level["id"], 0.)
            extra = f'<td><span class="utilization">{bar(percent)}<span>{percent:.1f} %</span></span></td>'
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + extra + "</tr>")
    limit_head = '<th scope="col">Share of drift limit</th>' if check else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Story response values" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Top height (m)</th><th scope="col">Shear X (kN)</th>
        <th scope="col">Shear Y (kN)</th><th scope="col">Static X (mm)</th><th scope="col">Static Y (mm)</th>
        <th scope="col">Peak X (mm)</th><th scope="col">Peak Y (mm)</th><th scope="col">Peak drift X (%)</th>
        <th scope="col">Peak drift Y (%)</th>{limit_head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def mode_table(report):
    names = {"x": "Sway X", "y": "Sway Y", "torsion": "Torsion"}
    rows = []
    for mode in report["modes"]:
        share = mode["effective_mass_ratio"]
        rows.append(
            f'<tr><th scope="row">{mode["mode"]}</th><td>{mode["period_s"]:.4f}</td><td>{mode["frequency_hz"]:.4f}</td>'
            f'<td>{names.get(mode["direction"], escape(str(mode["direction"])))}</td>'
            + "".join(f'<td><span class="utilization">{bar(share[key] * 100)}<span>{share[key] * 100:.1f} %</span></span></td>'
                      for key in ("x", "y", "rz"))
            + f'<td class="screen-only"><button type="button" class="secondary" data-show-mode="{mode["mode"]}">Animate</button></td></tr>')
    return f'''<div class="panel table-scroll" role="region" aria-label="Vibration mode values" tabindex="0"><table>
      <thead><tr><th scope="col">Mode</th><th scope="col">Period (s)</th><th scope="col">Frequency (Hz)</th>
        <th scope="col">Dominant motion</th><th scope="col">Mass share X</th><th scope="col">Mass share Y</th>
        <th scope="col">Inertia share torsion</th><th scope="col" class="screen-only"><span class="visually-hidden">3D view</span></th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def trace_error(group):
    return max((item["max_absolute_error"] for item in group.values()), default=0.)


def check_grid(report):
    errors = report["errors"]
    notes = {
        "diaphragm_kinematics": f'relative error {errors["diaphragm_kinematics_relative"]:.1e}',
        "flexibility_reciprocity": f'relative error {errors["flexibility_reciprocity_relative"]:.1e}',
        "modal_frequencies": f'relative error {errors["modal_frequency_relative"]:.1e}',
        "displacement_time_history": f'largest difference {trace_error(errors["displacement_traces"]):.1e}',
        "drift_time_history": f'largest difference {trace_error(errors["edge_drift_traces"]):.1e}',
    }
    items = []
    for source, checks in ((report["checks"], CHECKS), (report["pressure_transfer_checks"], TRANSFER_CHECKS)):
        for key, label, text in checks:
            passed = bool(source.get(key))
            note = notes.get(key, "") if source is report["checks"] else ""
            detail = f"{text} {note[0].upper() + note[1:]}." if note else text
            items.append(f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
                         f'<strong>{label} · {"passed" if passed else "review"}</strong><span>{detail}</span></li>')
        for extra in (check_item(report), workspace_beam_design.check_item(report),
                      workspace_column_design.check_item(report),
                      workspace_joint_design.check_item(report), workspace_bar_layout.check_item(report), workspace_bar_layout.cutoff_item(report)) if source is report["checks"] else ():
            if extra is None:
                continue
            key, label, detail = extra
            passed = bool(source[key])
            items.append(f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
                         f'<strong>{label} · {"passed" if passed else "review"}</strong><span>{detail}</span></li>')
    return f'<ul class="check-grid">{"".join(items)}</ul>'


def member_table(report):
    columns, beams = report["members"]["columns"], report["members"]["beams"]
    rows = []
    for level in reversed(report["levels"]):
        own = [c for c in columns if c["story"] == level["id"]]
        level_beams = [b for b in beams if b["level"] == level["id"]]
        if not own:
            continue
        axial = max(own, key=lambda c: abs(c["axial_n"]))
        shear = max(own, key=lambda c: hypot(c["shear_x_n"], c["shear_y_n"]))
        moment = max((abs(value), c) for c in own for value in (*c["moment_bottom_xy_nm"], *c["moment_top_xy_nm"]))
        beam = max(((max(abs(b["moment_start_nm"]), abs(b["moment_end_nm"])), b) for b in level_beams), default=None,
                   key=lambda item: item[0])
        where = lambda c: f'{c["x_m"]:g}, {c["y_m"]:g}'
        beam_cells = (f'<td>{beam[0] / 1000:,.1f}</td><td>{beam[1]["direction"].upper()} · {beam[1]["start_xy_m"][0]:g}, '
                      f'{beam[1]["start_xy_m"][1]:g}</td>' if beam else "<td>–</td><td>–</td>")
        rows.append(
            f'<tr><th scope="row">{escape(level["id"])}</th><td>{axial["axial_n"] / 1000:+,.1f}</td><td>{where(axial)}</td>'
            f'<td>{hypot(shear["shear_x_n"], shear["shear_y_n"]) / 1000:,.1f}</td><td>{where(shear)}</td>'
            f'<td>{moment[0] / 1000:,.1f}</td><td>{where(moment[1])}</td>{beam_cells}</tr>')
    return f'''<div class="panel table-scroll" role="region" aria-label="Governing member forces by story" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Column axial (kN)</th><th scope="col">at X, Y (m)</th>
        <th scope="col">Column shear (kN)</th><th scope="col">at X, Y (m)</th><th scope="col">Column moment (kN·m)</th>
        <th scope="col">at X, Y (m)</th><th scope="col">Beam moment (kN·m)</th><th scope="col">Beam from X, Y (m)</th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def model_facts(report):
    model, frame = report["model"], report["frame"]
    column, beam = frame["sections"]["column"], frame["sections"]["beam"]
    mass = sum(model["mass_kg_by_story"].values()) / 1000
    facts = (
        ("Frame", f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories'),
        ("Members", f'{frame["column_count"]} columns · {frame["beam_count"]} beams'),
        ("Plan between outer lines", f'{frame["plan_m"][0]:g} × {frame["plan_m"][1]:g} m'),
        ("Columns", f'{model["column_width_x_m"]:g} × {model["column_depth_y_m"]:g} m · A {column["area_m2"]:.4g} m²'),
        ("Beams", f'{model["beam_width_m"]:g} × {model["beam_depth_m"]:g} m · A {beam["area_m2"]:.4g} m²'),
        ("Young’s modulus", f'{model["youngs_modulus_pa"] / 1e9:g} GPa · ν {model["poisson_ratio"]:g}'),
        ("Total floor mass", f"{mass:,.0f} t"),
        ("Damping", f'{model["first_mode_damping_ratio"] * 100:g} % of critical in the first mode'),
        ("Load history", f'{model["ramp_s"]:g} s ramp · {model["duration_s"]:g} s record · {report["time_step_s"]:g} s step'),
        ("Solvers", f'OpenSees {escape(str(report["opensees_version"]))} · OpenFOAM build {escape(str(report["openfoam_build"]))}'),
        *(row for row in (facts_row(report), workspace_beam_design.facts_row(report), workspace_column_design.facts_row(report),
                         workspace_joint_design.facts_row(report), workspace_bar_layout.facts_row(report)) if row),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def drift_banner(report):
    check = report.get("drift_check")
    if not check:
        return ""
    row = check["intervals"][check["governing_index"]]
    exceeded = check["exceeded_count"]
    state = "exceeded" if exceeded else "within"
    multiplier = report.get("load_combinations", {}).get("wind_load_multiplier")
    note = ""
    if multiplier is not None:
        raised = row["utilization_pct"] * multiplier
        state = "exceeded" if exceeded else "within" if raised <= 100 else "review"
        note = (f' This is the sway under the CFD loads as they are, with uncracked sections. The members below are designed for {multiplier:g} times '
                f'those loads; under them the sway would be {raised:.1f} % of the limit.')
    text = (f'{exceeded} story direction{"s" if exceeded != 1 else ""} above the limit' if exceeded
            else "Every story is within the limit" if state == "within" else "Within the limit under the CFD loads only")
    return (f'<p class="drift-summary"><span class="status {state}">{text}</span> Drift limit {check["limit_pct"]:g} % · governing '
            f'{escape(row["id"])} {row["axis"].upper()} at {row["utilization_pct"]:.1f} % of the limit '
            f'({row["signed_peak_pct"]:+.4f} % at {row["time_s"]:g} s).{note}</p>')


def building_notice(report):
    from .workspace_seismic_design import condition_text

    open_rows = [row for row in building_checks.conditions(report.get("building_checks", {})) if not row["met"]]
    texts = [condition_text(row, {}) for row in open_rows]
    return "".join(f'<p class="notice" role="status"><strong>{label}.</strong> {text}</p>' for label, text in texts)


def frame_stage(data_url, displays, charts=("drift", "roof")):
    side = "".join(f'<div class="chart-card" data-chart="{name}"></div>' for name in charts)
    return f'''<div class="frame-layout" data-frame="{escape(data_url)}">
      <section class="frame-stage" data-frame-stage aria-labelledby="frame-view-heading">
        <h2 id="frame-view-heading" class="visually-hidden">3D frame response</h2>
        <div class="frame-controls">
          <label for="frame-display">Show</label>
          <select id="frame-display" data-display>{displays}</select>
          <label for="frame-scale">Scale</label>
          <input id="frame-scale" type="range" min="0.25" max="3" step="0.05" value="1" data-scale>
          <output for="frame-scale" data-scale-output></output>
        </div>
        <div class="frame-canvas">
          <div class="viewport-host frame-triad-space" data-viewport></div>
          <div class="studio-toolbar">
            <div class="tool-group" role="group" aria-label="Camera view">
              <button type="button" class="tool-button" data-view="iso" aria-pressed="true">3D</button>
              <button type="button" class="tool-button" data-view="south" aria-pressed="false">South</button>
              <button type="button" class="tool-button" data-view="east" aria-pressed="false">East</button>
              <button type="button" class="tool-button" data-view="top" aria-pressed="false">Plan</button>
              <button type="button" class="tool-button" data-action="fit" aria-label="Fit the frame to the view"
                title="Fit to view (F)">{icon("fit", 16)}</button>
            </div>
          </div>
          <div class="transport" data-transport>
            <button type="button" class="icon-button" data-play aria-pressed="false" aria-label="Play">
              <span data-icon-play>{icon("play", 16)}</span><span data-icon-pause hidden>{icon("pause", 16)}</span></button>
            <span class="transport-history" data-history-controls>
              <label class="visually-hidden" for="frame-time">Time</label>
              <input id="frame-time" type="range" min="0" max="1" step="1" value="0" data-time>
              <output for="frame-time" data-time-output>0 s</output>
              <label class="visually-hidden" for="frame-speed">Playback speed</label>
              <select id="frame-speed" data-speed><option value="0.25">0.25×</option><option value="0.5">0.5×</option>
                <option value="1" selected>1×</option><option value="2">2×</option></select>
            </span>
            <span class="transport-status" data-frame-status role="status">Loading frame…</span>
          </div>
          <noscript><p class="viewport-fallback">The 3D view requires JavaScript. Tables and downloads remain available.</p></noscript>
        </div>
        <p class="stage-caption" data-frame-caption></p>
      </section>
      <div class="frame-side">{side}</div>
    </div>'''


def engines(report):
    solvers = (f'OpenSees {report["opensees_version"]}',)
    return solvers + ((f'OpenFOAM build {report["openfoam_build"]}',) if "openfoam_build" in report else ())


def render_frame(report, *, heading, context, back, data_url, downloads, digest, source_changed=False):
    verified = report["verified"]
    badge = (f'<span class="status {"passed" if verified else "review"}">'
             f'{"All verification checks passed" if verified else "Review verification checks"}</span>')
    links = "".join(f'<li><a href="{escape(url)}">{label} <span>{kind}</span></a></li>' for label, url, kind in downloads)
    stale = ('<p class="notice" role="status">The pressure case has changed since this analysis was saved. '
             'Calculate the story loads again before relying on it.</p>') if source_changed else ""
    back_label, back_url = back
    gravity = ("Gravity load enters only the load combinations above;" if present(report) else "Gravity load,")
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back_url)}">← {escape(back_label)}</a></nav>
    <div class="page-head"><div><p class="eyebrow">OpenSees frame analysis</p><h1>{escape(heading)}</h1>
      <p>{escape(context)}</p></div>{report_actions(badge)}</div>
    {report_sheet("OpenSees frame analysis", engines(report), RECORD, digest)}
    {stale}
    {metric_tiles(report)}
    {drift_banner(report)}
    {building_notice(report)}
    {frame_stage(data_url, '<option value="history">Time history</option><option value="static">Static deflection</option>')}
    <section class="diagnostics" aria-labelledby="stories-heading"><h2 id="stories-heading">Story response</h2>
      <p>Story shear is the sum of the applied loads above each story. Displacements are at the floor mass centre;
      drift is the largest value at any plan edge, so floor rotation is included.</p>{story_table(report)}</section>
    <section class="diagnostics" aria-labelledby="modes-heading"><h2 id="modes-heading">Vibration modes</h2>{mode_table(report)}</section>
    <section class="diagnostics" aria-labelledby="members-heading"><h2 id="members-heading">Governing member forces</h2>
      <p>Largest static end forces in each story under the full wind load. The member CSV lists every column and beam.</p>
      {member_table(report)}</section>
    {combinations_section(report)}
    {workspace_beam_design.design_section(report)}
    {workspace_column_design.design_section(report)}
    {workspace_joint_design.design_section(report)}
    {workspace_bar_layout.design_section(report)}
    <section class="diagnostics" aria-labelledby="checks-heading"><h2 id="checks-heading">Verification</h2>
      <p>Each analysis repeats these independent checks before its results are shown.</p>{check_grid(report)}</section>
    <section class="diagnostics" aria-labelledby="model-heading"><h2 id="model-heading">Model and assumptions</h2>
      <div class="panel padded">{model_facts(report)}
      <p class="assumptions">Linear elastic members with rigid floor diaphragms and fixed column bases. {gravity}
      second-order (P-Δ) effects, cracking and foundation flexibility are not modeled. The mean CFD story loads are
      applied as one ramp and held; this shows how the frame responds to that load pattern and is not a gust or
      resonant wind-load assessment.</p></div></section>
    <section class="exports" aria-labelledby="frame-files"><h2 id="frame-files">Analysis files</h2><ul>{links}</ul></section>
    <script src="{static_url("viewport.js")}" defer></script><script src="{static_url("charts.js")}" defer></script>
    <script src="{static_url("frame-view.js")}" defer></script>'''
