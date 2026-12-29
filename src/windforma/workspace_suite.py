"""Present the response of one building to a suite of ground motion records."""

from html import escape

from . import workspace_bar_layout, workspace_beam_design, workspace_column_design, workspace_floor_weight, workspace_joint_design
from .accidental_torsion import KEY as TORSION_KEY
from .member_forces import KEY as MEMBERS_KEY
from .seismic_design import KEY as DESIGN_KEY
from .time_history import GRAVITY_M_S2
from .workspace_combinations import COMBINATION_FILE, check_item, combinations_section, facts_row, present
from .workspace_frame import bar, engines
from .workspace_members import MEMBER_FILE, suite_section
from .workspace_seismic_design import DESIGN_FILE, cracked_item, design_banner, design_section, kilo, site_section
from .workspace_shell import icon, report_actions, report_sheet
from .workspace_static import static_url
from .workspace_torsion import torsion_section
from .workspace_time_history import (GROUND, MODEL, SUITE_RECORD, SUITE_STORIES, gravity_section, required_level, shared_assumptions, weight_basis,
                                     suite_design)


RULES = {"mean": "mean of the peaks", "largest": "largest peak"}
STILL_DRIFT = 1e-12


def governing_drift(summary):
    return max(((level["peak_drift_ratio"][axis]["design"], level["id"], axis.upper())
                for level in summary["levels"] for axis in GROUND), key=lambda item: item[0])


def weight(summary):
    return sum(level["mass_kg"] for level in summary["levels"]) * GRAVITY_M_S2


def shaken(summary):
    return tuple(summary["records"][0]["components"])


def exchanged(summary):
    return bool(summary["statistic"].get("components_exchanged"))


def analyses(summary):
    return [(row["name"] if part is row else f'{row["name"]}, X and Y exchanged', part)
            for row in summary["records"] for part in (row, row.get("exchanged")) if part]


def drifting(summary):
    return tuple(axis for axis in GROUND
                 if max(level["peak_drift_ratio"][axis]["largest"] for level in summary["levels"]) > STILL_DRIFT)


def suite_tiles(summary):
    statistic = summary["statistic"]
    count = statistic["record_count"]
    roof, roof_axis = suite_design(summary, "peak_displacement_m", -1)
    values = summary["levels"][-1]["peak_displacement_m"][roof_axis.lower()]["values"]
    drift, story, drift_axis = governing_drift(summary)
    shear, shear_axis = suite_design(summary, "base_shear_n")
    acceleration, acceleration_axis = suite_design(summary, "peak_acceleration_m_s2", -1)
    mode = summary["modes"][0]
    tiles = (
        ("Records", f"{count}", "", f"design value: {RULES[statistic['rule']]}"
                                    + (" · each run twice, X and Y exchanged" if exchanged(summary) else "")),
        ("Design roof displacement", f"{roof * 1000:,.1f}", "mm",
         f"{roof_axis} direction · single records {min(values) * 1000:,.1f} to {max(values) * 1000:,.1f} mm"),
        ("Design story drift", f"{drift * 100:.3f}", "%", f"{escape(story)} · {drift_axis} direction · elastic"),
        ("Design base shear", f"{shear / 1000:,.0f}", "kN",
         f"{shear_axis} direction · elastic · {shear / weight(summary) * 100:.1f} % of weight"),
        ("Design roof acceleration", f"{acceleration / GRAVITY_M_S2:.3f}", "g", f"{acceleration_axis} direction · absolute"),
        ("First mode", f'{mode["period_s"]:.3f}', "s", f'{mode["frequency_hz"]:.3f} Hz' + (" · with P-Δ" if "p_delta" in summary else "")),
    )
    return '<dl class="metrics">' + "".join(
        f'<div><dt>{label}</dt><dd>{value}<small>{unit}</small><span class="metric-note">{note}</span></dd></div>'
        for label, value, unit, note in tiles) + "</dl>"


