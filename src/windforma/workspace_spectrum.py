"""Collect a building and a design spectrum, run the response spectrum analysis outside the server and present it."""

from html import escape
import json
from urllib.parse import urlencode

from . import workspace_bar_layout, workspace_beam_design, workspace_column_design, workspace_floor_weight, workspace_joint_design
from .accidental_torsion import KEY as TORSION_KEY
from .analysis_progress import spectrum_stages
from .design_spectrum import TARGET_DAMPING
from .member_forces import KEY as MEMBERS_KEY
from .seismic_design import CONCRETE_SYSTEMS, KEY as DESIGN_KEY
from .site_spectrum import SITE_KEY
from .spectrum_analysis import KIND, SIGNIFICANT_MASS_SHARE
from .time_history import GRAVITY_KEY, GRAVITY_M_S2
from .workspace_frame import bar, engines, frame_stage
from .workspace_seismic_design import COMBINATIONS, DESIGN_FILE, cracked_item, design_banner, design_section, kilo, site_label, site_section
from .workspace_shell import icon, report_actions, report_sheet
from .workspace_static import static_url
from .workspace_time_history import (CHECKS, MODEL, design_choice, direction_scales, drift_limit, gravity_choice, gravity_section,
                                     input_hashes, model_bytes, run_analysis, saved_histories, saved_section,
                                     shared_assumptions, spectrum_options, store_root, watched, weight_basis)
from .workspace_combinations import COMBINATION_FILE, check_item, combinations_section, facts_row, present
from .workspace_members import MEMBER_FILE, members_section
from .workspace_torsion import torsion_section


STORE = "response-spectrum-analyses"
RECORD = "response-spectrum.json"
STORIES = "story-response.csv"
MODES = "modal-response.csv"
SOURCE = "spectrum"
SHOWN_MASS_SHARE = 0.0005
MODEL_CHECKS = ("support_equilibrium", "story_shear_equilibrium", "diaphragm_kinematics", "flexibility_reciprocity",
                "modal_frequencies", "p_delta_stiffness")
ERRORS = {"diaphragm_kinematics": "diaphragm_kinematics_relative", "flexibility_reciprocity": "flexibility_reciprocity_relative",
          "modal_frequencies": "modal_frequency_relative", "p_delta_stiffness": "p_delta_relative"}


def spectrum_url(key, **options):
    return "/response-spectrum?" + urlencode({"result": key, **options})


def spectrum_values(values):
    return spectrum_options(values, "A response spectrum analysis needs the design spectrum: choose the seismic zone and the "
                                    "site class, or enter SDS, SD1 and TL, under Design spectrum of the analysis.")


def run_spectrum(workspace, values, progress=""):
    scales = direction_scales(values)
    if not scales:
        raise ValueError("Choose at least one direction: enter a scale factor along X, along Y or both.")
    model = model_bytes({**values, "damping": f"{TARGET_DAMPING * 100:g}"}, scales)
    limit = drift_limit(values)
    design = design_choice(values)
    loads = gravity_choice(values, design)
    beams = workspace_beam_design.options(values, bool(loads), values.get("design_system", ""))
    columns = workspace_column_design.options(values, beams)
    beams += columns + workspace_bar_layout.options(values, beams, columns)
    options = spectrum_values(values) + design + loads + beams + (["--drift-limit-pct", limit] if limit else [])

    def command(staging):
        return ["analyze-response-spectrum", "--model", str(staging / MODEL), *options]

    stages = spectrum_stages(GRAVITY_KEY in json.loads(model), bool(loads), values.get("design_system", "") in CONCRETE_SYSTEMS)
    return spectrum_url(watched(progress, stages, lambda watch: run_analysis(
        store_root(workspace, STORE), {MODEL: model}, command, input_hashes({MODEL: "model"}),
        "OpenSees could not complete the response spectrum analysis.", watch, RECORD)))


def axes(report):
    return tuple(report["directions"])


def weight(report):
    return sum(level["mass_kg"] for level in report["levels"]) * GRAVITY_M_S2


def largest(report, key):
    return max(((direction[key], axis.upper()) for axis, direction in report["directions"].items()), key=lambda item: item[0])


def governing_drift(report):
    return max(((level["drift_ratio"][axis]["value"], level["id"], axis.upper()) for level in report["levels"] for axis in axes(report)),
               key=lambda item: item[0])


