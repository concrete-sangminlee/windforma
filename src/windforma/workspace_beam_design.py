"""Present the required reinforcement of the concrete beams of a frame analysis."""

from html import escape

from .load_combinations import DESIGN_KEY, KEY as GRAVITY_KEY, SEISMIC, formula
from .member_forces import KEY as MEMBERS_KEY
from .rc_beams import (
    BOTTOM, CHECK, ERROR, FIFTH_OF_LARGEST, FILE, FLOOR_NAMES, HALF_OF_TOP, JOINTS_KEY, KEY, QUARTER_OF_LARGEST, RULES_KEY, SPECIAL,
    THIRD_OF_TOP, TOP,
)
from .rc_columns import KEY as COLUMNS_KEY, SWAY_LIMIT
from .rc_joints import KEY as JOINT_CHECK_KEY
from .rc_bars import KEY as BARS_KEY
from .rc_sections import CRACKING_MULTIPLE, PHI_SHEAR, PHI_TENSION, ROOT_LIMIT_MPA
from .seismic_design import KEY as SEISMIC_KEY, beam_rules
from .workspace_combinations import placed, staged


FILE_LABEL = "Required reinforcement of every beam"
PLACES = {"start": "at its start", "end": "at its end", "midspan": "at midspan"}
FIELDS = (
    ("concrete_strength", "Concrete strength f_ck (MPa, optional)", "", "number"),
    ("rebar_yield", "Yield strength of the main bars f_y (MPa)", "", "number"),
    ("stirrup_yield", "Yield strength of the stirrups f_yt (MPa)", "", "number"),
    ("bar_centre", "Concrete face to centre of the main bars (mm)", "", "number"),
)
NAMES = tuple(row[0] for row in FIELDS)
OPTIONS = ("--concrete-strength", "--rebar-yield", "--stirrup-yield", "--bar-centre")
FLOORS = {THIRD_OF_TOP: "⅓ of the top strength here", FIFTH_OF_LARGEST: "⅕ of the largest strength at a column",
          HALF_OF_TOP: "½ of the top strength here", QUARTER_OF_LARGEST: "¼ of the largest strength at a column"}
WORDS = {1.0 / 2.0: "half", 1.0 / 3.0: "a third", 1.0 / 4.0: "a quarter", 1.0 / 5.0: "a fifth"}
FACE_OF = {"top_steel_mm2": TOP, "bottom_steel_mm2": BOTTOM}


def present(report):
    if KEY not in report:
        return False
    return DESIGN_KEY in report or (DESIGN_KEY in report.get(SEISMIC_KEY, {}) and MEMBERS_KEY in report
                                    and GRAVITY_KEY in report)


def options(values, combined: bool, system=None) -> list:
    entered = [values.get(name, "").strip() for name in NAMES]
    if not any(entered):
        return []
    if not all(entered):
        raise ValueError("A beam design needs all four entries: the concrete strength, the two yield strengths and the "
                         "distance to the bar centre. Enter all four, or clear all four.")
    if not combined:
        raise ValueError("A beam design sizes the beams for the load combinations. Enter the live load of the floors and "
                         "the multiplier of the wind loads as well." if system is None else
                         "A beam design sizes the beams for the load combinations. Choose the structural system and the "
                         "seismic class and enter the live load of the floors as well.")
    if system is not None:
        try:
            beam_rules(system)
        except ValueError as error:
            raise ValueError(f"{error}: clear its four entries.") from error
    result = []
    for option, (_, label, _, _), text in zip(OPTIONS, FIELDS, entered, strict=True):
        try:
            value = float(text)
        except ValueError as error:
            raise ValueError(f"Enter a number for: {label.split(' (')[0].lower()}.") from error
        result += [option, str(value)]
    return result


def combinations(report):
    return (report if DESIGN_KEY in report else report[SEISMIC_KEY])[DESIGN_KEY]["combinations"]


def formulas(report):
    return {row["equation"]: row["formula"] for row in combinations(report)}


def shear_formulas(report):
    rules = report[KEY].get(RULES_KEY)
    if not rules:
        return formulas(report)
    multiple = rules["seismic_shear_multiple"]
    return {row["equation"]: formula({case: factor * multiple if case == SEISMIC else factor
                                      for case, factor in row["factors"].items()}) for row in combinations(report)}


def cause(report, block, quantity, entry):
    if quantity not in FACE_OF:
        return shear_formulas(report)[entry["combination"]]
    rule = block["beams"][entry["member"]]["flexure"][entry["location"]][FACE_OF[quantity]]["governed_by"]
    return FLOORS[rule] if rule in FLOORS else formulas(report)[entry["combination"]]