def suite_banner(summary):
    check = summary.get("drift_check")
    if not check:
        return ""
    row = check["intervals"][check["governing_index"]]
    exceeded = check["exceeded_count"]
    state = "exceeded" if exceeded else "within"
    text = (f'{exceeded} story direction{"s" if exceeded != 1 else ""} above the limit' if exceeded
            else "Every story is within the limit")
    return (f'<p class="drift-summary"><span class="status {state}">{text}</span> Drift limit {check["limit_pct"]:g} % · governing '
            f'{escape(row["id"])} {row["axis"].upper()} at {row["utilization_pct"]:.1f} % of the limit (design '
            f'{row["design_pct"]:.4f} % · largest single record {row["largest_pct"]:.4f} % in {escape(row["largest_record"])}).</p>')


def count_notice(summary):
    statistic = summary["statistic"]
    if statistic["record_count"] >= statistic["code_minimum"]:
        return ""
    return (f'<p class="notice" role="status">This suite holds {statistic["record_count"]} records. Design codes ask for at '
            f'least {statistic["code_minimum"]}; add records before using the result for design.</p>')


def scaling_reading(scaling):
    low, high = scaling["period_range_s"]
    factors = scaling["factors"]
    spread = f"{min(factors):.3f} to {max(factors):.3f}"
    if scaling["mode"] == "suite_mean":
        return (f'Every record was fitted to the design spectrum and the suite was lifted together until its average 5 %-damped '
                f'spectrum stays at or above {required_level(scaling)} from {low:.2f} s to {high:.2f} s. The scale factors run '
                f'from <strong>{spread}</strong>, and the average only just reaches that level at '
                f'{scaling["controlling_period_s"]:.2f} s.')
    return (f'Every record was scaled on its own until its 5 %-damped spectrum stays at or above {required_level(scaling)} from '
            f'{low:.2f} s to {high:.2f} s. The scale factors run from <strong>{spread}</strong>. This asks more of each record '
            'than design codes do, which apply the rule to the average of the suite.')


def suite_reading(summary):
    statistic = summary["statistic"]
    count = statistic["record_count"]
    roof, roof_axis = suite_design(summary, "peak_displacement_m", -1)
    values = summary["levels"][-1]["peak_displacement_m"][roof_axis.lower()]
    drift, story, drift_axis = governing_drift(summary)
    shear, _ = suite_design(summary, "base_shear_n")
    code = summary.get(DESIGN_KEY)
    if statistic["rule"] == "mean":
        rule = (f'The suite holds {count} records, so the design value of every response is the <strong>mean of its {count} '
                f'peaks</strong>. With fewer than {statistic["mean_from"]} records it would be the largest peak.')
    else:
        rule = (f'The suite holds {count} records, so the design value of every response is the <strong>largest of its {count} '
                f'peaks</strong>. With {statistic["mean_from"]} or more records design codes allow the mean of the peaks.')
    points = [rule]
    if exchanged(summary):
        points.append(f'Every record was run twice, the second time with its X and Y files exchanged, as KDS 41 17 00 asks '
                      f'for a three-dimensional analysis: {statistic["analysis_count"]} analyses in all. Each record counts '
                      'with the <strong>larger of its two peaks</strong>.')
    if "spectrum_scaling" in summary:
        points.append(scaling_reading(summary["spectrum_scaling"]))
    points += [
        f'The design roof displacement is <strong>{roof * 1000:,.1f} mm</strong> along {roof_axis}, '
        f'{roof / summary["levels"][-1]["z_m"] * 100:.2f} % of the building height. Single records give '
        f'{min(values["values"]) * 1000:,.1f} mm to {max(values["values"]) * 1000:,.1f} mm; the largest comes from '
        f'{escape(values["largest_record"])}.',
        f'The design story drift is <strong>{drift * 100:.3f} %</strong> in {escape(story)} along {drift_axis}. '
        + ("KDS judges it after multiplying by C<sub>d</sub> / R." if code else "Compare it with the drift limit of your design code."),
        f'The design base shear is <strong>{shear / 1000:,.0f} kN</strong>, {shear / weight(summary) * 100:.1f} % of the building weight.',
        f'The records disagree: the largest roof displacement is {max(values["values"]) / min(values["values"]):.1f} times the '
        'smallest. That spread is the reason design codes ask for several records instead of one.',
    ]
    if code:
        shears = " and ".join(f'{kilo(direction["design_base_shear_n"])} kN along {axis.upper()}'
                              for axis, direction in code["directions"].items())
        points.append(
            'Every value above is <strong>elastic</strong>: the analysis assumes that nothing yields. For design, KDS reduces the '
            f'forces and converts the drift: the design base shear becomes <strong>{shears}</strong> and the design story drift '
            f'<strong>{code["drift"]["governing"]["design_drift_ratio"] * 100:.3f} %</strong>. '
            '<a class="screen-only" href="#design-heading">Design values to KDS 41 17 00</a>')
    else:
        points.append(
            'Every value above is <strong>elastic</strong>: the analysis assumes that nothing yields. Design codes reduce elastic '
            'forces by a factor for the structural system before members are designed.'
            + (" Choose Design values to KDS 41 17 00 when you set up a run to have that done." if "spectrum_scaling" in summary
               else " Scale the suite to a design spectrum and choose Design values to KDS 41 17 00 to have that done."))
    return '<ul class="reading">' + "".join(f"<li>{point}</li>" for point in points) + "</ul>"


