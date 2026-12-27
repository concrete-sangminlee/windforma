"""Present the check of the concrete beam-column joints of a frame analysis."""

from html import escape

from . import workspace_beam_design, workspace_column_design
from .load_combinations import DESIGN_KEY
from .rc_bars import KEY as BARS_KEY
from .rc_joints import AXES, CHECK, ERROR, FILE, KEY, NO_BEAM_STEEL, NO_COLUMN_HEIGHT, SWAYS_TOO_FAR
from .rc_beams import SPECIAL
from .rc_sections import PHI_SHEAR, ROOT_LIMIT_MPA


FILE_LABEL = "Check of every beam-column joint"
REASONS = {
    NO_BEAM_STEEL: "a beam that meets there needs a larger section, so its steel is not known",
    SWAYS_TOO_FAR: "a story next to it sways beyond the limit of KDS 14 20 20, 4.4.2 (2), so the beam steel above is too low",
    NO_COLUMN_HEIGHT: "the beams are as deep as a story next to it",
}
VIEW = (420, 300)
CENTRE = (210, 146)
HALF_COLUMN, HALF_BEAM = 40, 34
REACH = 118
HEAD = (8, 4)


def present(report):
    return KEY in report and workspace_beam_design.present(report)


def plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def not_checked(block):
    return sum(block["counts"][reason] for reason in REASONS)


def without_hook(block):
    return [axis for axis in AXES if block["hooks"][axis]["largest_bar"] is None]


def by_axis(values):
    first, second = (values[axis] for axis in AXES)
    if first == second:
        return f"{first}, both ways"
    return " · ".join(f"{values[axis]} along {axis.upper()}" for axis in AXES)


def special(block):
    return block["system"] == SPECIAL


def compared(block):
    return "weaker_columns" in block["counts"]


def verdict(block):
    counts, notes = block["counts"], []
    if counts["inadequate"]:
        notes.append(f'<span class="status exceeded">{counts["inadequate"]} of {counts["joints"]} joints need a larger column</span>')
    if without_hook(block):
        notes.append('<span class="status exceeded">No hooked beam bar fits in the column</span>')
    if not_checked(block):
        notes.append(f'<span class="status review">{not_checked(block)} of {counts["joints"]} joints not checked</span>')
    if not notes:
        notes.append('<span class="status within">Every joint carries the shear of the required beam steel</span>')
    if block["system"]:
        if not compared(block):
            notes.append('<span class="status review">Columns and beams not compared</span>')
        elif counts["weaker_columns"] and special(block):
            notes.append(f'<span class="status exceeded">Columns not strong enough against the beams at {counts["weaker_columns"]}</span>')
        elif counts["weaker_columns"]:
            notes.append(f'<span class="status review">Columns not stronger than the beams at {counts["weaker_columns"]}</span>')
        elif not counts["not_compared"]:
            notes.append('<span class="status within">Columns stronger than the beams</span>')
        if counts.get("not_compared"):
            notes.append('<span class="status review">Columns and beams not compared at '
                         f'{plural(counts["not_compared"], "joint", "joints")}</span>')
    return f'<p class="drift-summary">{"".join(notes)}</p>'


def extreme(block, quantity, smallest=False):
    rows = [(row[quantity]["value"], row["id"], row[quantity]) for row in block["stories"] if row.get(quantity)]
    if not rows:
        return None
    return (min if smallest else max)(rows, key=lambda item: item[0])


def where(report, story, entry):
    return f'{workspace_column_design.place(report, entry["member"])} in story {escape(story)}, along {entry["direction"].upper()}'


def shear_sentence(report, block):
    found = extreme(block, "utilization")
    if not found:
        return ""
    value, story, entry = found
    part = block["joints"][entry["member"]][entry["direction"]]
    text = (f' The hardest-worked joint is on top of {where(report, story, entry)}: a shear of '
            f'<strong>{part["shear_n"] / 1000:,.0f} kN</strong> against a design strength of {part["strength_n"] / 1000:,.0f} kN, '
            f'<strong>{value * 100:.0f} %</strong>.')
    spare = extreme(block, "spare_steel_mm2", smallest=True)
    if spare[0] > 0:
        text += (f' Every {"checked " if not_checked(block) else ""}joint has room for at least <strong>{int(spare[0]):,} mm²</strong> '
                 'more beam steel than the design asks for, top and bottom bars together and slab bars beside the beam included.')
    return text