def summary_label(report):
    spectrum = report["spectrum"]
    roof, axis = largest(report, "roof_displacement_m")
    state = "verified" if report["verified"] else "review checks"
    gravity = " · P-Δ" if "p_delta" in report else ""
    code = " · KDS design values" if DESIGN_KEY in report else ""
    return (f'{len(report["levels"])} stories · SDS {spectrum["sds_g"]:.4g} g · SD1 {spectrum["sd1_g"]:.4g} g{gravity}{code} · '
            f'roof {roof * 1000:.1f} mm {axis} · {state}')


def saved(workspace):
    return saved_section(saved_histories(workspace, STORE, RECORD, KIND, summary_label), spectrum_url,
                         "Saved response spectrum analyses", "saved-spectra")


def twisted(report, text):
    return text if TORSION_KEY in report else ""


def tiles(report):
    combination = report["combination"]
    roof, roof_axis = largest(report, "roof_displacement_m")
    drift, story, drift_axis = governing_drift(report)
    shear, shear_axis = largest(report, "base_shear_n")
    needed = max(direction["modes_for_code_mass"] for direction in report["directions"].values())
    mode = report["modes"][0]
    cells = (
        ("Roof displacement", f"{roof * 1000:,.1f}", "mm", f"{roof_axis} direction · {roof / report['levels'][-1]['z_m'] * 100:.2f} % of height"),
        ("Story drift", f"{drift * 100:.3f}", "%", f"{escape(story)} · {drift_axis} direction · elastic{twisted(report, ' · with accidental torsion')}"),
        ("Base shear", f"{shear / 1000:,.0f}", "kN", f"{shear_axis} direction · elastic · {shear / weight(report) * 100:.1f} % of weight"),
        ("Modes combined", f'{combination["mode_count"]}', "", f'{combination["rule"].upper()} · all of the floor mass'),
        ("Modes for 90 % of the mass", f"{needed}", "", "the share design codes ask for"),
        ("First mode", f'{mode["period_s"]:.3f}', "s", f'{mode["frequency_hz"]:.3f} Hz' + (" · with P-Δ" if "p_delta" in report else "")),
    )
    return '<dl class="metrics">' + "".join(
        f'<div><dt>{label}</dt><dd>{value}<small>{unit}</small><span class="metric-note">{note}</span></dd></div>'
        for label, value, unit, note in cells) + "</dl>"


def drift_banner(report):
    check = report.get("drift_check")
    if not check:
        return ""
    row = check["intervals"][check["governing_index"]]
    exceeded = check["exceeded_count"]
    state = "exceeded" if exceeded else "within"
    text = (f'{exceeded} story direction{"s" if exceeded != 1 else ""} above the limit' if exceeded
            else "Every story is within the limit")
    return (f'<p class="drift-summary"><span class="status {state}">{text}</span> Drift limit {check["limit_pct"]:g} % · governing '
            f'{escape(row["id"])} {row["axis"].upper()} at {row["utilization_pct"]:.1f} % of the limit '
            f'({row["drift_pct"]:.4f} %, elastic).</p>')


def combination_notice(report):
    combination = report["combination"]
    if combination["rule"] == "cqc" or not combination["close_modes"]:
        return ""
    return (f'<p class="notice" role="status">Two modes that matter in one direction have periods within '
            f'{combination["close_within"] * 100:g} % of each other, and the modes were combined by SRSS. SRSS misjudges '
            'such pairs; run the analysis again with CQC.</p>')


def main_mode(direction):
    return max(direction["modes"], key=lambda row: row["effective_mass_ratio"])


