"""Present the required reinforcement of the concrete columns of a frame analysis."""

from html import escape

from . import workspace_beam_design
from .column_sections import AXIAL_SHARE, BARS_RANGE, SPLICE_RATIO, STEEL_RATIO
from .rc_beams import SPECIAL
from .load_combinations import DESIGN_KEY
from .member_forces import KEY as MEMBERS_KEY
from .rc_beams import JOINTS_KEY, KEY as BEAMS_KEY
from .rc_columns import AXES, AXIAL_LIMIT, CHECK, ERROR, FILE, KEY, MINIMUM, NONE, SWAY_LIMIT, TIES
from .rc_joints import KEY as JOINT_CHECK_KEY
from .rc_bars import KEY as BARS_KEY
from .rc_sections import PHI_SHEAR


FILE_LABEL = "Required reinforcement of every column"
FIELDS = (("column_bars", "Main bars along each column face, corners included (optional)", "", "number"),)
NAMES = tuple(row[0] for row in FIELDS)
OPTION = "--column-bars"


def present(report):
    return KEY in report and workspace_beam_design.present(report)


def options(values, beams: list) -> list:
    text = values.get("column_bars", "").strip()
    if not text:
        return []
    least, most = BARS_RANGE
    if not text.isascii() or not text.isdigit() or not least <= int(text) <= most:
        raise ValueError(f"The main bars along each column face must be a whole number from {least} to {most}.")
    if not beams:
        raise ValueError("A column design uses the strengths and the bar distance of the beam design. Enter those four "
                         "values as well, or clear the main bars of the columns.")
    return [OPTION, str(int(text))]


def place(report, index):
    member = (report["members"] if "members" in report else report[MEMBERS_KEY])["columns"][index]
    return f'the column at ({member["x_m"]:g}, {member["y_m"]:g}) m'


def largest(block, quantity):
    rows = [(row[quantity]["value"], row["id"], row[quantity]) for row in block["stories"] if row[quantity]]
    return max(rows, key=lambda item: item[0]) if rows else None


def verdict(block):
    counts, section = block["counts"], block["section"]
    size = f'{section["width_x_mm"]:g} × {section["depth_y_mm"]:g} mm'
    weak = sum(1 for row in block["columns"] if not row["adequate"])
    if weak:
        notes = [f'<span class="status exceeded">{weak} of {counts["columns"]} columns need a larger section</span>']
    else:
        notes = [f'<span class="status within">Every column works as a {size} section</span>']
    if counts["above_splice_ratio"]:
        notes.append(f'<span class="status review">{counts["above_splice_ratio"]} above {SPLICE_RATIO * 100:g} % steel</span>')
    return f'<p class="drift-summary">{"".join(notes)}</p>'


def steel_sentence(report, block):
    found = largest(block, "steel_mm2")
    if not found:
        return ""
    value, story, entry = found
    minimum = block["values"]["least_steel_mm2"]
    if entry["governed_by"] == MINIMUM:
        used = max((row["steel_mm2"] for row in block["stories"] if row["steel_mm2"]), key=lambda row: row["utilization"])
        title = next(row["id"] for row in block["stories"] if row["steel_mm2"] is used)
        return (f' None needs more main bars than the minimum of <strong>{minimum:,.0f} mm²</strong> '
                f'({STEEL_RATIO[0] * 100:g} % of the section). With that steel the hardest-worked column uses '
                f'<strong>{used["utilization"] * 100:.0f} %</strong> of its strength: {place(report, used["member"])} in story '
                f'{escape(title)}, under {escape(workspace_beam_design.formulas(report)[used["combination"]])}.')
    return (f' The most main steel is <strong>{value:,.0f} mm²</strong> ({entry["ratio"] * 100:.2f} % of the section), in '
            f'{place(report, entry["member"])} of story {escape(story)}, at its {entry["location"]}, under '
            f'{escape(workspace_beam_design.formulas(report)[entry["combination"]])}'
            + (', where the axial force alone sets it.' if entry["governed_by"] == AXIAL_LIMIT else "."))


def tie_sentence(report, block):
    found = largest(block, "ties_mm2_per_m")
    if not found or found[0] <= 0:
        return " No column needs ties for shear; the spacing limits below still apply."
    value, story, entry = found
    where = f'in {place(report, entry["member"])} of story {escape(story)}, along {entry["direction"].upper()}'
    if entry["governed_by"] == TIES:
        return (f' No column needs more ties for shear than the minimum of <strong>{value:,.0f} mm²/m</strong>, asked for '
                'wherever the shear passes half of what the concrete carries.')
    return (f' The most ties are <strong>{value:,.0f} mm²/m</strong>, {where}, under '
            f'{escape(workspace_beam_design.shear_formulas(report)[entry["combination"]])}.')