def ratio_sentence(report, block):
    if not block["system"]:
        return ""
    if not compared(block):
        return (' KDS 41 17 00, 9.5.1 also asks for columns stronger than the beams at every joint. <strong>That is not compared '
                'here</strong>: enter the main bars along each column face to have it worked out.')
    counts, found = block["counts"], extreme(block, "strength_ratio", smallest=True)
    text = ""
    if counts["weaker_columns"]:
        text = (f' At <strong>{plural(counts["weaker_columns"], "joint", "joints")}</strong> the columns are not stronger than the '
                'beams, so the columns that meet there need the closer ties described below.' if not special(block) else
                'beams by the margin the code asks for: make the columns larger or give them more or thicker bars.')
    if found:
        value, story, entry = found
        text += (f' Columns against beams, the lowest ratio of bending strengths is <strong>{value:.2f}</strong>, on top of '
                 f'{where(report, story, entry)}.')
    if counts["not_compared"]:
        text += (f' {plural(counts["not_compared"], "joint has", "joints have")} no comparison, because the joint is not checked or the '
                 'steel of a column there is not known: assume the closer ties for those columns.')
    return text


def unshaken_sentence(block):
    still = [axis.upper() for axis in AXES if block["directions_shaken"] and axis not in block["directions_shaken"]]
    if not still:
        return ""
    return (f' <strong>No earthquake was analysed along {" and ".join(still)}</strong>, so the values along that direction do not show '
            'how its joints stand an earthquake.')


def reading(report, block):
    counts = block["counts"]
    parts = []
    if counts["inadequate"]:
        reason = ("would crack in shear</strong> or have columns that are not strong enough" if special(block) and counts.get("weaker_columns")
                  else "would crack in shear</strong>")
        parts.append(f'<strong>{counts["inadequate"]} of {counts["joints"]} joints {reason} before the beams '
                     'reach the strength of their steel. Make the columns larger, make the beams deeper so that they need less '
                     'steel, or raise the concrete strength, and run again.')
    for reason, text in REASONS.items():
        if counts[reason]:
            parts.append(f'<strong>{plural(counts[reason], "joint is", "joints are")} not checked</strong>: {text}.')
    if without_hook(block):
        along = " and ".join(axis.upper() for axis in without_hook(block))
        parts.append(f'<strong>No beam bar can be anchored at the edge columns along {along}</strong>: even a D10 hook is longer than '
                     'the room for it inside the column. Make the columns deeper.')
    if not parts:
        parts.append(f'All {counts["joints"]} joints carry the shear that the required beam steel puts on them.')
    return ("<p>" + " ".join(parts) + shear_sentence(report, block) + ratio_sentence(report, block) + unshaken_sentence(block)
            + "</p>")


def arrow(x, y, length, kind):
    sign = 1 if length > 0 else -1
    tip = x + length
    neck = tip - sign * HEAD[0]
    return (f'<line class="{kind}" x1="{x:g}" y1="{y:g}" x2="{neck:g}" y2="{y:g}"/>'
            f'<polygon class="{kind}" points="{tip:g},{y:g} {neck:g},{y - HEAD[1]:g} {neck:g},{y + HEAD[1]:g}"/>')