def reading(report):
    combination = report["combination"]
    roof, roof_axis = largest(report, "roof_displacement_m")
    drift, story, drift_axis = governing_drift(report)
    code = report.get(DESIGN_KEY)
    points = [
        'No earthquake record is used. Every vibration mode of the frame is a way it likes to sway, with its own period. The '
        '<strong>design spectrum</strong> states how hard an earthquake at the site pushes a mode of each period, and the peak '
        'responses of all modes are then combined.',
    ]
    for axis, direction in report["directions"].items():
        mode = main_mode(direction)
        needed = direction["modes_for_code_mass"]
        points.append(
            f'Along {axis.upper()} the mode at <strong>{mode["period_s"]:.3f} s</strong> moves {mode["effective_mass_ratio"] * 100:.1f} % '
            f'of the mass; the spectrum gives it {mode["spectral_acceleration_g"]:.3f} g. {needed} mode{"s" if needed != 1 else ""} '
            f'reach{"" if needed != 1 else "es"} 90 % of the mass, and all {combination["mode_count"]} are combined.')
    shears = " and ".join(f'<strong>{kilo(direction["base_shear_n"])} kN</strong> along {axis.upper()}'
                          for axis, direction in report["directions"].items())
    shear, _ = largest(report, "base_shear_n")
    points += [
        f'The roof moves up to <strong>{roof * 1000:,.1f} mm</strong> along {roof_axis}, '
        f'{roof / report["levels"][-1]["z_m"] * 100:.2f} % of the building height. The story drift is largest in {escape(story)} '
        f'along {drift_axis}: <strong>{drift * 100:.3f} %</strong> of the story height'
        f'{twisted(report, ", with the accidental torsion that design codes add")}.',
        f'The base shear is {shears}; the larger is {shear / weight(report) * 100:.1f} % of the building weight.',
        f'The modes do not peak at the same instant, so their peaks are combined by the '
        f'{COMBINATIONS[combination["rule"]]}. Every combined value is an <strong>estimate of the largest magnitude</strong>: it '
        'has no sign, and two combined values do not occur together.',
    ]
    if code:
        design = " and ".join(f'{kilo(direction["design_base_shear_n"])} kN along {axis.upper()}'
                              for axis, direction in code["directions"].items())
        points.append(
            'Every value above is <strong>elastic</strong>: the analysis assumes that nothing yields. For design, KDS reduces the '
            f'forces and converts the drift: the design base shear becomes <strong>{design}</strong> and the design story drift '
            f'<strong>{code["drift"]["governing"]["design_drift_ratio"] * 100:.3f} %</strong>. '
            '<a class="screen-only" href="#design-heading">Design values to KDS 41 17 00</a>')
    else:
        points.append(
            'Every value above is <strong>elastic</strong>: the analysis assumes that nothing yields. Design codes reduce elastic '
            'forces by a factor for the structural system before members are designed. Choose Design values to KDS 41 17 00 when '
            'you set up a run to have that done.')
    return '<ul class="reading">' + "".join(f"<li>{point}</li>" for point in points) + "</ul>"


def modes_table(report):
    animated = len(report["modes"])
    blocks = []
    for axis, direction in report["directions"].items():
        rows, total = [], 0.0
        shown = [row for row in direction["modes"] if row["effective_mass_ratio"] >= SHOWN_MASS_SHARE]
        for row in shown:
            total += row["effective_mass_ratio"]
            share = row["effective_mass_ratio"] * 100
            play = (f'<button type="button" class="secondary" data-show-mode="{row["mode"]}">Animate</button>'
                    if row["mode"] <= animated else "")
            rows.append(
                f'<tr><th scope="row">{row["mode"]}</th><td>{row["period_s"]:.4f}</td><td>{row["spectral_acceleration_g"]:.3f}</td>'
                f'<td>{row["participation_factor"]:+.3f}</td>'
                f'<td><span class="utilization">{bar(share)}<span>{share:.1f} %</span></span></td><td>{total * 100:.1f}</td>'
                f'<td>{abs(row["base_shear_n"]) / 1000:,.0f}</td><td class="screen-only">{play}</td></tr>')
        rest = len(direction["modes"]) - len(shown)
        foot = (f'<p class="path">{rest} more mode{"s" if rest != 1 else ""} along {axis.upper()} each carry less than '
                f'{SHOWN_MASS_SHARE * 100:g} % of the mass; they are combined as well and listed in the modal response file.</p>'
                if rest else "")
        blocks.append(f'''<h3>Modes along {axis.upper()}</h3>
      <div class="panel table-scroll" role="region" aria-label="Modes along {axis.upper()}" tabindex="0"><table class="modes-table">
        <thead><tr><th scope="col">Mode</th><th scope="col">Period (s)</th><th scope="col">S<sub>a</sub> (g)</th>
          <th scope="col">Roof share</th><th scope="col">Mass share</th><th scope="col">Total (%)</th>
          <th scope="col">Shear alone (kN)</th><th scope="col" class="screen-only"><span class="visually-hidden">3D view</span></th></tr></thead>
        <tbody>{"".join(rows)}</tbody></table></div>{foot}''')
    return "".join(blocks)