def slender_sentence(block):
    counts, limit = block["counts"], block["slenderness"]["limit"]
    if not counts["slender"]:
        return (f' No column is slender: k·l<sub>u</sub>/r stays within {limit:g} everywhere, so no moment is raised for the '
                'bending of the column itself.')
    raised = max(value for row in block["stories"] for value in row["magnification"].values())
    many = f'{counts["slender"]} column{"s are" if counts["slender"] != 1 else " is"}'
    return (f' {many} slender (k·l<sub>u</sub>/r above {limit:g}), so Windforma raised their moments, by a factor of up to '
            f'<strong>{raised:.2f}</strong>.')


def special(block):
    return block["ties"].get("frame_rules", {}).get("system") == SPECIAL


def reading(report, block):
    counts, most = block["counts"], round(block["values"]["most_steel_mm2"] / block["section"]["gross_mm2"] * 100, 6)
    weak = sum(1 for row in block["columns"] if not row["adequate"])
    if weak:
        parts = []
        if counts["flexure_inadequate"]:
            parts.append(f'{counts["flexure_inadequate"]} would need more than {most:g} % of main steel, the most '
                         f'{"KDS 14 20 80, 4.5.3 (1)" if special(block) else "KDS 14 20 20, 4.3.2 (1)"} allows')
        if counts["shear_inadequate"]:
            parts.append(f'{counts["shear_inadequate"]} would need ties that carry more shear than KDS 14 20 22, 4.3.4 (9) allows')
        if counts["unstable"]:
            parts.append(f'{counts["unstable"]} would have their moments raised by more than '
                         f'{block["slenderness"]["second_order_limit"]:g} times, the most KDS 14 20 20, 4.4.2 (2) allows')
        text = (f'<p><strong>{weak} of {counts["columns"]} columns do not work with this section</strong>: ' + "; ".join(parts)
                + '. Make the columns larger, or raise the concrete strength, and run again.')
    else:
        text = f'<p>Every one of the {counts["columns"]} columns carries its axial force, bending and shear.'
    text += steel_sentence(report, block) + tie_sentence(report, block) + slender_sentence(block)
    if counts["above_splice_ratio"]:
        text += (f' {counts["above_splice_ratio"]} column{"s need" if counts["above_splice_ratio"] != 1 else " needs"} more than '
                 f'{SPLICE_RATIO * 100:g} % of steel: KDS 14 20 20, 4.3.2 (1) does not allow that where the bars are lap spliced.')
    return text + '</p>'


def steel_cell(report, entry):
    if entry is None:
        return '<td>Too small<small>needs a larger section</small></td>'
    if entry["governed_by"] == MINIMUM:
        return (f'<td>{entry["value"]:,.0f}<small>minimum {STEEL_RATIO[0] * 100:g} %, {entry["utilization"] * 100:.0f} % used'
                '</small></td>')
    return (f'<td>{entry["value"]:,.0f}<small>{entry["ratio"] * 100:.2f} %, '
            f'{escape(workspace_beam_design.formulas(report)[entry["combination"]])}</small></td>')


def tie_cell(report, entry):
    if entry["governed_by"] == NONE:
        return '<td>None</td>'
    reason = "minimum" if entry["governed_by"] == TIES else workspace_beam_design.shear_formulas(report)[entry["combination"]]
    return f'<td>{entry["value"]:,.0f}<small>{escape(reason)}</small></td>'


def larger(values):
    return max(AXES, key=lambda axis: values[axis])


