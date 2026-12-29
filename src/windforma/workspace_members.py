"""Present the seismic member forces of a response spectrum result, a record or a suite of records."""

from html import escape

from .load_combinations import KEY as GRAVITY_KEY
from .member_forces import AMPLIFIED_PART, COMBINED_CATEGORIES, EACH_DIRECTION, HUNDRED_THIRTY, KEY, ORTHOGONAL_SHARE, PEAK, SRSS, history_rows
from .seismic_design import KEY as DESIGN_KEY


MEMBER_FILE = "member-forces.csv"
QUANTITIES = (("columns", "axial_n", "Column axial force", "kN"), ("columns", "moment_nm", "Column moment", "kN·m"),
              ("columns", "shear_n", "Column shear", "kN"), ("beams", "moment_nm", "Beam moment", "kN·m"),
              ("beams", "shear_n", "Beam shear", "kN"))
RULE_NAMES = {EACH_DIRECTION: "each direction on its own", HUNDRED_THIRTY: "100 % + 30 %", SRSS: "SRSS"}


def block(report):
    code = report.get(DESIGN_KEY)
    return code.get(KEY) if code else None


def column_place(report, index):
    column = report[KEY]["columns"][index]
    return f'x {column["x_m"]:g} m, y {column["y_m"]:g} m'


def largest_column(members, rule):
    rows = [(row["columns"]["axial_n"][rule]["value"], row["id"], row["columns"]["axial_n"][rule]["member"])
            for row in members["stories"]]
    return max(rows)


def reading(report, members):
    rule, category = members["governing_rule"], members["seismic_design_category"]
    clause = f'KDS 41 17 00:2022 §{members["clause"]}'
    if len(members["directions"]) == 1:
        asked = ("100 % of one direction together with 30 % of the other" if category in COMBINED_CATEGORIES else
                 "the force along each direction on its own, whichever is worse for the member")
        return (f'<p><strong>The earthquake acts along {members["directions"][0].upper()} only.</strong> The members of the other direction are '
                f'not designed for an earthquake. In seismic design category {escape(category)}, {clause} asks for {asked}: enter both directions '
                'and run again.</p>')
    alone, story, index = largest_column(members, EACH_DIRECTION)
    if rule == EACH_DIRECTION:
        return (f'<p>In seismic design category {escape(category)} the earthquake is applied along X and along Y separately, '
                f'and each member takes the larger of the two ({clause}). The column lines of this frame are parallel to '
                'the two axes, so the plan is not of the non-parallel type H-5 of Table 5.3-1 that would ask for more. The '
                f'largest column axial force is <strong>{alone / 1000:,.0f} kN</strong>, in story {escape(story)} at '
                f'{column_place(report, index)}.</p>')
    both, story_both, index_both = largest_column(members, rule)
    rise = both / alone - 1
    return (f'<p>In seismic design category {escape(category)} a member feels both directions at once ({clause}). Windforma '
            f'adds 100 % of the force from one direction to {ORTHOGONAL_SHARE * 100:g} % of the force from the other, and '
            f'takes the larger of the two sums. The largest column axial force rises from {alone / 1000:,.0f} kN, with '
            f'each direction on its own, to <strong>{both / 1000:,.0f} kN</strong> ({rise * 100:+.0f} %), in story '
            f'{escape(story_both)} at {column_place(report, index_both)}.</p>')