def story_table(report):
    check = report.get("drift_check")
    usage = {}
    if check:
        for row in check["intervals"]:
            usage[row["id"]] = max(usage.get(row["id"], 0.), row["utilization_pct"])
    rows = []
    for level in reversed(report["levels"]):
        cells = [f'{level["z_m"]:g}']
        cells += [f'{level["displacement_m"][axis] * 1000:,.2f}' for axis in axes(report)]
        cells += [f'{level["drift_ratio"][axis]["value"] * 100:.4f}' for axis in axes(report)]
        cells += [f'{level["story_shear_n"][axis] / 1000:,.0f}' for axis in axes(report)]
        extra = ""
        if check:
            percent = usage.get(level["id"], 0.)
            extra = f'<td><span class="utilization">{bar(percent)}<span>{percent:.1f} %</span></span></td>'
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + extra + "</tr>")
    heads = "".join(f'<th scope="col">{label} {axis.upper()} ({unit})</th>' for label, unit in (
        ("Displacement", "mm"), ("Drift", "%"), ("Shear", "kN")) for axis in axes(report))
    limit_head = '<th scope="col">Of drift limit</th>' if check else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Combined story response values" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Top (m)</th>{heads}{limit_head}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def check_grid(report):
    errors, checks, tolerances = report["errors"], report["checks"], report["tolerances"]
    solved = max(len(direction["verified_modes"]) for direction in report["directions"].values())
    items = [(key, label, f'{text} Relative error {errors[ERRORS[key]]:.1e}.' if key in ERRORS else text)
             for key, label, text in CHECKS if key in MODEL_CHECKS and key in checks]
    items += [
        ("modal_static_response", "Modal response",
         f'OpenSees, loaded with the inertia forces of one mode at a time, gives the floor displacements and story shears of the '
         f'modal solution. Up to {solved} modes in each direction are solved, enough for '
         f'{tolerances["verified_mass_share"] * 100:g} % of the mass. Largest relative difference '
         f'{errors["modal_static_relative"]:.1e}.'),
        ("modal_completeness", "All of the mass",
         f'The modes together reproduce a uniform push on every floor, so no mass is left out. Largest difference '
         f'{errors["modal_completeness"]:.1e}.'),
    ]
    if TORSION_KEY in checks:
        items.append((TORSION_KEY, "Accidental torsion",
                      'OpenSees, loaded with the story forces and then with the torsional moments, gives the floor displacements '
                      'and rotations of the floor model, and its columns carry the same story shears and story torques. Largest '
                      f'relative difference {errors["accidental_torsion_relative"]:.1e}.'))
    items += cracked_item(report, "the displacements, rotations and story shears of the modes and of the accidental torsion")
    if "member_equilibrium" in checks:
        items.append(("member_equilibrium", "Member forces",
                      'The forces OpenSees gives at the ends of the columns of every story, in every mode and every torsion '
                      'case, balance the floor forces above them: both shears, the torque and the overturning moment about '
                      f'both axes. Largest relative difference {errors["member_equilibrium_relative"]:.1e}.'))
    items += [item for item in (check_item(report), workspace_beam_design.check_item(report),
                          workspace_column_design.check_item(report), workspace_joint_design.check_item(report),
                          workspace_bar_layout.check_item(report), workspace_bar_layout.cutoff_item(report)) if item]
    cells = []
    for key, label, text in items:
        passed = bool(checks.get(key))
        cells.append(f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
                     f'<strong>{label} · {"passed" if passed else "review"}</strong><span>{text}</span></li>')
    return f'<ul class="check-grid">{"".join(cells)}</ul>'