def story_table(report, block):
    flagged = any(row["inadequate"] for row in block["stories"])
    rows = []
    for row in reversed(block["stories"]):
        axis = larger(row["slenderness"])
        index = row["stability_index"][larger(row["stability_index"])]
        raised = max(row["magnification"].values())
        extra = f'<td>{f"""{row["inadequate"]} too small""" if row["inadequate"] else "None"}</td>' if flagged else ""
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{steel_cell(report, row["steel_mm2"])}'
                    f'{tie_cell(report, row["ties_mm2_per_m"])}<td>{index:.3f}<small>'
                    f'{"sways" if any(row["sway"].values()) else "does not sway"}</small></td>'
                    f'<td>{row["slenderness"][axis]:.1f}<small>{"slender" if any(row["slender"].values()) else "not slender"}'
                    f'</small></td><td>{f"× {raised:.2f}" if raised > 1 else "Not raised"}</td>{extra}</tr>')
    head = '<th scope="col">Columns to review</th>' if flagged else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Largest required column reinforcement of every story"
      tabindex="0"><table><thead><tr><th scope="col">Story</th><th scope="col">Main bars (mm²)</th>
      <th scope="col">Ties (mm²/m)</th><th scope="col">Stability index Q</th><th scope="col">Slenderness</th>
      <th scope="col">Moments</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def basis(block):
    inputs, section, values, slender = block["inputs"], block["section"], block["values"], block["slenderness"]
    depth = section["effective_depth_mm"]
    facts = (
        ("Section", f'{section["width_x_mm"]:g} mm along X × {section["depth_y_mm"]:g} mm along Y · {section["bars"]} equal bars, '
                    f'{inputs["bars_per_face"]} along each face'),
        ("Materials", f'f<sub>ck</sub> {inputs["concrete_strength_mpa"]:g} MPa · f<sub>y</sub> {inputs["rebar_yield_mpa"]:g} MPa · '
                      f'f<sub>yt</sub> {inputs["stirrup_yield_mpa"]:g} MPa · bar centre {inputs["bar_centre_mm"]:g} mm'),
        ("Main steel allowed", f'{values["least_steel_mm2"]:,.0f} to {values["most_steel_mm2"]:,.0f} mm² · '
                               f'{values["splice_steel_mm2"]:,.0f} mm² where bars are lap spliced'),
        ("Largest axial force φP<sub>n,max</sub>", f'{values["axial_limit_least_n"] / 1000:,.0f} kN with the least steel · '
                                                   f'{values["axial_limit_most_n"] / 1000:,.0f} kN with the most'),
        ("Effective depth in shear", f'{depth["x"]:,.1f} mm along X · {depth["y"]:,.1f} mm along Y'),
        ("Stiffness for the sway check", f'{slender["column_stiffness_share"]:g} I<sub>g</sub> columns · '
                                         f'{slender["beam_stiffness_share"]:g} I<sub>g</sub> beams · E<sub>c</sub> '
                                         f'{values["elastic_modulus_mpa"] / 1000:.1f} GPa'),
        *seismic_facts(block),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def seismic_facts(block):
    rules = block["ties"].get("frame_rules")
    if not rules:
        return ()
    if special(block):
        return (("Special moment frame", f'{rules["code"]}, 4.5 · at most 6 % of steel · hoops no further apart than '
                                         f'{rules["hoop_spacing_limit_mm"]:g} mm over {rules["hoop_zone_length_mm"]:,.0f} mm at each end'),)
    return (("Intermediate moment frame", f'{rules["code"]}, 4.3 · shear with {rules["seismic_shear_multiple"]:.1f}E · hoops no '
                                          f'further apart than {rules["hoop_spacing_limit_mm"]:g} mm over '
                                          f'{rules["hoop_zone_length_mm"]:,.0f} mm at each end'),)


def tie_rules(block):
    ties = block["ties"]
    rules = ties.get("frame_rules")
    text = f'''<p><strong>Tie spacing.</strong> Whatever the shear asks for, {ties["code"]}, {ties["clause"]} keeps the ties no
      further apart than {ties["spacing_bar_diameters"]:g} main bar diameters, {ties["spacing_tie_diameters"]:g} tie diameters
      or {ties["spacing_limit_mm"]:g} mm, half the smaller column width (that last limit need not go below
      {ties["never_below_mm"]:g} mm), whichever is least. Where the table asks for ties in shear, they also stay within half
      the effective depth.</p>'''
    if special(block):
        return text + f'''<p><strong>Special moment frame.</strong> The ties above are for the forces of the analysis and are only the
      first step. {rules["code"]}, 4.5 asks for far more: ties for the shear when the columns or beams reach the strength of their
      bars, and enough of them to hold the concrete core together. The bar arrangement below gives the ties to build.</p>'''
    if rules:
        text += f'''<p><strong>Intermediate moment frame.</strong> {rules["code"]}, 4.3 asks two more things of these columns.
      <strong>Shear</strong> is taken with the earthquake load doubled ({rules["shear_clause"]}). <strong>Hoops</strong>:
      over {rules["hoop_zone_length_mm"]:,.0f} mm at each end of the column, no further apart than
      {rules["hoop_spacing_limit_mm"]:g} mm, {rules["hoop_spacing_bar_diameters"]:g} diameters of the thinnest main bar or
      {rules["hoop_spacing_tie_diameters"]:g} hoop diameters, whichever is least, with the first hoop within half that
      spacing of the joint ({rules["hoop_clause"]}).</p>'''
    return text


def scope(report):
    seismic = DESIGN_KEY not in report
    beams = ""
    raised = max(value for row in report[KEY]["stories"] for value in row["sway_factor"].values())
    if JOINTS_KEY in report[BEAMS_KEY]:
        beams = (' The beams above carry the end moments raised for sway, as 4.4.7 (5) asks.'
                 if any(max(row["sway_factor"].values()) > 1 for row in report[BEAMS_KEY][JOINTS_KEY]["stories"]) else "")
    elif raised > 1:
        beams = (f' <strong>The beams are not raised with the columns</strong>: 4.4.7 (5) asks for beams that carry the raised '
                 f'end moments of the columns, up to × {raised:.2f} here, and the beam reinforcement above does not include that.')
    if not seismic:
        return beams + ' The seismic detailing of KDS 14 20 80 is not included.'
    if "frame_rules" not in report[KEY]["ties"]:
        return beams + (' KDS 41 17 00, 9.5.1 asks for columns stronger than the beams in intermediate and special moment frames, '
                        'not in an ordinary one.')
    if JOINT_CHECK_KEY in report:
        return beams + ' Whether the columns are stronger than the beams (KDS 41 17 00, 9.5.1) is compared under the joints below.'
    return beams + (' <strong>Whether the columns are stronger than the beams is not compared</strong> (KDS 41 17 00, 9.5.1): this '
                    'result was saved before Windforma checked the joints. Analyse again to include it.')


def bars_left_out(report):
    return "" if BARS_KEY in report else ("the number and size of the bars beyond their area, whether they fit between each other, "
                                          "splices, ")


def joints_left_out(report):
    return "" if JOINT_CHECK_KEY in report else "the beam-column joints, "


def design_section(report):
    if not present(report):
        return ""
    block = report[KEY]
    limit = block["slenderness"]
    return f'''<section class="diagnostics load-combinations column-design" aria-labelledby="columns-heading">
      <h2 id="columns-heading">Column reinforcement</h2>
      {verdict(block)}
      <div class="panel padded reading-panel">{reading(report, block)}</div>
      <p>A column is pressed by the weight above it and bent by the beams, the wind or an earthquake, often in both plan
      directions at once. Windforma finds the least area of <strong>main bars</strong>, the upright bars, with which every
      column carries all of that together, by KDS 14 20 20. <strong>Ties</strong> are the closed bars around the main bars:
      their value is the area of the legs that cross the column in one direction, per metre of height, by KDS 14 20 22.
      The <strong>stability index</strong> says how much the weight pushes a leaning story further over: above
      {SWAY_LIMIT:g} the story counts as one that sways. <strong>Slenderness</strong>, k·l<sub>u</sub>/r, compares the free height of a column
      with its thickness: above {limit["limit"]:g} the column bends enough for its moments to be raised. Each value is the
      largest of its story.</p>
      {story_table(report, block)}
      <div class="panel padded">{basis(block)}</div>
      {tie_rules(block)}
      <p class="assumptions">Every column is checked at its top and its bottom, at the beam centre lines, for each load
      combination with its live loads present and absent and the earthquake in both senses, always taking the axial force and
      the two moments of the same loading. The strength follows from equilibrium and strain compatibility of the whole section
      with a neutral axis at any angle, the stress block of KDS 14 20 20, 4.1.1 and the reduction factors for tied columns of
      KDS 14 20 10, 4.2.3; the axial force stays within {AXIAL_SHARE:g} of the squash strength (Eq. (4.1-17)). The bars are
      equal and evenly spaced. Slenderness follows 4.4: the stability index of Eq. (4.4-3) from the frame solved again with the
      reduced stiffness of 4.4.4 (2), the moments raised by Eq. (4.4-13) for sway and Eq. (4.4-5) for the bending of the column,
      with the least favourable shape of the moment diagram, and the least eccentricity of Eq. (4.4-10) about one axis at a
      time. The effective length factor of a story that sways comes from the usual alignment equation, with a restraint ratio
      of {limit["base_restraint"]:g} at the fixed base. Where the analysis itself includes P-Δ, that effect is counted twice, on
      the safe side. Shear is checked along X and along Y one at a time, with the axial force of the same loading: the concrete
      by Eq. (4.2-2) in compression and Eq. (4.2-6) in tension, the ties by Eq. (4.3-3), φ {PHI_SHEAR:g}. Not included:
      {bars_left_out(report)}{joints_left_out(report)}torsion,
      and shear in both directions at once.{scope(report)} The limits of the load combinations and of the beam reinforcement above
      apply here too.</p></section>'''


def facts_row(report):
    if not present(report):
        return None
    block = report[KEY]
    return ("Column design", f'{block["section"]["bars"]} main bars, {block["inputs"]["bars_per_face"]} along each face · materials '
                             'of the beam design')


def check_item(report):
    if CHECK not in report["checks"] or not present(report):
        return None
    return (CHECK, "Column design strength",
            'For the governing load of every column, an independent integration of the section over the outline of its compressed '
            'concrete gives the same axial force and moments as the design. Largest difference, as a share of the strength of '
            f'the plain section, {report["errors"][ERROR]:.1e}.')