def place(report, index):
    member = (report["members"] if "members" in report else report[MEMBERS_KEY])["beams"][index]
    (x0, y0), (x1, y1) = member["start_xy_m"], member["end_xy_m"]
    return f'the {member["direction"].upper()} beam from ({x0:g}, {y0:g}) to ({x1:g}, {y1:g}) m'


def largest(block, quantity):
    rows = [(row[quantity]["value"], row["id"], row[quantity]) for row in block["stories"] if row[quantity]]
    return max(rows, key=lambda item: item[0]) if rows else None


def steel_sentence(report, block, quantity, label):
    found = largest(block, quantity)
    if not found or found[0] <= 0:
        return f' No beam needs {label} steel.'
    value, story, entry = found
    section = block["section"]
    share = value / (section["width_mm"] * section["effective_depth_mm"]) * 100
    reason = cause(report, block, quantity, entry)
    return (f' The most {label} steel is <strong>{value:,.0f} mm²</strong> ({share:.2f} % of b·d), in story {escape(story)} at '
            f'{place(report, entry["member"])}, {PLACES[entry["location"]]}, '
            f'{"set by" if reason in FLOORS.values() else "under"} {escape(reason)}.')


def stirrup_sentence(report, block):
    found = largest(block, "stirrups_mm2_per_m")
    minimum = block["values"]["minimum_stirrups_mm2_per_m"]
    if not found or found[0] <= 0:
        return ' No beam needs stirrups for strength or as a minimum.'
    value, story, entry = found
    if value <= minimum * (1 + 1e-9):
        return (f' No beam needs more stirrups than the minimum of <strong>{minimum:,.0f} mm²/m</strong>, which the code '
                'asks for wherever the shear passes half of what the concrete carries.')
    return (f' The most stirrup steel is <strong>{value:,.0f} mm²/m</strong>, in story {escape(story)} at '
            f'{place(report, entry["member"])}, {PLACES[entry["location"]]}, under '
            f'{escape(shear_formulas(report)[entry["combination"]])}; the minimum is {minimum:,.0f} mm²/m.')


def system_name(block):
    return "special moment frame" if block[RULES_KEY]["system"] == SPECIAL else "intermediate moment frame"


def floors_sentence(block):
    if RULES_KEY not in block:
        return ""
    rules = [entry["governed_by"] for row in block["beams"] for faces in row["flexure"].values() for entry in faces.values()]
    chosen = block[RULES_KEY]
    third, fifth = (rules.count(name) for name in FLOOR_NAMES[chosen["system"]])
    at_column, everywhere = (WORDS[chosen[key]] for key in ("bottom_share_at_joint", "share_anywhere"))
    if not third + fifth:
        return f" The strength floors of the {system_name(block)} raise no steel area here."
    return (f' The strength floors of the {system_name(block)} set the steel at {third + fifth} of the {len(rules)} '
            f'checked faces: at {third} the bottom steel at a column is {at_column} of the strength of the top steel there, and '
            f'at {fifth} the steel is {everywhere} of the largest strength at either column.')


def swaying(block):
    return [row["id"] for row in block[JOINTS_KEY]["stories"] if max(row["sway_factor"].values()) > 1]


def listed(names):
    names = [escape(name) for name in names]
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def raise_sentence(report, block):
    if JOINTS_KEY not in block:
        return ""
    stories = swaying(block)
    if not stories:
        return " No story sways enough to raise the column moments that the beams have to carry."
    index, location, entry = max(((index, location, entry) for index, row in enumerate(block["beams"])
                                  for location, faces in row["flexure"].items() for entry in faces.values()),
                                 key=lambda item: item[2]["sway_raise_nm"])
    if not entry["sway_raise_nm"]:
        return ""
    share = entry["sway_raise_nm"] / (entry["moment_nm"] - entry["sway_raise_nm"]) * 100
    many = f'Story {listed(stories)} sways' if len(stories) == 1 else f'Stories {listed(stories)} sway'
    text = (f' {many} enough for the weight to bend the leaning columns further, and the beams at those columns carry that as '
            f'well: up to <strong>{entry["sway_raise_nm"] / 1000:,.1f} kN·m</strong> more, {share:.1f} % on top, in '
            f'{place(report, index)}, {PLACES[location]}, under {escape(formulas(report)[entry["combination"]])}.')
    beyond = block[JOINTS_KEY]["beyond_limit"]
    if beyond:
        text += (f' <strong>In story {listed(beyond)} the raise passes × {block[JOINTS_KEY]["raise_limit"]:g}</strong>, the most '
                 'KDS 14 20 20, 4.4.2 (2) allows. The beams were sized with that limit, so make the columns stiffer first and '
                 'run again.')
    return text