def story_table(report, members, label="Largest design member forces of every story"):
    rule = members["governing_rule"]
    rows = []
    for row in reversed(members["stories"]):
        cells = [f'{row[kind][quantity][rule]["value"] / 1000:,.0f}' for kind, quantity, _, _ in QUANTITIES]
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    heads = "".join(f'<th scope="col">{label} ({unit})</th>' for _, _, label, unit in QUANTITIES)
    return f'''<div class="panel table-scroll" role="region" aria-label="{label}"
      tabindex="0"><table><thead><tr><th scope="col">Story</th>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def table_note(members):
    rule = members["governing_rule"]
    factors = members["force_factor"]
    factor = ", ".join(f'{axis.upper()} {value:.4g}' for axis, value in factors.items())
    torsion = "amplified by A<sub>x</sub>" if members["torsion"] == AMPLIFIED_PART else "as listed above"
    other = ""
    if rule == HUNDRED_THIRTY:
        other = (' The code also allows the SRSS of the two directions, §8.1.3.3 ②; the file below lists it for every member '
                 'next to the 100 % + 30 % value.')
    return (f'Each value is the largest of its kind among the members of that story, by {RULE_NAMES[rule]}. A design force '
            f'is the combined modal force × I<sub>E</sub> / R × C<sub>m</sub> ({factor}), plus the force from the '
            f'accidental torsion, {torsion}, always added on the unfavourable side. A column moment is the larger end '
            f'moment about either axis.{other}')


def gravity(report):
    if GRAVITY_KEY in report:
        return 'They are combined with the gravity loads in <a href="#combinations-heading">the next section</a>.'
    return ('Gravity loads and their load combinations, which KDS 41 17 00 §8.1.2 takes from the design load code, are not '
            'included: enter a live load under the design values to add them.')


def members_section(report):
    members = block(report)
    if not members:
        return ""
    return f'''<section class="diagnostics member-forces" aria-labelledby="members-heading">
      <h2 id="members-heading">Seismic member forces in two directions</h2>
      <div class="panel padded reading-panel">{reading(report, members)}</div>
      <p>{table_note(members)}</p>
      {story_table(report, members)}
      <p class="assumptions">These are the forces of the earthquake alone, without sign: a combined peak has no sense, so
      each force is to be taken in whichever sense governs. {gravity(report)} The special seismic load of §8.1.2.3 is not
      included. The force of every column and beam end is read from
      OpenSees mode by mode; for every mode and every torsion case the column forces of each story are checked to balance
      the floor forces above, in shear, torsion and overturning. The modes of one direction are combined by the rule of the
      analysis before the two directions are combined. Components are combined one by one, so the axial force and the
      moments in a row need not occur at the same moment.</p></section>'''


def history_section(report):
    forces = report.get(KEY)
    if not forces:
        return ""
    members = {"governing_rule": PEAK, "stories": history_rows(forces)}
    axial, story, index = largest_column(members, PEAK)
    return f'''<section class="diagnostics member-forces" aria-labelledby="members-heading">
      <h2 id="members-heading">Largest member forces</h2>
      <p>The largest force of each kind that a column or a beam of the story carries at any instant of the record. The
      values are elastic, as the analysis is, and without sign. The largest column axial force is
      <strong>{axial / 1000:,.0f} kN</strong>, in story {escape(story)} at {column_place(report, index)}. A design takes
      the mean or the largest of several records and reduces it by the factor of the structural system: run a suite of
      at least three records with design values for the design member forces and their combination with gravity
      loads.</p>
      {story_table(report, members, "Largest member forces of every story during the record")}
      <p class="assumptions">These are the forces of the earthquake alone. The force of every column and beam end
      follows from the displacements and the rotation of the floors at every analysis step, through the member forces
      that OpenSees finds for each vibration shape of the floors. The largest values are then compared with the envelope
      that OpenSees itself records in every member during the run. A column moment is the larger end moment about either
      axis; a beam moment the largest of its two ends and its midspan. The values of a row need not occur at the same
      instant.</p></section>'''


def suite_reading(summary, members):
    design = summary[DESIGN_KEY]
    count = len(summary["records"])
    twice = ", the larger of its two runs" if summary["statistic"].get("components_exchanged") else ""
    rule = (f'the <strong>mean of the {count} peaks</strong>' if members["statistic"] == "mean"
            else f'the <strong>largest of the {count} peaks</strong>')
    corrections = {axis: row["correction_factor"] for axis, row in design["directions"].items()}
    text = (f'<p>Each record gives every column and beam the largest force it carries at any instant{twice}. The value of '
            f'the suite is {rule} (KDS 41 17 00:2022 §7.3.4.1). The design force is that value × I<sub>E</sub> / R, '
            f'{design["force_factor"]:.4g}, and × C<sub>m</sub> where the base shear of the records falls short of 85 % of '
            f'the equivalent static base shear (§{members["clause"]}). ')
    if len(corrections) == 2:
        listed = " and ".join(f'{value:.4g} along {axis.upper()}' for axis, value in corrections.items())
        text += ('Both components shake the frame at the same time, so a member force already holds both directions and no '
                 f'100 % + {ORTHOGONAL_SHARE * 100:g} % rule is added. C<sub>m</sub> is {listed}; Windforma does not split a '
                 f'member force by the component that causes it, so every member takes the larger, '
                 f'{members["correction_factor"]:.4g}: the whole factor is {members["force_factor"]:.4g}. ')
    else:
        text += (f'The records act along {members["directions"][0].upper()} only, with C<sub>m</sub> '
                 f'{members["correction_factor"]:.4g}: the whole factor is {members["force_factor"]:.4g}. KDS asks for the '
                 'direction that gives each member its largest effect, so enter both directions to check that. ')
    axial, story, index = largest_column(members, members["governing_rule"])
    return (text + f'The largest design column axial force is <strong>{axial / 1000:,.0f} kN</strong>, in story '
            f'{escape(story)} at {column_place(summary, index)}.</p>')


def suite_note(members):
    torsion = "amplified by A<sub>x</sub>" if members["torsion"] == AMPLIFIED_PART else "as listed above"
    one = "" if len(members["directions"]) == 1 else " of the direction that adds more"
    return (f'Each value is the largest of its kind among the members of that story. A design force is the value of the '
            f'suite × {members["force_factor"]:.4g}, plus the force from the accidental torsion{one}, {torsion}, always '
            'added on the unfavourable side. A column moment is the larger end moment about either axis; a beam moment '
            'the largest of its two ends and its midspan.')


def suite_section(summary):
    members = block(summary)
    if not members:
        return ""
    both = ""
    if len(members["directions"]) == 2:
        both = (' KDS does not say how the accidental eccentricities of two directions enter when both components act at '
                'once: Windforma moves the force of one direction at a time and gives each member the larger of the two '
                'effects. Nor does it say which C<sub>m</sub> a force caused by both components takes: the larger one '
                'keeps the base shear of both directions at or above 85 % of the static one.')
    return f'''<section class="diagnostics member-forces" aria-labelledby="members-heading">
      <h2 id="members-heading">Seismic member forces</h2>
      <div class="panel padded reading-panel">{suite_reading(summary, members)}</div>
      <p>{suite_note(members)}</p>
      {story_table(summary, members)}
      <p class="assumptions">These are the forces of the earthquake alone, without sign: each force is to be taken in
      whichever sense governs. {gravity(summary)} The special seismic load of §8.1.2.3 is not included. In every record
      the force of every column and beam end follows from the motion of the floors at every analysis step and is compared
      with the envelope that OpenSees records in that member during the run. Components are treated one by one, so the
      axial force and the moments in a row need not occur at the same instant or in the same record.{both}</p></section>'''