def facts(report):
    model, frame, spectrum, combination = report["model"], report["frame"], report["spectrum"], report["combination"]
    column, beam = frame["sections"]["column"], frame["sections"]["beam"]
    mass = sum(level["mass_kg"] for level in report["levels"])
    gravity = report.get("p_delta")
    load = (f'P-Δ included · {gravity["total_load_n"] / 1000:,.0f} kN on the columns · {weight_basis(gravity)}'
            if gravity else "Not included · first-order analysis")
    scales = " · ".join(f'{axis.upper()} × {direction["spectrum_scale"]:g}' for axis, direction in report["directions"].items())
    corner = spectrum["sd1_g"] / spectrum["sds_g"]
    rows = (
        ("Frame", f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories'),
        ("Members", f'{frame["column_count"]} columns · {frame["beam_count"]} beams'),
        ("Plan between outer lines", f'{frame["plan_m"][0]:g} × {frame["plan_m"][1]:g} m'),
        ("Columns", f'{model["column_width_x_m"]:g} × {model["column_depth_y_m"]:g} m · A {column["area_m2"]:.4g} m²'),
        ("Beams", f'{model["beam_width_m"]:g} × {model["beam_depth_m"]:g} m · A {beam["area_m2"]:.4g} m²'),
        ("Young’s modulus", f'{model["youngs_modulus_pa"] / 1e9:g} GPa · ν {model["poisson_ratio"]:g}'),
        ("Total mass", f"{mass / 1000:,.0f} t · weight {mass * GRAVITY_M_S2 / 1000:,.0f} kN"),
        ("Gravity", load),
        *(row for row in (facts_row(report), workspace_beam_design.facts_row(report), workspace_column_design.facts_row(report),
                         workspace_joint_design.facts_row(report), workspace_bar_layout.facts_row(report)) if row),
        ("Design spectrum", f'SDS {spectrum["sds_g"]:g} g · SD1 {spectrum["sd1_g"]:g} g · TL {spectrum["long_period_s"]:g} s · '
                            f'plateau from {0.2 * corner:.3f} s to {corner:.3f} s · {spectrum["damping_ratio"] * 100:g} % damping'),
        ("Directions", f"{scales} · each direction on its own"),
        ("Combination", f'{combination["rule"].upper()} · {combination["mode_count"]} modes'
                        + (f' · correlation for {combination["damping_ratio"] * 100:g} % damping' if combination["rule"] == "cqc" else "")),
        ("Solvers", f'OpenSees {escape(str(report["opensees_version"]))}'),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in rows) + "</dl>"


def direction_note(report):
    if DESIGN_KEY in report and MEMBERS_KEY in report[DESIGN_KEY]:
        return ("the story responses are given for each direction on its own; only the design member forces above combine "
                "the two directions")
    return "the responses to the two directions are not combined with each other"


def assumptions(report):
    model, spectrum = report["model"], report["spectrum"]
    damping = ("" if model["damping_ratio"] == spectrum["damping_ratio"] else
               f'The damping of {model["damping_ratio"] * 100:g} % entered for the frame is not used. ')
    return (f'<p class="assumptions">{shared_assumptions(report)}The design spectrum follows KDS 41 17 00:2022 Eq. (4.2-1) to '
            f'(4.2-3) and holds for {spectrum["damping_ratio"] * 100:g} % damping. {damping}It acts along each direction on its own: '
            f'{direction_note(report)}, and vertical motion{"" if TORSION_KEY in report else ", accidental torsion"} and '
            'soil–structure interaction are not included. Story drift and overturning moment are combined from their own modal '
            'values, never taken from other combined values. A combination rule estimates the largest response; a time history '
            'with a suite of records is the way to follow the response through time. '
            f'{gravity_note(report)}</p>')


def gravity_note(report):
    if present(report):
        return 'The member forces are combined with gravity loads above; the story responses are the earthquake alone.'
    return 'The response has to be combined with gravity loads.'


def downloads(base, report):
    joiner = "&" if "?" in base else "?"
    files = ((RECORD, "Analysis record", "JSON"), (STORIES, "Combined story response", "CSV"), (MODES, "Modal response", "CSV"),
             *(((DESIGN_FILE, "KDS design values of every story", "CSV"),) if DESIGN_KEY in report else ()),
             *(((MEMBER_FILE, "Design member forces in two directions", "CSV"),)
               if DESIGN_KEY in report and MEMBERS_KEY in report[DESIGN_KEY] else ()),
             *(((COMBINATION_FILE, "Member forces with gravity load combinations", "CSV"),)
               if present(report) else ()),
             *(((workspace_beam_design.FILE, workspace_beam_design.FILE_LABEL, "CSV"),)
               if workspace_beam_design.present(report) else ()),
             *(((workspace_column_design.FILE, workspace_column_design.FILE_LABEL, "CSV"),)
               if workspace_column_design.present(report) else ()),
             *(((workspace_joint_design.FILE, workspace_joint_design.FILE_LABEL, "CSV"),)
               if workspace_joint_design.present(report) else ()),
             *((filename, label, filename.rsplit(".", 1)[1].upper()) for filename, label in workspace_bar_layout.files(report)),
             (MODEL, "Building model", "JSON"))
    return "".join(f'<li><a href="{escape(base + joiner + "file=" + filename)}">{label} <span>{kind}</span></a></li>'
                   for filename, label, kind in files)


def context(report):
    frame, spectrum = report["frame"], report["spectrum"]
    shape = f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(report["levels"])} stories'
    site = f' of {site_label(spectrum[SITE_KEY])},' if SITE_KEY in spectrum else ""
    return (f'{shape} · design spectrum{site} SDS {spectrum["sds_g"]:.4g} g, SD1 {spectrum["sd1_g"]:.4g} g along '
            f'{" and ".join(axis.upper() for axis in axes(report))}')