def verdict(block):
    counts, section = block["counts"], block["section"]
    size = f'{section["width_mm"]:g} × {section["depth_mm"]:g} mm'
    weak = sum(1 for row in block["beams"] if not row["adequate"])
    notes = []
    if weak:
        notes.append(f'<span class="status exceeded">{weak} of {counts["beams"]} beams need a larger section</span>')
    else:
        notes.append(f'<span class="status within">Every beam works as a {size} section</span>')
    if counts["deep"]:
        notes.append(f'<span class="status review">{counts["deep"]} deep beam{"s" if counts["deep"] != 1 else ""} outside '
                     'this check</span>')
    beyond = block.get(JOINTS_KEY, {}).get("beyond_limit")
    if beyond:
        notes.append(f'<span class="status exceeded">Story {listed(beyond)} sways too much</span>')
    return f'<p class="drift-summary">{"".join(notes)}</p>'


def reading(report, block):
    counts = block["counts"]
    weak = sum(1 for row in block["beams"] if not row["adequate"])
    if weak:
        parts = []
        if counts["flexure_inadequate"]:
            parts.append(f'{counts["flexure_inadequate"]} in bending, where tension steel alone cannot reach the moment '
                         f'within the strain limit of KDS 14 20 20, 4.1.2 (5)')
        if counts["shear_inadequate"]:
            parts.append(f'{counts["shear_inadequate"]} in shear, where the stirrups would have to carry more than '
                         'KDS 14 20 22, 4.3.4 (9) allows')
        text = (f'<p><strong>{weak} of {counts["beams"]} beams cannot carry their forces with this section</strong>: '
                + "; ".join(parts) + '. Make the beams deeper or wider, or raise the concrete strength, and run again.')
    else:
        text = (f'<p>Every one of the {counts["beams"]} beams carries its bending and its shear with tension steel and '
                'stirrups alone.')
    text += steel_sentence(report, block, "top_steel_mm2", "top")
    text += steel_sentence(report, block, "bottom_steel_mm2", "bottom")
    text += stirrup_sentence(report, block)
    text += floors_sentence(block)
    text += raise_sentence(report, block)
    if counts["deep"]:
        text += (f' {counts["deep"]} beam{"s have" if counts["deep"] != 1 else " has"} a clear span of no more than four '
                 'times the depth. KDS 14 20 20, 4.2.4 calls that a deep beam and designs it another way, so the values '
                 'of those beams are not a design.')
    return text + '</p>'


def cell(report, block, row, quantity):
    entry = row[quantity]
    if entry is None or not entry["value"]:
        return '<td>None</td>'
    return f'<td>{entry["value"]:,.0f}<small>{escape(cause(report, block, quantity, entry))}</small></td>'


def story_table(report, block):
    flagged = any(row["inadequate"] or row["deep"] for row in block["stories"])
    rows = []
    for row in reversed(block["stories"]):
        extra = ""
        if flagged:
            notes = ([f'{row["inadequate"]} too small'] if row["inadequate"] else []) + (
                [f'{row["deep"]} deep'] if row["deep"] else [])
            extra = f'<td>{", ".join(notes) or "None"}</td>'
        cells = "".join(cell(report, block, row, quantity)
                        for quantity in ("top_steel_mm2", "bottom_steel_mm2", "stirrups_mm2_per_m"))
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{cells}{extra}</tr>')
    head = '<th scope="col">Beams to review</th>' if flagged else ""
    return f'''<div class="panel table-scroll" role="region" aria-label="Largest required beam reinforcement of every story"
      tabindex="0"><table><thead><tr><th scope="col">Story</th><th scope="col">Top steel (mm²)</th>
      <th scope="col">Bottom steel (mm²)</th><th scope="col">Stirrups (mm²/m)</th>{head}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>'''