def joint_figure(report, block):
    found = extreme(block, "utilization")
    if not found:
        return ""
    _, story, entry = found
    joint = block["joints"][entry["member"]]
    part, stress = joint[entry["direction"]], block["bar_stress_mpa"]
    top, bottom = part["top_steel_mm2"] * stress, part["bottom_steel_mm2"] * stress
    cx, cy = CENTRE
    left, right, upper, lower = cx - HALF_COLUMN, cx + HALF_COLUMN, cy - HALF_BEAM, cy + HALF_BEAM
    roof, both = joint["roof"], part["beams"] == 2
    head = upper if roof else 24
    foot = 268
    ends = [(right, right + REACH)] + ([(left - REACH, left)] if both else [])
    shapes = [f'<rect class="joint-member" x="{left}" y="{head}" width="{2 * HALF_COLUMN}" height="{foot - head}"/>']
    shapes += [f'<rect class="joint-member" x="{a}" y="{upper}" width="{b - a}" height="{2 * HALF_BEAM}"/>' for a, b in ends]
    shapes.append(f'<rect class="joint-panel" x="{left}" y="{upper}" width="{2 * HALF_COLUMN}" height="{2 * HALF_BEAM}"/>')
    kilo = "{:,.0f} kN".format
    spoken = []
    if both or top >= bottom:
        shapes.append(arrow(right, upper + 9, 74, "joint-bar"))
        shapes.append(f'<text x="{right + 10}" y="{upper - 9}">Top bars {kilo(top / 1000)}</text>')
        spoken.append(f"the top bars pull with {kilo(top / 1000)}")
    if both:
        shapes.append(arrow(left, lower - 9, -74, "joint-bar"))
        shapes.append(f'<text x="{left - 10}" y="{lower + 19}" text-anchor="end">Bottom bars {kilo(bottom / 1000)}</text>')
        spoken.append(f"the bottom bars of the beam on the other side with {kilo(bottom / 1000)}")
    elif top < bottom:
        shapes.append(arrow(right, lower - 9, 74, "joint-bar"))
        shapes.append(f'<text x="{right + 10}" y="{lower + 19}">Bottom bars {kilo(bottom / 1000)}</text>')
        spoken.append(f"the bottom bars pull with {kilo(bottom / 1000)}")
    if part["column_shear_n"]:
        sense = 1 if not both and top < bottom else -1
        shapes.append(arrow(cx - sense * 24, 42, sense * 48, "joint-column"))
        shapes.append(f'<text x="{right + 10}" y="46">Column {kilo(part["column_shear_n"] / 1000)}</text>')
        spoken.append(f'the column takes {kilo(part["column_shear_n"] / 1000)} away')
    shapes.append(f'<line class="joint-cut" x1="{left}" y1="{cy}" x2="{right}" y2="{cy}"/>')
    shapes.append(f'<text class="joint-total" x="{cx}" y="{cy - 6}" text-anchor="middle">{kilo(part["shear_n"] / 1000)}</text>')
    direction = entry["direction"].upper()
    label = (f'Side view of the hardest-worked joint, along {direction}: {", ".join(spoken)}. The joint carries a shear of '
             f'{kilo(part["shear_n"] / 1000)} against a design strength of {kilo(part["strength_n"] / 1000)}.')
    pull = ("The bars pull its top and bottom in opposite directions" if both else
            "The bars pull on one side of the beam and its concrete pushes back on the other")
    taken = "less what the column above takes away" if part["column_shear_n"] else "with nothing taken off for the column"
    return f'''<figure class="panel joint-figure"><svg viewBox="0 0 {VIEW[0]} {VIEW[1]}" role="img" aria-label="{escape(label)}">
      {"".join(shapes)}</svg><figcaption>The hardest-worked joint, {escape(story)} along {direction}. {pull}; the shaded
      block between them carries that force as shear, {taken}.</figcaption></figure>'''


def ratio_cell(row):
    entry = row["strength_ratio"]
    if entry is None:
        return "<td>Not compared</td>"
    weaker = row["weaker_columns"]
    note = plural(weaker, "joint not above 1", "joints not above 1") if weaker else f'along {entry["direction"].upper()}'
    return f'<td>{entry["value"]:.2f}<small>{note}</small></td>'