def records_table(summary, link):
    axes = shaken(summary)
    scaled = "spectrum_scaling" in summary
    twice = exchanged(summary)
    rows = []
    for index, row in enumerate(summary["records"]):
        url = link(index)
        name = f'<a href="{escape(url)}">{escape(row["name"])}</a>' if url else escape(row["name"])
        passed = row["verified"] and row.get("exchanged", row)["verified"]
        other = link(index, True) if twice else None
        if other:
            name += f'<a class="second-run" href="{escape(other)}" aria-label="{escape(row["name"])}, X and Y exchanged">exchanged</a>'
        cells = [f'<span class="status {"passed" if passed else "review"}">{"Passed" if passed else "Review"}</span>']
        cells += [f'{row["scale_factor"]:.3f}'] if scaled else []
        cells += [f'{row["components"][axis]["peak_ground_acceleration_g"]:.3f}' for axis in axes]
        cells += [f'{summary["levels"][-1]["peak_displacement_m"][axis]["values"][index] * 1000:,.1f}' for axis in GROUND]
        cells.append(f'{max(level["peak_drift_ratio"][axis]["values"][index] for level in summary["levels"] for axis in GROUND) * 100:.3f}')
        cells += [f'{summary["base_shear_n"][axis]["values"][index] / 1000:,.0f}' for axis in GROUND]
        rows.append(f'<tr><th scope="row">{name}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    heads = ['<th scope="col">Checks</th>'] + (['<th scope="col">Scale factor</th>'] if scaled else []) + [
        f'<th scope="col">Ground peak {axis.upper()} (g)</th>' for axis in axes] + [
        f'<th scope="col">Roof {axis.upper()} (mm)</th>' for axis in GROUND] + [
        '<th scope="col">Largest drift (%)</th>'] + [
        f'<th scope="col">Base shear {axis.upper()} (kN)</th>' for axis in GROUND]
    return f'''<div class="panel table-scroll" role="region" aria-label="Record response values" tabindex="0"><table class="record-table">
      <thead><tr><th scope="col">Record</th>{"".join(heads)}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def story_table(summary):
    check = summary.get("drift_check")
    usage = {}
    if check:
        for row in check["intervals"]:
            usage[row["id"]] = max(usage.get(row["id"], 0.), row["utilization_pct"])
    rows = []
    for level in reversed(summary["levels"]):
        cells = [f'{level["z_m"]:g}']
        for quantity, factor, style in (("peak_displacement_m", 1000, ".2f"), ("peak_drift_ratio", 100, ".4f"),
                                        ("peak_acceleration_m_s2", 1 / GRAVITY_M_S2, ".3f"), ("peak_story_shear_n", 0.001, ",.0f")):
            cells += [format(level[quantity][axis]["design"] * factor, style) for axis in GROUND]
        extra = ""
        if check:
            percent = usage.get(level["id"], 0.)
            extra = f'<td><span class="utilization">{bar(percent)}<span>{percent:.1f} %</span></span></td>'
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + extra + "</tr>")
    heads = "".join(f'<th scope="col">{label} {axis} ({unit})</th>' for label, unit in (
        ("Displacement", "mm"), ("Drift", "%"), ("Acceleration", "g"), ("Shear", "kN")) for axis in ("X", "Y"))
    limit_head = '<th scope="col">Share of drift limit</th>' if check else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Design story response values" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Top height (m)</th>{heads}{limit_head}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def spectra_section(summary):
    scaling = summary.get("spectrum_scaling")
    chart = '<div class="chart-grid"><div class="chart-card" data-chart="suite-spectra"></div></div>'
    if not scaling:
        damping = summary["response_spectra"]["damping_ratio"] * 100
        return f'''<section class="diagnostics" aria-labelledby="spectra-heading"><h2 id="spectra-heading">Record spectra</h2>
      <p>The response spectrum of each record at {damping:g} % damping and their average. No design spectrum was entered,
      so the records were used as supplied, times the scale factors of the form.</p>{chart}</section>'''
    target = scaling["target"]
    low, high = scaling["period_range_s"]
    periods = " · ".join(f"{axis.upper()} {period:.3f} s" for axis, period in scaling["fundamental_period_s"].items())
    combined = ("X and Y combined as the square root of the sum of their squares" if scaling["combination"] == "srss"
                else "single direction")
    factors = scaling["factors"]
    facts = [
        ("Design spectrum", f'SDS {target["sds_g"]:g} g · SD1 {target["sd1_g"]:g} g · TL {target["long_period_s"]:g} s · '
                            f'{target["damping_ratio"] * 100:g} % damping'),
        ("Building period", f"{periods} · the mode that moves the most mass in each direction"),
        ("Scaling range", f'{low:.3f} s to {high:.3f} s · {target["lower_period_factor"]:g} to {target["upper_period_factor"]:g} × '
                          f'building period · {scaling["periods_checked"]} periods checked'),
    ]
    if scaling["mode"] == "suite_mean":
        text = (f"Two steps. First every record gets the factor that fits its spectrum to the design spectrum over the range, in "
                f"the least-squares sense on a logarithmic scale. Then one more factor lifts all records together until the "
                f"average of their spectra stays at or above {required_level(scaling)} at every period between the two markers.")
        facts += [
            ("Rule", f"Average spectrum of the suite at or above {required_level(scaling)} · {combined}"),
            ("Scale factors", f'{min(factors):.4f} to {max(factors):.4f} · fit to the design spectrum × {scaling["suite_factor"]:.4f} '
                              f'for the suite · set at {scaling["controlling_period_s"]:.3f} s'),
            ("Independent check", f'{scaling["independent_ratio"]:.4f} of the required level at that period · tolerance '
                                  f'{scaling["independent_tolerance"] * 100:g} %'),
        ]
    else:
        text = (f"Every record has its own factor: the smallest one that keeps its spectrum at or above {required_level(scaling)} "
                "at every period between the two markers. The average of the suite therefore lies above that level everywhere.")
        facts += [
            ("Rule", f"Spectrum of every record at or above {required_level(scaling)} · {combined}"),
            ("Scale factors", f"{min(factors):.4f} to {max(factors):.4f}"),
            ("Independent check", "An independent oscillator checks every record at its own controlling period; open a record to see it"),
        ]
    grid = '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"
    return f'''<section class="diagnostics" aria-labelledby="spectra-heading"><h2 id="spectra-heading">Design spectrum scaling</h2>
      <p>{text}</p>{chart}<div class="panel padded">{grid}</div>{site_section(target)}</section>'''


def twist_note(summary):
    if TORSION_KEY not in summary:
        return ""
    return (' The values are those of the records; <a href="#torsion-heading">accidental torsion</a> is worked out below and '
            "enters the KDS design values.")


def suite_checks(summary):
    errors, checks, rows = summary["errors"], summary["checks"], summary["records"]
    failed = [name for name, part in analyses(summary) if not part["verified"]]
    everything = (f'Both runs of all {len(rows)} records pass' if exchanged(summary) else f'All {len(rows)} records pass')
    detail = (f'{everything} the model, solver agreement and time step checks.' if not failed
              else "Open these records and review their checks: " + ", ".join(escape(name) for name in failed) + ".")
    items = [("records_verified", "Every record",
              f'{detail} Largest solver difference {errors["largest_newmark_relative"]:.1e}; largest peak difference '
              f'{errors["largest_peak_relative"] * 100:.2f} % (limit {summary["tolerances"]["peak_relative"] * 100:g} %).')]
    if "suite_scaling" in checks:
        scaling = summary["spectrum_scaling"]
        items.append(("suite_scaling", "Suite scaling",
                      "Independent Newmark oscillators, one for every scaled record, confirm that the average reaches the required "
                      f'level at the controlling period. Ratio {scaling["independent_ratio"]:.4f} at '
                      f'{scaling["controlling_period_s"]:.3f} s (tolerance {scaling["independent_tolerance"] * 100:g} %).'))
    if TORSION_KEY in checks:
        items.append((TORSION_KEY, "Accidental torsion",
                      'OpenSees, loaded with the story forces of the suite and then with the torsional moments, gives the floor '
                      'displacements and rotations of the floor model, and its columns carry the same story shears and story '
                      f'torques. Largest relative difference {errors["accidental_torsion_relative"]:.1e}.'))
    items += cracked_item(summary, "the displacements, rotations and story shears of the accidental torsion; for every record two independent "
                                   "time integrations of it agree")
    if "member_equilibrium" in checks:
        items.append(("member_equilibrium", "Member forces",
                      'In every record the largest force of every column and beam end, rebuilt from the floor motion, equals '
                      'the envelope OpenSees records in that member during the run: largest relative difference '
                      f'{errors["member_envelope_relative"]:.1e}. For every vibration shape and every torsion case the columns '
                      'of each story balance the floor forces above, in shear, torsion and overturning: '
                      f'{errors["member_equilibrium_relative"]:.1e}.'))
    items += [item for item in (check_item(summary), workspace_beam_design.check_item(summary),
                          workspace_column_design.check_item(summary), workspace_joint_design.check_item(summary),
                          workspace_bar_layout.check_item(summary), workspace_bar_layout.cutoff_item(summary)) if item]
    cells = []
    for key, label, text in items:
        passed = bool(checks.get(key))
        cells.append(f'<li data-state="{"passed" if passed else "review"}">{icon("check" if passed else "alert", 18)}'
                     f'<strong>{label} · {"passed" if passed else "review"}</strong><span>{text}</span></li>')
    return f'<ul class="check-grid">{"".join(cells)}</ul>'


def suite_facts(summary):
    model, frame, rows = summary["model"], summary["frame"], summary["records"]
    column, beam, damping = frame["sections"]["column"], frame["sections"]["beam"], frame["damping"]
    mass = sum(level["mass_kg"] for level in summary["levels"])
    anchors = damping["anchor_periods_s"]
    durations = [row["duration_s"] for row in rows]
    steps = [row["time_step_s"] for row in rows]
    gravity = summary.get("p_delta")
    load = (f'P-Δ included · {gravity["total_load_n"] / 1000:,.0f} kN on the columns · {weight_basis(gravity)}'
            if gravity else "Not included · first-order analysis")
    span = f"{min(durations):g} s" if min(durations) == max(durations) else f"{min(durations):g} s to {max(durations):g} s"
    step = f"{min(steps):.4g} s" if min(steps) == max(steps) else f"{min(steps):.4g} s to {max(steps):.4g} s"
    facts = (
        ("Frame", f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(summary["levels"])} stories'),
        ("Members", f'{frame["column_count"]} columns · {frame["beam_count"]} beams'),
        ("Columns", f'{model["column_width_x_m"]:g} × {model["column_depth_y_m"]:g} m · A {column["area_m2"]:.4g} m²'),
        ("Beams", f'{model["beam_width_m"]:g} × {model["beam_depth_m"]:g} m · A {beam["area_m2"]:.4g} m²'),
        ("Young’s modulus", f'{model["youngs_modulus_pa"] / 1e9:g} GPa · ν {model["poisson_ratio"]:g}'),
        ("Total mass", f"{mass / 1000:,.0f} t · weight {mass * GRAVITY_M_S2 / 1000:,.0f} kN"),
        ("Damping", f'Rayleigh · {damping["ratio"] * 100:g} % of critical at {anchors[0]:.3f} s and {anchors[1]:.3f} s'),
        ("Gravity", load),
        ("Records", f'{len(rows)} · {" and ".join(axis.upper() for axis in shaken(summary))} · {span} each'
                    + (" · each run a second time with X and Y exchanged" if exchanged(summary) else "")),
        ("Analysis step", f"{step} · chosen and checked for every record"),
        *(row for row in (facts_row(summary), workspace_beam_design.facts_row(summary), workspace_column_design.facts_row(summary),
                         workspace_joint_design.facts_row(summary), workspace_bar_layout.facts_row(summary)) if row),
        ("Solvers", f'OpenSees {escape(str(summary["opensees_version"]))}'),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def suite_assumptions(summary, sample):
    text = ("The same horizontal ground acceleration acts under every column; vertical motion and soil–structure interaction are "
            "not included. Windforma does not select records: choose records that suit the magnitude, distance and soil of your "
            "site. The mean of seven or more peaks, or the largest of fewer, follows ASCE 7-10 Chapter 16 and KDS 41 17 00:2022 "
            "§7.3.4.1. Confirm the number of records, the scaling level and how the two directions are oriented in the edition "
            "you design to. ")
    text += ("Every record was analysed a second time with its two components exchanged, as KDS asks. KDS does not say how the "
             "two runs enter the design value; Windforma takes the larger of the two for each record, which is never below "
             "their average. " if exchanged(summary) else
             "KDS also asks for each pair to be analysed a second time with its two components exchanged; choose that under "
             "Directions of each record when you set up the run. ")
    text += ("The design member forces are combined with gravity loads above; the special seismic load of KDS 41 17 00 "
             "§8.1.2.3 is not included." if present(summary) else "The response has to be combined with gravity loads.")
    note = ("The built-in records are synthetic and only demonstrate the workflow; they are not design motions." if sample else "")
    return f'<p class="assumptions">{shared_assumptions(summary)}{text}</p>' + (f'<p class="assumptions">{note}</p>' if note else "")


def suite_downloads(base, summary):
    joiner = "&" if "?" in base else "?"
    files = ((SUITE_RECORD, "Suite record", "JSON"), (SUITE_STORIES, "Story response of every record", "CSV"),
             *(((DESIGN_FILE, "KDS design values of every story", "CSV"),) if DESIGN_KEY in summary else ()),
             *(((MEMBER_FILE, "Design member forces with the peak of every record", "CSV"),)
               if MEMBERS_KEY in summary.get(DESIGN_KEY, {}) else ()),
             *(((COMBINATION_FILE, "Member forces with gravity load combinations", "CSV"),) if present(summary) else ()),
             *(((workspace_beam_design.FILE, workspace_beam_design.FILE_LABEL, "CSV"),)
               if workspace_beam_design.present(summary) else ()),
             *(((workspace_column_design.FILE, workspace_column_design.FILE_LABEL, "CSV"),)
               if workspace_column_design.present(summary) else ()),
             *(((workspace_joint_design.FILE, workspace_joint_design.FILE_LABEL, "CSV"),)
               if workspace_joint_design.present(summary) else ()),
             *((filename, label, filename.rsplit(".", 1)[1].upper()) for filename, label in workspace_bar_layout.files(summary)),
             (MODEL, "Building model", "JSON"))
    return "".join(f'<li><a href="{escape(base + joiner + "file=" + filename)}">{label} <span>{kind}</span></a></li>'
                   for filename, label, kind in files)


def suite_context(summary):
    frame = summary["frame"]
    statistic = summary["statistic"]
    shape = f'{len(frame["column_lines_x_m"]) - 1} × {len(frame["column_lines_y_m"]) - 1} bays · {len(summary["levels"])} stories'
    turned = ", each also with X and Y exchanged" if exchanged(summary) else ""
    return f'{shape} · {statistic["record_count"]} records along {" and ".join(axis.upper() for axis in shaken(summary))}{turned}'


def render_suite(summary, *, heading, back, base, link, sample, digest, extra=""):
    verified = summary["verified"]
    badge = (f'<span class="status {"passed" if verified else "review"}">'
             f'{"All verification checks passed" if verified else "Review verification checks"}</span>')
    joiner = "&" if "?" in base else "?"
    back_label, back_url = back
    rule = RULES[summary["statistic"]["rule"]]
    opened = ("Run the built-in suite from the set-up page to open every record with its histories and 3D motion." if not link(0)
              else "The name of a record opens its run as supplied, with its histories, 3D motion and own checks; the link "
                   "beside it opens the run with the two directions exchanged." if exchanged(summary)
              else "Open a record to see its histories, its 3D motion and its own checks.")
    axes = drifting(summary)
    profiles = "".join(f'<div class="chart-card" data-chart="suite-drift-{axis}"></div>' for axis in axes)
    still = " and ".join(axis.upper() for axis in GROUND if axis not in axes)
    quiet = f" The floors do not drift along {still}, so that direction is not drawn." if still else ""
    line = ("the larger peak story drift of the two runs of one record" if exchanged(summary)
            else "the peak story drift of one record")
    during = ("either run of each record, after scaling. Ground peaks are those of the files as supplied"
              if exchanged(summary) else "each record, after scaling")
    return f'''
    <nav class="case-nav" aria-label="Case navigation"><a href="{escape(back_url)}">← {escape(back_label)}</a></nav>
    <div class="page-head"><div><p class="eyebrow">OpenSees earthquake record suite</p><h1>{escape(heading)}</h1>
      <p>{escape(suite_context(summary))}</p></div>{report_actions(badge)}</div>
    {report_sheet("OpenSees earthquake record suite", engines(summary), SUITE_RECORD, digest)}
    {count_notice(summary)}
    {suite_tiles(summary)}
    {suite_banner(summary)}
    {design_banner(summary)}
    <section class="panel padded reading-panel" aria-labelledby="reading-heading"><h2 id="reading-heading">What the result says</h2>
      {suite_reading(summary)}</section>
    <section class="diagnostics" aria-labelledby="profile-heading" data-suite="{escape(base + joiner + "data=1")}">
      <h2 id="profile-heading">Story drift of every record</h2>
      <p>Each thin line is {line}. The design value is the {rule}.{quiet}</p>
      <div class="chart-grid">{profiles}</div></section>
    {spectra_section(summary)}
    <section class="diagnostics" aria-labelledby="records-heading"><h2 id="records-heading">Records</h2>
      <p>Largest magnitudes during {during}. <span class="screen-only">{opened}</span></p>{records_table(summary, link)}</section>
    {workspace_floor_weight.section(summary)}
    <section class="diagnostics" aria-labelledby="stories-heading"><h2 id="stories-heading">Design story response</h2>
      <p>Every value is the {rule} of that response. Displacements are at the floor mass centre, relative to the ground;
      drift is the largest value at any plan edge, so floor rotation is included. Story shear is the force the columns of
      that story carry{", including the P-Δ shear of the weight above" if "p_delta" in summary else ""}. Peaks of different
      records and stories do not occur at the same instant. The story response file lists every record beside the mean and
      the largest value.{twist_note(summary)}</p>{story_table(summary)}</section>
    {torsion_section(summary)}
    {design_section(summary)}
    {suite_section(summary)}
    {combinations_section(summary)}
    {workspace_beam_design.design_section(summary)}
    {workspace_column_design.design_section(summary)}
    {workspace_joint_design.design_section(summary)}
    {workspace_bar_layout.design_section(summary)}
    {gravity_section(summary)}
    <section class="diagnostics" aria-labelledby="checks-heading"><h2 id="checks-heading">Verification</h2>
      <p>Every record is solved three ways: by OpenSees, by an independent Newmark solution of the floor model, and by the
      exact solution for a record that varies linearly between samples.</p>{suite_checks(summary)}</section>
    <section class="diagnostics" aria-labelledby="model-heading"><h2 id="model-heading">Model and assumptions</h2>
      <div class="panel padded">{suite_facts(summary)}{suite_assumptions(summary, sample)}</div></section>
    <section class="exports" aria-labelledby="suite-files"><h2 id="suite-files">Analysis files</h2><ul>{suite_downloads(base, summary)}</ul></section>
    {extra}
    <script src="{static_url("charts.js")}" defer></script><script src="{static_url("suite-view.js")}" defer></script>'''