def basis(block):
    inputs, section, values = block["inputs"], block["section"], block["values"]
    facts = (
        ("Section", f'{section["width_mm"]:g} × {section["depth_mm"]:g} mm · effective depth d {section["effective_depth_mm"]:g} mm'),
        ("Concrete", f'f<sub>ck</sub> {inputs["concrete_strength_mpa"]:g} MPa · ε<sub>cu</sub> {values["ultimate_strain"]:.4f} · '
                     f'η {values["eta"]:.3g} · β<sub>1</sub> {values["beta_1"]:.3g}'),
        ("Main bars", f'f<sub>y</sub> {inputs["rebar_yield_mpa"]:g} MPa · ε<sub>y</sub> {values["yield_strain"]:.4f} · '
                      f'tension-controlled from ε<sub>t</sub> {values["tension_controlled_strain"]:.4f}'),
        ("Stirrups", f'f<sub>yt</sub> {inputs["stirrup_yield_mpa"]:g} MPa · minimum {values["minimum_stirrups_mm2_per_m"]:,.0f} '
                     f'mm²/m · spacing up to {values["stirrup_spacing_limit_mm"]:g} mm'),
        ("Cracking moment", f'M<sub>cr</sub> {values["cracking_moment_nm"] / 1000:,.1f} kN·m · minimum design moment '
                            f'{CRACKING_MULTIPLE:g} M<sub>cr</sub> = {CRACKING_MULTIPLE * values["cracking_moment_nm"] / 1000:,.1f} kN·m'),
        ("Most moment with tension steel only", f'{values["flexural_capacity_nm"] / 1000:,.0f} kN·m · with '
                                                f'{values["largest_steel_mm2"]:,.0f} mm² at ε<sub>t</sub> '
                                                f'{values["flexural_minimum_strain"]:.4f}'),
        ("Shear carried by the concrete", f'V<sub>c</sub> {values["concrete_shear_n"] / 1000:,.1f} kN · φV<sub>c</sub> '
                                          f'{PHI_SHEAR * values["concrete_shear_n"] / 1000:,.1f} kN'),
        ("Most shear the stirrups may carry", f'V<sub>s</sub> {values["shear_steel_limit_n"] / 1000:,.0f} kN'),
        ("Strength reduction", f'φ {PHI_TENSION:g} in bending while tension-controlled · φ {PHI_SHEAR:g} in shear'),
        *sway_facts(block),
        *seismic_facts(block),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def sway_facts(block):
    if JOINTS_KEY not in block:
        return ()
    rows = block[JOINTS_KEY]["stories"]
    index = max(max(row["stability_index"].values()) for row in rows)
    raised = max(max(row["sway_factor"].values()) for row in rows)
    stories = swaying(block)
    return (("Column end moments", f'largest Q with wind or earthquake {index:.3f} · '
                                   + (f'raised up to × {raised:.2f} in {len(stories)} stor{"y" if len(stories) == 1 else "ies"}'
                                      if stories else "not raised")),)


def joint_rule(block):
    if JOINTS_KEY not in block:
        return ""
    joints = block[JOINTS_KEY]
    return f'''<p><strong>Beams at columns that sway.</strong> When the wind or an earthquake pushes a story sideways, the
      weight above acts on leaning columns and bends them further. Where the stability index Q of a story passes
      {SWAY_LIMIT:g}, KDS 14 20 20, {joints["clause"]} asks for beams that carry the raised end moments of the columns.
      Windforma raises the wind or earthquake moments of each slender column by 1 / (1 − Q), adds up what that adds above and
      below each joint, and shares it among the beams that meet there by their stiffness. Those values are in the steel
      above, so a moment here can be larger than in the load combinations.</p>'''


def seismic_facts(block):
    rules = block.get(RULES_KEY)
    if not rules:
        return ()
    if rules["system"] == SPECIAL:
        return (("Special moment frame", f'{rules["code"]}, 4.4 · hoops no further apart than {rules["hoop_spacing_limit_mm"]:g} mm over '
                                         f'{rules["hoop_zone_length_mm"]:,.0f} mm from each column face · shear follows from the bars'),)
    return (("Intermediate moment frame", f'{rules["code"]}, 4.3 · shear with {rules["seismic_shear_multiple"]:.1f}E · hoops '
                                          f'no further apart than {rules["hoop_spacing_limit_mm"]:g} mm over '
                                          f'{rules["hoop_zone_length_mm"]:,.0f} mm from each column face'),)


def frame_rules(block):
    rules = block.get(RULES_KEY)
    if not rules:
        return ""
    if rules["system"] == SPECIAL:
        return f'''<p><strong>Special moment frame.</strong> In a strong earthquake the beams of this system are meant to bend beyond the
      strength of their steel without breaking. {rules["code"]}, 4.4 therefore designs their shear for the strength of the bars placed in
      them, not for the forces of the analysis. <strong>The stirrups above are only the first step</strong>: they are for the
      analysed forces, and the bar arrangement below gives the ones to build. The steel areas already keep the bottom strength at
      each column at half of the top strength there, and every section at a quarter of the largest strength at either column
      ({rules["strength_clause"]}).</p>'''
    return f'''<p><strong>Intermediate moment frame.</strong> {rules["code"]}, 4.3 asks three more things of the beams of
      this system, and Windforma applies them. <strong>Shear</strong> is the largest of the combinations with the
      earthquake load doubled ({rules["shear_clause"]}), so the combination under a stirrup value shows
      {rules["seismic_shear_multiple"]:.1f}E. <strong>Strength</strong>: at each column the bottom steel
      gives at least a third of the strength of the top steel there, and at every checked section each face gives at
      least a fifth of the largest strength at either column ({rules["strength_clause"]}). <strong>Hoops</strong>: closed
      stirrups over the first {rules["hoop_zone_length_mm"]:,.0f} mm from each column face, twice the beam depth, the first
      within {rules["first_hoop_within_mm"]:g} mm of the face and the rest no further apart than
      {rules["hoop_spacing_limit_mm"]:g} mm (a quarter of d, at most 300 mm), {rules["hoop_spacing_bar_diameters"]:g}
      diameters of the thinnest main bar or {rules["hoop_spacing_hoop_diameters"]:g} hoop diameters, whichever is least
      ({rules["hoop_clause"]}); along the rest of the beam, stirrups no further apart than
      {rules["stirrup_spacing_limit_mm"]:g} mm, half of d ({rules["stirrup_clause"]}). The two strength floors are worked
      out from the required steel: where you place more top steel at a column than is required, take a third and a
      fifth of its strength again.</p>'''


def named(block):
    return f", or the strength floor of the {system_name(block)} that sets it" if RULES_KEY in block else ""


def partial_live(report):
    return "" if placed(report) else "live loads on whole floors only, and "


def scope(report, block):
    if DESIGN_KEY in report:
        return (', and the seismic detailing of KDS 14 20 80. The limits of the load combinations above apply here too: one '
                f'wind direction, and {partial_live(report)}{dead_load(report)}')
    if RULES_KEY in block and block[RULES_KEY]["system"] == SPECIAL:
        rest = ('. The columns, the joints and the shear at the strength of the bars follow below. The grade of the main bars (KDS 14 20 80, '
                '4.1.5) is not checked: they must be of the seismic grade S of KS D 3504, or be shown by test to match it. Whether the '
                'height of the building is allowed is not checked either.')
    elif RULES_KEY in block:
        left_out = ["the grade of the main bars (4.1.5)", *(() if COLUMNS_KEY in report else ("the columns",)),
                    *(() if JOINT_CHECK_KEY in report else ("the joints (4.3.5)",))]
        rest = (f', and of KDS 14 20 80 {", ".join(left_out)} and the shear from the flexural strength of the bars '
                'placed, which 4.3.3 (2) allows in place of the doubled earthquake load. Whether an intermediate moment frame may be '
                'used for this building is not checked: '
                'KDS 14 20 80, 4.1.1 (4) asks for a special moment frame where the seismic risk is high, and KDS 41 17 00 '
                'limits each system by seismic design category and height.')
    else:
        rest = ('. KDS 14 20 80 has no beam rules for an ordinary moment frame: 4.1.1 (2) sends it to the general concrete '
                'standards used above, with its own general clause 4.1. Whether an ordinary moment frame may be used for '
                'this building is not checked: 4.1.1 (3) and (4) ask for an intermediate or a special moment frame where '
                'the seismic risk is moderate or high, and KDS 41 17 00 limits each system by seismic design category and '
                'height.')
    return f'{rest} The limits of the load combinations above apply here too: {partial_live(report)}{dead_load(report)}'


def design_section(report):
    if not present(report):
        return ""
    block = report[KEY]
    return f'''<section class="diagnostics load-combinations beam-design" aria-labelledby="beams-heading">
      <h2 id="beams-heading">Beam reinforcement</h2>
      {verdict(block)}
      <div class="panel padded reading-panel">{reading(report, block)}</div>
      <p>Windforma sizes the steel of every beam for the load combinations above, by the strength design of
      KDS 14 20 20 for bending and KDS 14 20 22 for shear. <strong>Top steel</strong> resists the moment that stretches
      the top of the beam, which is largest at the columns; <strong>bottom steel</strong> the moment that stretches the
      bottom, largest near midspan. Both are areas of main bars. <strong>Stirrups</strong> are the closed bars around
      the main bars that carry shear: their value is the area of all legs crossing the beam, per metre of its length.
      Each value below is the largest of its story, with the combination that gives it underneath{named(block)}.</p>
      {story_table(report, block)}
      <div class="panel padded">{basis(block)}</div>
      {joint_rule(block)}
      {frame_rules(block)}
      <p class="assumptions">Each beam is checked at both column centre lines and at midspan, as a rectangle with one
      layer of tension steel. That is the safe side for strength: the slab that works with a real beam in compression,
      the smaller moment at the column face and the smaller shear a beam depth away from it are all left out. Bending
      uses the rectangular stress block of KDS 14 20 20, 4.1.1 (8) and the strength reduction factors of KDS 14 20 10,
      4.2.3; between the concrete strengths of Table 4.1-2, and between the two strain limits of φ, Windforma
      interpolates on a straight line. Wherever the analysis asks for tension steel, the design strength is at least
      {CRACKING_MULTIPLE:g} M<sub>cr</sub> (4.2.2 (1)); the waiver of 4.2.2 (2), a third more steel than the analysis
      asks for, is used only for a beam where that is less at every checked section. M<sub>cr</sub> is that of the
      rectangle alone: a slab cast with the beam raises it, most at the columns where the slab is stretched, so check
      the minimum steel there against the real section. A beam fails here when tension
      steel alone cannot reach its moment with a net tensile strain of at least the limit of 4.1.2 (5): compression
      steel, which could help, is not designed. Shear uses V<sub>c</sub> of KDS 14 20 22 Eq. (4.2-1) for
      normal-weight concrete with √f<sub>ck</sub> held to {ROOT_LIMIT_MPA:g} MPa, stirrups at right angles to the
      beam by Eq. (4.3-3), the minimum of 4.3.3 wherever the shear passes half of φV<sub>c</sub>, and the limit of
      4.3.4 (9) on what stirrups may carry.{joint_scope(block)} Not included: torsion, deflection and crack width, {bars_left_out(report)}skin steel of beams
      deeper than 900 mm, the largest sagging moment where it
      lies to one side of midspan{scope(report, block)}</p></section>'''


def bars_left_out(report):
    return ("" if BARS_KEY in report else "the number, spacing, anchorage and splices of the bars, ")


def joint_scope(block):
    if JOINTS_KEY not in block:
        return (' <strong>The raised end moments of columns that sway are not in these values</strong> (KDS 14 20 20, 4.4.7 (5)): '
                'this result was saved before Windforma gave them to the beams. Analyse again to include them.')
    return (' Q comes from the frame solved again with the reduced stiffness of KDS 14 20 20, 4.4.4 (2), with the largest weight of '
            'each combination; the beams of a joint share the added moment by 1 / span, their ends bend in opposite senses, and '
            'the shear that goes with it is added too. The other raise of a slender column, Eq. (4.4-5), acts between its ends and '
            'is not given to the beams. Where the analysis itself includes P-Δ, the sway is counted twice, on the safe side.')


def dead_load(report):
    if staged(report):
        return 'a dead load that is the worse of two elastic analyses, with no creep or shrinkage of the columns.'
    return ('a dead load placed on the finished frame in one step, which can leave too little top steel at the inner columns '
            'of the upper stories. This result was saved before Windforma also placed the dead load floor by floor: analyse '
            'again to allow for it.')


def facts_row(report):
    if not present(report):
        return None
    inputs, values = report[KEY]["inputs"], report[KEY]["values"]
    return ("Beam design", f'f<sub>ck</sub> {inputs["concrete_strength_mpa"]:g} MPa · f<sub>y</sub> '
                           f'{inputs["rebar_yield_mpa"]:g} MPa · f<sub>yt</sub> {inputs["stirrup_yield_mpa"]:g} MPa · bar centre '
                           f'{inputs["bar_centre_mm"]:g} mm · E<sub>c</sub> of KDS 14 20 10 Eq. (4.3-2) for this concrete '
                           f'{values["elastic_modulus_mpa"] / 1000:.1f} GPa')


def check_item(report):
    if CHECK not in report["checks"] or not present(report):
        return None
    return (CHECK, "Beam design strength",
            'For every required steel area, the design strength found again from the steel by force equilibrium equals the '
            f'design moment. Largest relative difference {report["errors"][ERROR]:.1e}.')