def story_table(block):
    flagged, ratios = any(row["inadequate"] or row["not_checked"] for row in block["stories"]), compared(block)
    rows = []
    for row in reversed(block["stories"]):
        used, spare = row["utilization"], row["spare_steel_mm2"]
        cells = (f'<td>{used["value"] * 100:.0f} %<small>along {used["direction"].upper()}</small></td>'
                 f'<td>{int(spare["value"]):,}<small>along {spare["direction"].upper()}</small></td>' if used else
                 "<td>Not checked</td><td>Not checked</td>")
        shown = [f"{count} {text}" for count, text in ((row["inadequate"], "over the limit"), (row["not_checked"], "not checked"))
                 if count]
        extra = f'<td>{", ".join(shown) or "None"}</td>' if flagged else ""
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{cells}{ratio_cell(row) if ratios else ""}{extra}</tr>')
    head = ('<th scope="col">Columns ÷ beams</th>' if ratios else "") + (
        '<th scope="col">Joints to review</th>' if flagged else "")
    return f'''<div class="panel table-scroll" role="region" aria-label="Hardest-worked beam-column joint of every story"
      tabindex="0"><table><thead><tr><th scope="col">Story</th><th scope="col">Joint shear used</th>
      <th scope="col">Room for more beam steel (mm²)</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def hook_fact(block):
    bars = {axis: block["hooks"][axis]["largest_bar"] for axis in AXES}
    return by_axis({axis: f"up to {bar}" if bar else "none fits" for axis, bar in bars.items()})


def basis(block):
    inputs, sections = block["inputs"], block["sections"]
    hoops, stress = block["hoops"]["mm2_per_m"], block["bar_stress_mpa"]
    multiple = "" if block["overstrength"] == 1 else f'{block["overstrength"]:g} '
    facts = (
        ("Joint area", by_axis({axis: f'{sections[axis]["width_mm"]:g} × {sections[axis]["depth_mm"]:g} mm' for axis in AXES})),
        ("Materials", f'f<sub>ck</sub> {inputs["concrete_strength_mpa"]:g} MPa · f<sub>y</sub> {inputs["rebar_yield_mpa"]:g} MPa · '
                      f'f<sub>yt</sub> {inputs["stirrup_yield_mpa"]:g} MPa'),
        ("Stress in the beam bars", f"{multiple}f<sub>y</sub> = {stress:g} MPa"),
        *(() if special(block) else (("Ties inside the joint, at least", by_axis({axis: f"{hoops[axis]:,.0f} mm²/m" for axis in AXES})),)),
        ("Hooked beam bars at edge columns", hook_fact(block)),
    )
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def tie_text(block):
    hoops, inputs = block["hoops"], block["inputs"]
    if special(block):
        return '''<p><strong>Ties inside the joint.</strong> The close ties of the column ends run on through the joint (KDS 14 20 80, 4.6.2
      (1)). The code allows half of them where beams cover all four sides; Windforma keeps them all. The bar arrangement below gives
      their size and spacing.</p>'''
    more = ("" if hoops["never_below_mm"] is None else f' (that last limit need not go below {hoops["never_below_mm"]:g} mm)')
    source = ('the spacing of the column ends, which is Windforma’s safe reading of “the same detail as the column end” in '
              f'{hoops["spacing_code"]}, {hoops["spacing_clause"]}; KDS 14 20 80, 4.3.5 (5) itself gives only the least area'
              if block["system"] else f'{hoops["spacing_code"]}, {hoops["spacing_clause"]}')
    confined = (' KDS 41 17 00, 9.5.2 also asks for hoops that confine the joints of edge and corner columns, without a number: '
                'whether this amount is enough there is the engineer’s decision.' if block["system"] else "")
    return f'''<p><strong>Ties inside the joint.</strong> The column ties run on through the joint: at least the area above for
      f<sub>yt</sub> {inputs["stirrup_yield_mpa"]:g} MPa ({hoops["code"]}, {hoops["clause"]}), no further apart than
      {hoops["spacing_bar_diameters"]:g} main bar diameters, {hoops["spacing_tie_diameters"]:g} tie diameters or
      {hoops["spacing_limit_mm"]:g} mm{more}, whichever is least ({source}).{confined} The size of the ties and the inner ties
      that hold the column bars (KDS 14 20 50, 4.4.2 (3)) apply inside the joint too and are not checked.</p>'''


def hook_text(block):
    inputs, rules = block["inputs"], block["system"]
    fits, source = {}, "KDS 14 20 80, 4.6.4 (1) and KDS 14 20 52, 4.1.3" if special(block) else (
        "KDS 14 20 52, 4.1.5" + (" and KDS 41 17 00, 9.5.4" if rules else ""))
    for axis in AXES:
        hook = block["hooks"][axis]
        fits[axis] = (f'up to <strong>{hook["largest_bar"]}</strong>, which needs {hook["length_mm"]:,.0f} of the '
                      f'{hook["available_mm"]:,.0f} mm available' if hook["largest_bar"] else
                      f'<strong>no bar</strong> in the {hook["available_mm"]:,.0f} mm available')
    text = f'''<p><strong>Beam bars that end at an edge column.</strong> They turn into a 90° hook inside the column, and the
      hook needs length to hold: {by_axis(fits)} ({source}).'''
    close = {axis: block["hooks"][axis]["roof_ties_mm"] for axis in AXES if block["hooks"][axis]["roof_ties_mm"]}
    ties = [f"{spacing:.0f} mm along {axis.upper()}" for axis, spacing in close.items()]
    if ties:
        text += (f' At the roof the concrete around that hook is thinner than 70 mm at the sides and the top, so it needs ties no '
                 f'further apart than 3 bar diameters over its whole length: {" and ".join(ties)} for the bar above '
                 '(KDS 14 20 52, 4.1.5 (5)).')
    if special(block):
        through = by_axis({axis: block["hooks"][axis]["through_bar"] or "no bar" for axis in AXES})
        text += (f' Beam bars that run through an inner joint may be at most a {block["hooks"]["x"]["through_depths"]:g}th of the column '
                 f'depth thick, here {through} (KDS 14 20 80, 4.6.1 (4)).')
    elif rules:
        through = by_axis({axis: block["hooks"][axis]["through_bar"] or "no bar" for axis in AXES})
        text += (f' Bars that run through an inner joint slip less when they are thin: for special moment frames KDS 14 20 80, '
                 f'4.6.1 (4) asks for a column at least {block["hooks"]["x"]["through_depths"]:g} bar diameters deep, which here means '
                 f'up to {through}. That is good practice, not a rule, for this frame.')
    wide = [axis.upper() for axis in AXES if block["beam_wider_than_column"][axis]]
    if wide:
        text += (f' <strong>The beams along {" and ".join(wide)} are wider than the column.</strong> Bars outside the column core '
                 'are not covered by this check.')
    return f'{text} The distance to the bar centre is taken as {inputs["bar_centre_mm"]:g} mm in the column too.</p>'


def strength_rule(report, block):
    if not block["system"]:
        return ""
    if special(block):
        return '''<p><strong>Columns stronger than beams.</strong> In an earthquake the beams should give way before the columns, because a
      column that fails can bring a story down. KDS 14 20 80, 4.5.2 (2) asks that the bending strengths of the columns above and
      below a joint add up to at least 1.2 times those of the beams, wherever a column there carries more than a tenth of
      A<sub>g</sub> f<sub>ck</sub>. Where the columns carry less, as near the roof, they only have to be the stronger
      (KDS 41 17 00, 9.5.1). The bar arrangement below compares them again with the bars as placed.</p>'''
    rule = block["hoops"]["weak_column_rule"]
    weaker = block["counts"].get("weaker_columns")
    lead = ("Where the table shows a ratio that is not above 1, the columns on both sides of that joint must have" if weaker else
            "Where the columns are not stronger, they must have")
    advice = (f'{" At the other joints this can still change: the bars" if weaker else " The bars"} are not placed yet, and every bar '
              'beyond the required area strengthens the beam. Windforma recommends these ties unless the ratio still holds with the '
              'placed bars and the slab bars.')
    if BARS_KEY in report:
        advice = " The bar arrangement below compares them again with the bars as placed. Slab bars strengthen the beams further."
    return f'''<p><strong>Columns stronger than beams.</strong> In an earthquake the beams should give way before the columns, because
      a column that fails can bring a story down. {rule["code"]}, 9.5.1 (1) asks that the bending strengths of the columns
      above and below a joint add up to more than those of the beams on both sides; at the roof only the column below counts.
      {lead} ties no further apart than <strong>{rule["spacing_limit_mm"]:g} mm</strong>, half the smaller column width, over
      their full height, and at least one crosstie in each direction ({rule["clause"]}). That is allowed, not a failure.{advice}</p>'''


def scope(report, block):
    if special(block):
        demand = ('KDS 14 20 80, 4.6.1 (1) asks for the joint shear with the beam bars at 1.25 f<sub>y</sub>. Main bars must be of the seismic '
                  'grade S of KS D 3504 or be shown by test to match it (4.1.5).')
    elif block["system"]:
        demand = ('KDS 41 17 00, 9.5.3 asks for the shear at the actual bending strength of the beams or the columns. Windforma uses '
                  f'the beams, with the required steel at {block["overstrength"]:g} f<sub>y</sub>, the assumption KDS 14 20 80, 4.6.1 (1) '
                  'makes for special frames; it is not an upper limit. Main bars of an intermediate moment frame must be of a '
                  'seismic grade such as SD400S (KDS 41 17 00, 9.3.1 (1)).')
    else:
        demand = ('KDS 14 20 22, 4.10 (1) asks that the column ties be designed for the shear from the moments passed on at a joint, '
                  'for gravity, wind and earthquake, and gives neither a formula nor a strength. Windforma does not size the ties for '
                  'it: it checks the concrete of the joint, with the required steel at f<sub>y</sub>. That and the strength below are '
                  'its own choice, and a pass does not show that the joint survives beams that yield beyond that.')
    seismic = (' Whether the columns are stronger is compared with design strengths, the column at its weakest over the axial forces '
               'of the earthquake combinations, one direction at a time, and the beams with as much compression steel as helps '
               'them. KDS 14 20 80, 4.5.2 (2) also counts the slab bars within the flange; they are not in these values.'
               if block["system"] and compared(block) else "")
    wind = "" if DESIGN_KEY not in report else " The seismic detailing of KDS 14 20 80 is not included."
    return demand, seismic + wind + " The limits of the load combinations and of the beam reinforcement above apply here too."


def proof(block):
    if special(block):
        return "That clause is written for special moment frames such as this one, together with the ties of 4.5.4."
    return (f'<strong>That clause is written for special moment frames, whose joints also carry far more hoops ({block["strength_code"]}, '
            '4.5.4), often 5 to 10 times the least area shown here.</strong> The code gives no joint strength for this frame, so read the '
            'result as a first check, not as proof. The ties are the least amount only: they are not sized for the joint shear.')


def design_section(report):
    if not present(report):
        return ""
    block = report[KEY]
    demand, rest = scope(report, block)
    ratios = ("<strong>Columns ÷ beams</strong> compares their bending strengths: above 1 the columns are the stronger, with the "
              "required steel only. " if compared(block) else "")
    figure = joint_figure(report, block)
    panel = f'<div class="panel padded reading-panel">{reading(report, block)}</div>'
    overview = f'<div class="joint-overview">{figure}{panel}</div>' if figure else panel
    return f'''<section class="diagnostics load-combinations joint-design" aria-labelledby="joints-heading">
      <h2 id="joints-heading">Beam-column joints</h2>
      {verdict(block)}
      {overview}
      <p>A joint is the block of concrete where a column and its beams cross. When the frame sways, the beam bars pull its
      top one way and its bottom the other, and the block between them can crack from corner to corner.
      <strong>Joint shear used</strong> is that force as a share of what the joint can carry.
      <strong>Room for more beam steel</strong> is how much steel may still be added to the beams there, top and bottom bars
      together, before the joint is full: every bar beyond the required area adds to the shear.
      {ratios}Each
      value is the most critical of its story, for the joints on top of that story’s columns.</p>
      {story_table(block)}
      <div class="panel padded">{basis(block)}</div>
      {strength_rule(report, block)}
      {tie_text(block)}
      {hook_text(block)}
      <p class="assumptions">{demand} The force follows from equilibrium, which is Windforma’s own model and not a formula of the
      code: the bars of the beams on both sides, less the shear of the column, with the columns taken as bent to zero moment at
      mid-height. In elastic frames that differs by up to about 5 % of the shear. Nothing is taken off at the roof, and at the floor
      below it only half at inner joints and nothing at edge joints, on the safe side. The bottom steel is at least
      {block["midspan_share"] * 100:g} % of that at midspan (KDS 14 20 52, 4.4.2 (1)). Column bases are taken as fixed, as in the
      analysis: if the foundation can turn, the shear at the first floor can be 10 to 15 % higher. The strength is that of
      {block["strength_code"]}, {block["strength_clause"]}, φ {PHI_SHEAR:g}, with √f<sub>ck</sub> held to {ROOT_LIMIT_MPA:g} MPa:
      1.7, 1.25 or 1.0 √f<sub>ck</sub> times the joint area for beams that cover at least three quarters of four faces, of three or
      two opposite faces, or fewer. {proof(block)} Not included: bars placed beyond the required area, slab bars, joints at the foundation, shear along X and Y at
      once, and beams set off the column centre.{rest}</p></section>'''


def facts_row(report):
    if not present(report):
        return None
    block = report[KEY]
    return ("Joint check", f'{block["counts"]["joints"]} joints · beam bars at {block["bar_stress_mpa"]:g} MPa · section and materials of '
                           'the beam design')


def check_item(report):
    if CHECK not in report["checks"] or not present(report):
        return None
    block = report[KEY]
    text = ('The shear of every joint is worked out a second time from the free body of its upper half, with the depth of the '
            'compressed concrete found by bisection')
    if compared(block):
        text += ('. The column strengths are integrated again over the outline of the compressed concrete, and the beam strengths '
                 'searched for directly')
    return (CHECK, "Joint design strength", f'{text}. Largest relative difference {report["errors"][ERROR]:.1e}.')