def render_spectrum(report, *, heading, back, base, digest, extra=""):
    verified = report["verified"]
    badge = (f'<span class="status {"passed" if verified else "review"}">'
             f'{"All verification checks passed" if verified else "Review verification checks"}</span>')
    joiner = "&" if "?" in base else "?"
    data = base + joiner + "data=1"
    back_label, back_url = back
    eyebrow = "OpenSees response spectrum analysis"
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back_url)}">← {escape(back_label)}</a></nav>
    <div class="page-head"><div><p class="eyebrow">{eyebrow}</p><h1>{escape(heading)}</h1>
      <p>{escape(context(report))}</p></div>{report_actions(badge)}</div>
    {report_sheet(eyebrow, engines(report), RECORD, digest)}
    {combination_notice(report)}
    {tiles(report)}
    {drift_banner(report)}
    {design_banner(report)}
    <section class="panel padded reading-panel" aria-labelledby="reading-heading"><h2 id="reading-heading">What the result says</h2>
      {reading(report)}</section>
    <section class="diagnostics" aria-labelledby="spectrum-heading" data-spectrum="{escape(data)}"
      data-mark-share="{SIGNIFICANT_MASS_SHARE:g}">
      <h2 id="spectrum-heading">Design spectrum and the modes</h2>
      <p>The line is the design spectrum. Every dot is a vibration mode, placed at its period; the larger the dot, the more
      of the mass the mode moves in that direction. Modes with at least {SIGNIFICANT_MASS_SHARE * 100:g} % of the mass are drawn.</p>
      <div class="chart-grid"><div class="chart-card" data-chart="spectrum-modes"></div></div>
      {site_section(report["spectrum"])}</section>
    {frame_stage(data, "", ("spectrum-drift", "spectrum-shear"))}
    <section class="diagnostics" aria-labelledby="modes-heading"><h2 id="modes-heading">Modes that are combined</h2>
      <p>S<sub>a</sub> is the acceleration the design spectrum gives a mode of that period. Roof share is the part of a
      uniform push that the mode takes at roof level; over all modes it adds up to 1. Mass share is the part of the floor
      mass the mode moves, and Total adds the shares down the table. Shear alone is the base shear the mode would cause
      by itself. <span class="screen-only">Animate shows the mode in the 3D view.</span></p>{modes_table(report)}</section>
    {workspace_floor_weight.section(report)}
    <section class="diagnostics" aria-labelledby="stories-heading"><h2 id="stories-heading">Combined story response</h2>
      <p>Displacements are at the floor mass centre, relative to the ground; drift is the largest value at any plan edge,
      so floor rotation is included{twisted(report, ', and it contains the <a href="#torsion-heading">accidental torsion</a> below')}. Story shear is the force the columns of that story carry{", including the P-Δ shear of the weight above" if "p_delta" in report else ""}.
      Every value is a combined peak without sign.</p>{story_table(report)}</section>
    {torsion_section(report)}
    {design_section(report)}
    {members_section(report)}
    {combinations_section(report)}
    {workspace_beam_design.design_section(report)}
    {workspace_column_design.design_section(report)}
    {workspace_joint_design.design_section(report)}
    {workspace_bar_layout.design_section(report)}
    {gravity_section(report)}
    <section class="diagnostics" aria-labelledby="checks-heading"><h2 id="checks-heading">Verification</h2>
      <p>The modal response is computed on the floor model and checked against OpenSees mode by mode. The combination rule
      is a statistical estimate of the peak: it is stated, not verified.</p>{check_grid(report)}</section>
    <section class="diagnostics" aria-labelledby="model-heading"><h2 id="model-heading">Model and assumptions</h2>
      <div class="panel padded">{facts(report)}{assumptions(report)}</div></section>
    <section class="exports" aria-labelledby="spectrum-files"><h2 id="spectrum-files">Analysis files</h2><ul>{downloads(base, report)}</ul></section>
    {extra}
    <script src="{static_url("viewport.js")}" defer></script><script src="{static_url("charts.js")}" defer></script>
    <script src="{static_url("frame-view.js")}" defer></script><script src="{static_url("spectrum-view.js")}" defer></script>'''
