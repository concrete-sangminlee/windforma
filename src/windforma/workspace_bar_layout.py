"""Present the bars placed in the concrete beams and columns of a frame analysis."""

from html import escape
from math import ceil

from . import rc_bars, rc_cutoffs, rc_special, workspace_beam_design
from .rc_bars import BARS, BEAM_FILE, CHECK, COLUMN_FILE, ERROR, KEY, MAIN_SIZES, TIE_SIZES
from .rc_beams import BOTTOM, ENDS, KEY as BEAMS_KEY, TOP
from .rc_columns import KEY as COLUMNS_KEY
from .rc_joints import KEY as JOINTS_KEY, NO_BEAM_STEEL, NO_COLUMN_HEIGHT, SWAYS_TOO_FAR


BEAM_LABEL, COLUMN_LABEL = "Bars placed in every beam", "Bars placed in every column"
CUT_LABEL = "Where the bars of every beam end"
FIELDS = (("beam_bar", "Size of the beam bars", MAIN_SIZES), ("column_bar", "Size of the column bars", MAIN_SIZES),
          ("tie_bar", "Size of the stirrups and ties", TIE_SIZES))
NAMES = tuple(row[0] for row in FIELDS)
HEIGHT, MARGIN, GAP, LABELS = 210.0, 14.0, 46.0, 44.0
LIMIT_NAMES = {"concrete_strength_mpa": ("Concrete strength", "MPa"), "clear_span_by_depth": ("Clear span ÷ effective depth of the beams", ""),
               "beam_width_by_depth": ("Width ÷ depth of the beams", ""), "beam_width_mm": ("Width of the beams", "mm"),
               "beam_width_by_column": ("Width of the beams against the column", "mm"), "column_width_mm": ("Smaller column width", "mm"),
               "column_width_by_depth": ("Smaller ÷ larger column width", "")}
SIDE_SPAN, SIDE_COLUMN, SIDE_TOP, SIDE_DEPTH = 640.0, 46.0, 40.0, 104.0


def fields(values: dict) -> str:
    result = []
    for name, label, sizes in FIELDS:
        chosen = values.get(name, "")
        options = '<option value="">Let Windforma choose</option>' + "".join(
            f'<option value="{size}"{" selected" if chosen == size else ""}>{size}</option>' for size in sizes)
        result.append(f'<label>{label}<select name="{name}">{options}</select></label>')
    return "".join(result)


def options(values: dict, beams: list, columns: list) -> list:
    result = []
    for name, label, sizes in FIELDS:
        chosen = values.get(name, "").strip()
        if not chosen:
            continue
        if chosen not in sizes:
            raise ValueError(f"{label}: choose one of {', '.join(sizes)}.")
        if not beams:
            raise ValueError("Bars are placed for the beam design. Enter its four values as well, or let Windforma choose the bar sizes.")
        if name == "column_bar" and not columns:
            raise ValueError("The size of the column bars needs the number of main bars along each column face. Enter it as well, or "
                             "let Windforma choose the size.")
        result += [f"--{name.replace('_', '-')}", chosen]
    return result


def present(report: dict) -> bool:
    return KEY in report and workspace_beam_design.present(report)


def with_columns(report: dict) -> bool:
    return present(report) and "columns" in report[KEY]


def files(report: dict) -> tuple:
    return ((((BEAM_FILE, BEAM_LABEL),) if present(report) else ()) + (((COLUMN_FILE, COLUMN_LABEL),) if with_columns(report) else ())
            + (((rc_cutoffs.FILE, CUT_LABEL),) if with_cutoffs(report) else ()))


def with_cutoffs(report: dict) -> bool:
    return present(report) and "cutoffs" in report[KEY]["beams"]


def csv_of(report: dict, filename: str) -> str:
    members = report["members"] if "members" in report else report["member_forces"]
    if filename == BEAM_FILE:
        return rc_bars.beam_csv(members["beams"], report[BEAMS_KEY], report[KEY])
    if filename == rc_cutoffs.FILE:
        return rc_cutoffs.cutoff_csv(members["beams"], report[KEY])
    return rc_bars.column_csv(members["columns"], report[COLUMNS_KEY], report[KEY])


def holds(report: dict, filename: str) -> bool:
    return filename in [name for name, _ in files(report)]


def count_of(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def is_special(report: dict) -> bool:
    return rc_special.KEY in report[KEY]


def problems(report: dict) -> list:
    block = report[KEY]
    beams, columns, joints = block["beams"], block.get("columns"), block["joints"]["counts"]
    counts, geometry, found = beams["counts"], beams["geometry"], []
    if not beams["cover_adequate"]:
        found.append(f'the cover of the beam stirrups is {geometry["cover_mm"]:.0f} mm and must be at least '
                     f'{geometry["least_cover_mm"]:g} mm: enter a larger distance to the bar centre or choose thinner bars')
    if not beams["hook_fits"]:
        found.append(f'a {beams["bar"]} beam bar is too thick for the depth of the columns: choose thinner bars or deeper columns' if
                     is_special(report) else f'the hook of a {beams["bar"]} beam bar does not fit into the edge columns: choose thinner bars or deeper columns')
    if counts["not_arranged"]:
        found.append(f'{count_of(counts["not_arranged"], "beam has", "beams have")} no bars, because the section is too small for the '
                     'moment')
    if counts["flexure_inadequate"]:
        reason = (f', {counts["do_not_fit"]} of them because the bars do not fit in two layers' if counts["do_not_fit"] else "")
        found.append(f'{count_of(counts["flexure_inadequate"], "beam", "beams")} cannot be given enough well-placed bars{reason}: make '
                     'the beams wider or deeper')
    if counts["shear_inadequate"]:
        found.append(f'{count_of(counts["shear_inadequate"], "beam is", "beams are")} too small for the shear with the bars as placed')
    if counts["stirrups_too_close"]:
        found.append(f'{count_of(counts["stirrups_too_close"], "beam needs", "beams need")} stirrups less than 100 mm apart: choose thicker '
                     'stirrups or a larger beam')
    if with_cutoffs(report):
        weak, thick = (beams["cutoffs"]["counts"][name] for name in (rc_cutoffs.TOO_WEAK, rc_cutoffs.SMALL_BARS))
        if weak:
            found.append(f'{count_of(weak, "beam is", "beams are")} too weak somewhere between the columns: make the beams larger')
        if thick:
            found.append(f'the bottom bars of {count_of(thick, "beam", "beams")} are too thick to be held where the bending changes '
                         'sides: choose thinner bars')
    if columns:
        short, tight, bare = (columns["counts"][name] for name in ("steel_short", "ties_too_close", "no_crosstie_bar"))
        if short:
            found.append(f'{count_of(short, "column has", "columns have")} less steel than it needs: allow thicker bars, more bars along '
                         'each face or a larger column')
        if tight:
            found.append(f'{count_of(tight, "column needs", "columns need")} ties less than 100 mm apart')
        if bare:
            found.append(f'{count_of(bare, "column needs", "columns need")} a crosstie but {"has" if bare == 1 else "have"} corner bars '
                         'only: use at least 3 bars along each face')
        if any(not row["fits"] or not row["cover_adequate"] for row in columns["stories"]):
            found.append("the column bars stand too close together or have too little cover in some stories")
        others = columns["counts"]["inadequate"]
        if others and not found:
            found.append(f'{count_of(others, "column does", "columns do")} not pass its own design above')
    if joints["inadequate"]:
        weaker = joints.get("weaker_columns", 0) if is_special(report) else 0
        found.append(f'{count_of(joints["inadequate"], "joint is", "joints are")} overloaded by the bars as placed' + (
            f', or have columns that are not strong enough against the beams ({weaker}): choose thicker column bars or larger columns'
            if weaker else ""))
    if is_special(report):
        short = [LIMIT_NAMES[row["name"]][0].lower() for row in report[KEY][rc_special.KEY]["limits"] if not row["adequate"]]
        if short:
            found.append(f'the size limits of a special moment frame are not met: {", ".join(short)}')
    unchecked = sum(joints[reason] for reason in (NO_BEAM_STEEL, SWAYS_TOO_FAR, NO_COLUMN_HEIGHT))
    if unchecked:
        found.append(f'{count_of(unchecked, "joint is", "joints are")} not checked with the bars as placed')
    if not block["adequate"] and not found:
        found.append("the joints or hooks do not pass their check above")
    return found


def verdict(report: dict) -> str:
    block, columns = report[KEY], report[KEY].get("columns")
    notes = ['<span class="status within">Every bar fits and every check passes with the bars as placed</span>' if block["adequate"] else
             '<span class="status exceeded">This arrangement does not work yet</span>']
    if block["beams"]["counts"]["two_layers"]:
        notes.append(f'<span class="status review">Two layers of bars in {block["beams"]["counts"]["two_layers"]} of '
                     f'{block["beams"]["counts"]["beams"]} beams</span>')
    if columns and columns["counts"]["closer_ties"]:
        notes.append(f'<span class="status review">Closer ties in {columns["counts"]["closer_ties"]} columns</span>')
    return f'<p class="drift-summary">{"".join(notes)}</p>'


def bars_text(count: int, bar: str) -> str:
    return f"{count}-{bar}"


def reading(report: dict) -> str:
    block = report[KEY]
    beams, columns = block["beams"], block.get("columns")
    found = problems(report)
    lead = ("<strong>What to change:</strong> " + "; ".join(found) + ". Then run again." if found else
            "The bars below cover the required steel, fit between each other and hold the strength of every section.")
    chosen = {rc_bars.ENTERED: "the size you chose", rc_bars.SMALLEST_IN_ONE_LAYER: "the thinnest that keeps every beam in one layer",
              rc_bars.FEWEST_SECOND_LAYERS: "the size that needs a second layer in the fewest places"}[beams["chosen_by"]]
    text = f' Beam bars are <strong>{beams["bar"]}</strong>, {chosen}, inside <strong>{beams["stirrup"]}</strong> stirrups.'
    if columns:
        kinds = list(dict.fromkeys(row["bar"] for row in columns["stories"]))
        text += (f' Columns have {columns["bars"]} main bars of <strong>{", ".join(kinds)}</strong>, '
                 + ("the size you chose." if columns["stories"][0]["chosen_by"] == rc_bars.ENTERED else
                    "the thinnest that covers the required steel of each story."))
    rows = [(row["utilization"]["value"], row["id"]) for row in block["joints"]["stories"] if row["utilization"]]
    if rows:
        before = [row["utilization"]["value"] for row in report[JOINTS_KEY]["stories"] if row["utilization"]]
        value, story = max(rows)
        text += (f' Real bars are always a little more than required, which pulls harder on the joints: the hardest-worked one, in story '
                 f'{escape(story)}, now uses <strong>{value * 100:.0f} %</strong> of its strength')
        text += f' instead of {max(before) * 100:.0f} %.' if before else "."
    ratios = [(row["strength_ratio"]["value"], row["id"]) for row in block["joints"]["stories"] if row.get("strength_ratio")]
    if ratios:
        value, story = min(ratios)
        text += f' Columns against beams, the lowest ratio with these bars is <strong>{value:.2f}</strong> in story {escape(story)}.'
    return f"<p>{lead}{text}</p>"


def fullest(block: dict):
    rows = [(max(row["faces"][end][TOP]["bars"] for end in ENDS), -index) for index, row in enumerate(block["beams"]["beams"]) if row]
    return -max(rows)[1] if rows else None


def circle(x: float, y: float, radius: float) -> str:
    return f'<circle class="layout-bar" cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}"/>'


def band(x: float, y: float, width: float, height: float, radius: float, thickness: float) -> str:
    return (f'<rect class="layout-tie" x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" rx="{radius:.1f}" '
            f'stroke-width="{thickness:.1f}"/>')


def beam_drawing(x: float, scale: float, section: dict, part: dict, centre: float, faces: dict, title: str,
                 legs: int = 2) -> str:
    geometry = part["geometry"]
    width, depth = section["width_mm"] * scale, section["depth_mm"] * scale
    top, tie = MARGIN + 8, geometry["stirrup_diameter_mm"]
    inset = (geometry["cover_mm"] + tie / 2) * scale
    shapes = [f'<rect class="layout-concrete" x="{x:.1f}" y="{top:.1f}" width="{width:.1f}" height="{depth:.1f}"/>',
              band(x + inset, top + inset, width - 2 * inset, depth - 2 * inset, 3.5 * tie * scale, max(tie * scale, 1.2))]
    outer = max(faces[face]["layers"][0] for face in (TOP, BOTTOM))
    for place in held(outer, legs):
        at = x + (geometry["edge_mm"] + geometry["reach_mm"] * place / (outer - 1)) * scale
        shapes.append(f'<line class="layout-tie" x1="{at:.1f}" y1="{top + inset:.1f}" x2="{at:.1f}" y2="{top + depth - inset:.1f}" '
                      f'stroke-width="{max(tie * scale, 1.2):.1f}"/>')
    for face in (TOP, BOTTOM):
        first = faces[face]["layers"][0]
        for layer, count in enumerate(faces[face]["layers"]):
            level = (centre + layer * geometry["layer_pitch_mm"]) * scale
            y = top + level if face == TOP else top + depth - level
            places = range(first) if count == first else spread(count, first)
            for place in places:
                shapes.append(circle(x + (geometry["edge_mm"] + geometry["reach_mm"] * place / max(first - 1, 1)) * scale, y,
                                     geometry["diameter_mm"] / 2 * scale))
    middle = x + width / 2
    shapes.append(f'<text x="{middle:.1f}" y="{top - 8:.1f}" text-anchor="middle">{bars_text(faces[TOP]["bars"], part["bar"])}</text>')
    shapes.append(f'<text x="{middle:.1f}" y="{top + depth + 16:.1f}" text-anchor="middle">'
                  f'{bars_text(faces[BOTTOM]["bars"], part["bar"])}</text>')
    shapes.append(f'<text class="layout-title" x="{middle:.1f}" y="{top + depth + 34:.1f}" text-anchor="middle">{title}</text>')
    return "".join(shapes)


def spread(count: int, first: int) -> list:
    order = [place for pair in zip(range(first), reversed(range(first))) for place in pair]
    return list(dict.fromkeys(order))[:count]


def held(bars: int, legs: int) -> list:
    if legs - 2 >= bars - 2:
        return list(range(1, bars - 1))
    return list(range(2, bars - 1, 2))[:legs - 2] or ([(bars - 1) // 2] if legs > 2 and bars > 2 else [])


def column_drawing(x: float, scale: float, section: dict, part: dict, story: dict, centre: float) -> str:
    width, depth = section["width_x_mm"] * scale, section["depth_y_mm"] * scale
    diameter, tie = BARS[story["bar"]][0], BARS[story["tie"]][0]
    top, inset, bars = MARGIN + 8, (story["cover_mm"] + tie / 2) * scale, part["bars_per_face"]
    edge = rc_bars.edge_mm(centre, diameter, tie) * scale
    near, stroke = centre * scale, max(tie * scale, 1.2)

    def along(place, size, corner):
        return corner + (size - 2 * corner) * place / (bars - 1)

    shapes = [f'<rect class="layout-concrete" x="{x:.1f}" y="{top:.1f}" width="{width:.1f}" height="{depth:.1f}"/>',
              band(x + inset, top + inset, width - 2 * inset, depth - 2 * inset, 2.5 * tie * scale, stroke)]
    legs = story["ties_ends"]["legs"]
    for place in held(bars, legs["y"]):
        at = x + along(place, width, edge)
        shapes.append(f'<line class="layout-tie" x1="{at:.1f}" y1="{top + inset:.1f}" x2="{at:.1f}" y2="{top + depth - inset:.1f}" '
                      f'stroke-width="{stroke:.1f}"/>')
    for place in held(bars, legs["x"]):
        at = top + along(place, depth, edge)
        shapes.append(f'<line class="layout-tie" x1="{x + inset:.1f}" y1="{at:.1f}" x2="{x + width - inset:.1f}" y2="{at:.1f}" '
                      f'stroke-width="{stroke:.1f}"/>')
    for i in range(bars):
        for j in range(bars):
            sides = (i in (0, bars - 1), j in (0, bars - 1))
            if any(sides):
                across = along(i, width, edge) if not sides[0] else (near if i == 0 else width - near)
                down = along(j, depth, edge) if not sides[1] else (near if j == 0 else depth - near)
                shapes.append(circle(x + across, top + down, diameter / 2 * scale))
    middle = x + width / 2
    shapes.append(f'<text x="{middle:.1f}" y="{top + depth + 16:.1f}" text-anchor="middle">{bars_text(part["bars"], story["bar"])}</text>')
    shapes.append(f'<text class="layout-title" x="{middle:.1f}" y="{top + depth + 34:.1f}" text-anchor="middle">Column, '
                  f'{escape(story["id"])}</text>')
    return "".join(shapes)


def figure(report: dict) -> str:
    block, index = report[KEY], fullest(report[KEY])
    if index is None:
        return ""
    part, row = block["beams"], block["beams"]["beams"][index]
    section, centre = report[BEAMS_KEY]["section"], report[BEAMS_KEY]["inputs"]["bar_centre_mm"]
    end = max(ENDS, key=lambda name: row["faces"][name][TOP]["bars"])
    columns, sizes = block.get("columns"), [(section["width_mm"], section["depth_mm"])] * 2
    if columns:
        sizes.append((report[COLUMNS_KEY]["section"]["width_x_mm"], report[COLUMNS_KEY]["section"]["depth_y_mm"]))
    scale = min(HEIGHT / max(depth for _, depth in sizes), 620.0 / sum(width for width, _ in sizes))
    offsets, x = [], MARGIN
    for width, _ in sizes:
        drawn = max(width * scale, 92.0)
        offsets.append(x + (drawn - width * scale) / 2)
        x += drawn + GAP
    total, tall = x - GAP + MARGIN, max(depth for _, depth in sizes) * scale + MARGIN + LABELS + 8
    shapes = [beam_drawing(offsets[0], scale, section, part, centre, row["faces"][end], "Beam at the column",
                           row["stirrups"].get("legs", 2)),
              beam_drawing(offsets[1], scale, section, part, centre, row["faces"]["midspan"], "Beam at midspan")]
    member = (report["members"] if "members" in report else report["member_forces"])["beams"][index]
    spoken = [f'at the column {row["faces"][end][TOP]["bars"]} top and {row["faces"][end][BOTTOM]["bars"]} bottom bars',
              f'at midspan {row["faces"]["midspan"][TOP]["bars"]} top and {row["faces"]["midspan"][BOTTOM]["bars"]} bottom bars']
    if columns:
        story = next(entry for entry in columns["stories"] if entry["id"] == member["level"])
        shapes.append(column_drawing(offsets[2], scale, report[COLUMNS_KEY]["section"], columns, story, centre))
        spoken.append(f'the column of that story {columns["bars"]} bars of {story["bar"]}')
    label = f'Cross-sections to scale. Beam with the most bars, size {part["bar"]}: {"; ".join(spoken)}.'
    return f'''<figure class="panel layout-figure"><svg viewBox="0 0 {total:.0f} {tall:.0f}" role="img" aria-label="{escape(label)}">
      {"".join(shapes)}</svg><figcaption>To scale: the beam with the most bars, {escape(workspace_beam_design.place(report, index))} in
      story {escape(member["level"])}{", and the column of that story" if columns else ""}. “{bars_text(4, "D25")}” means four bars of
      size D25, about 25 mm thick.</figcaption></figure>'''


def face_cell(entry, bar: str) -> str:
    if entry is None:
        return "<td>Not placed</td>"
    layers = " + ".join(str(count) for count in entry["layers"])
    note = f"in layers of {layers}" if len(entry["layers"]) > 1 else f'{entry["utilization"] * 100:.0f} % used' if entry[
        "utilization"] else "corner bars"
    return f'<td>{bars_text(entry["bars"], bar)}<small>{note}</small></td>'


def beam_table(report: dict) -> str:
    part, rows = report[KEY]["beams"], []
    flagged = any(row["inadequate"] or row["not_arranged"] for row in part["stories"])
    for row in reversed(part["stories"]):
        cells = "".join(face_cell(row[name], part["bar"]) for name in ("top_at_columns", "bottom_at_columns", "top_at_midspan",
                                                                       "bottom_at_midspan"))
        for zone in ("ends", "middle"):
            entry = row[f"stirrups_{zone}"]
            built = part["beams"][entry["member"]] if entry else None
            legs = built["stirrups"].get("legs", 2) if built else 2
            cells += f'<td>{part["stirrup"]} @ {entry["spacing_mm"]:.0f}{f"<small>{legs} legs</small>" if legs > 2 else ""}</td>' if entry else "<td>Not placed</td>"
        if flagged:
            cells += f'<td>{row["inadequate"] + row["not_arranged"] or "None"}</td>'
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{cells}</tr>')
    review = '<th scope="col">Beams to review</th>' if flagged else ""
    ends = f'Stirrups at the ends (mm){"<small>first " + format(part["hoop_zone_mm"], ",.0f") + " mm</small>" if part["hoop_zone_mm"] else ""}'
    return f'''<div class="panel table-scroll" role="region" aria-label="Bars placed in the beams of every story" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th><th scope="col">Top at columns</th><th scope="col">Bottom at columns</th>
      <th scope="col">Top at midspan</th><th scope="col">Bottom at midspan</th><th scope="col">{ends}</th>
      <th scope="col">Stirrups between (mm)</th>{review}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def tie_cell(entry: dict, tie: str) -> str:
    legs = entry["legs"]
    shown = f'{legs["x"]} legs each way' if legs["x"] == legs["y"] else f'{legs["x"]} legs along X, {legs["y"]} along Y'
    return f'<td>{tie} @ {entry["spacing_mm"]:.0f}<small>{shown}</small></td>'


def column_table(report: dict) -> str:
    part, rows = report[KEY].get("columns"), []
    if not part:
        return ""
    flagged = any(row["inadequate"] for row in part["stories"])
    for row in reversed(part["stories"]):
        used = "Not known" if row["utilization"] is None else f'{row["utilization"]["value"] * 100:.0f} %'
        cells = (f'<td>{bars_text(row["bars"], row["bar"])}<small>{row["steel_ratio"] * 100:.2f} % of the section</small></td><td>{used}</td>'
                 + "".join(tie_cell(row[f"ties_{zone}"], row["tie"]) for zone in ("ends", "middle", "joint")))
        if flagged:
            cells += f'<td>{row["inadequate"] or "None"}</td>'
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{cells}</tr>')
    review = '<th scope="col">Columns to review</th>' if flagged else ""
    zone = f'<small>first {part["hoop_zone_mm"]:,.0f} mm</small>' if part["hoop_zone_mm"] else ""
    return f'''<h3>Columns</h3><div class="panel table-scroll" role="region" aria-label="Bars placed in the columns of every story"
      tabindex="0"><table><thead><tr><th scope="col">Story</th><th scope="col">Main bars</th><th scope="col">Strength used</th>
      <th scope="col">Ties at the ends (mm){zone}</th><th scope="col">Ties between (mm)</th><th scope="col">Ties in the joint (mm)</th>
      {review}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def length(value: float) -> str:
    return f"{ceil(round(value, 6) / 10) * 10:,.0f} mm"


def lengths(report: dict) -> str:
    part, columns = report[KEY]["beams"], report[KEY].get("columns")
    anchorage = part["anchorage"]
    rows = [(f'Beam top bars, {part["bar"]}', length(anchorage["top"]["development_mm"]), length(anchorage["top"]["lap_mm"]), "—",
             length(anchorage["hook_mm"])),
            (f'Beam bottom bars, {part["bar"]}', length(anchorage["bottom"]["development_mm"]), length(anchorage["bottom"]["lap_mm"]), "—",
             length(anchorage["hook_mm"]))]
    kinds = {}
    for row in columns["stories"] if columns else ():
        kinds.setdefault(row["bar"], row)
    rows += [(f"Column bars, {bar}", length(row["development_mm"]), length(row["lap_tension_mm"]), "—" if is_special(report) else length(row["lap_compression_mm"]), "—")
             for bar, row in kinds.items()]
    body = "".join(f'<tr><th scope="row">{name}</th>{"".join(f"<td>{value}</td>" for value in values)}</tr>' for name, *values in rows)
    return f'''<h3>How long the bars must run on</h3>
      <p>A bar holds only if enough of it is buried in concrete. <strong>Straight anchorage</strong> is the length past the point
      where the bar is fully stressed; a <strong>lap</strong> is how far two bars run side by side where one takes over from the
      other. Lengths are rounded up to 10 mm.</p>
      <div class="panel table-scroll" role="region" aria-label="Anchorage and lap lengths" tabindex="0"><table><thead><tr>
      <th scope="col">Bars</th><th scope="col">Straight anchorage</th><th scope="col">Lap in tension, class B</th>
      <th scope="col">Lap in compression</th><th scope="col">Hook in an edge column</th></tr></thead><tbody>{body}</tbody></table></div>'''


def lap_text(report: dict) -> str:
    columns, seismic = report[KEY].get("columns"), report[KEY]["beams"]["hoop_zone_mm"] is not None
    text = "Lap the top bars near midspan and the bottom bars near the columns (KDS 14 20 50, 4.7.1)."
    if is_special(report):
        text = ("Lap the beam bars outside the first twice the beam depth from a column, inside hoops no further apart than a quarter of the "
                "effective depth and 100 mm (KDS 14 20 80, 4.4.2 (3)). Lap the column bars in the middle half of their height as tension laps, "
                "with the close ties of the column ends around them (4.5.3 (2)).")
    elif seismic:
        text = ("Lap the beam bars outside the hoops at the ends of the beams, and the column bars in the middle of their height: KDS "
                "41 17 00, 9.3.2 (1) allows no lap where a member may yield.")
    if columns:
        text += ("" if is_special(report) else " The shorter lap in compression is only for column bars that no loading pulls (KDS 14 20 52, "
                                               "4.7).") + (" Where all column bars are lapped at one level, the steel may not exceed 4 % of the section (KDS 14 20 20, 4.3.2).")
        if columns["counts"]["above_splice_ratio"]:
            text += f' <strong>{columns["counts"]["above_splice_ratio"]} columns are above that</strong>: use couplers there.'
        if any(not row["laps_fit"] for row in columns["stories"]):
            text += (" <strong>Lapped bars side by side would stand too close together in some columns</strong>: lap half of them at a "
                     "time or use couplers.")
    return f"<p>{text}</p>"


def basis(report: dict) -> str:
    block = report[KEY]
    part, assumed = block["beams"], block["assumptions"]
    geometry = part["geometry"]
    facts = [("Cover to the beam stirrups", f'{geometry["cover_mm"]:.0f} mm · at least {geometry["least_cover_mm"]:g} mm'),
             ("Beam bars in one layer", f'up to {geometry["bars_per_layer"]} of {part["bar"]}, {geometry["least_clear_mm"]:.0f} mm clear '
                                        'apart or more'),
             ("Beam bars no further apart than", f'{max(geometry["crack_spacing_limit_mm"], 0):.0f} mm between centres, to keep cracks fine'),
             ("Largest stone in the concrete", f'{assumed["aggregate_mm"]:g} mm'),
             ("Spacing of stirrups and ties", f'in steps of {assumed["spacing_step_mm"]:g} mm, never below {assumed["least_spacing_mm"]:g} mm')]
    if "columns" in block:
        row = block["columns"]["stories"][0]
        facts.insert(3, ("Gap between column bars", f'{min(row["clear_spacing_mm"].values()):.0f} mm in {escape(row["id"])} · at least '
                                                    f'{row["least_clear_mm"]:.0f} mm'))
    return '<dl class="fact-grid">' + "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"


def beam_side(report: dict) -> str:
    part = report[KEY]["beams"]
    drawn = part["cutoffs"]["drawn"]
    if not drawn:
        return ""
    index = drawn["member"]
    row, bar = part["beams"][index], part["bar"]
    cuts, faces, clear = row["cutoffs"], row["faces"], row["cutoffs"]["clear_mm"]
    scale = SIDE_SPAN / clear
    left, right = SIDE_COLUMN, SIDE_COLUMN + SIDE_SPAN
    shapes = [f'<rect class="layout-concrete" x="{left:g}" y="{SIDE_TOP:g}" width="{SIDE_SPAN:g}" height="{SIDE_DEPTH:g}"/>']
    shapes += [f'<rect class="layout-column" x="{x:g}" y="{SIDE_TOP - 26:g}" width="{SIDE_COLUMN:g}" height="{SIDE_DEPTH + 52:g}"/>'
               for x in (0.0, right)]
    spoken = []
    for face, name in ((TOP, "top"), (BOTTOM, "bottom")):
        sense = 1 if face == TOP else -1
        level = SIDE_TOP + 9 if face == TOP else SIDE_TOP + SIDE_DEPTH - 9
        held = faces["midspan"][face]["bars"] - max(sum(entry["bars"] for entry in cuts[face][end]["short_of_column"]) for end in ENDS)
        shapes.append(f'<line class="layout-run" x1="6" y1="{level:g}" x2="{right + SIDE_COLUMN - 6:g}" y2="{level:g}"/>')
        note = SIDE_TOP - 9 if face == TOP else SIDE_TOP + SIDE_DEPTH + 17
        shapes.append(f'<text x="{left + SIDE_SPAN / 2:g}" y="{note:g}" text-anchor="middle">{bars_text(held, bar)} all the way</text>')
        spoken.append(f"{held} {name} bars run all the way")
        for end in ENDS:
            for order, entry in enumerate(cuts[face][end]["beyond_column"], start=1):
                reach, y = entry["length_mm"] * scale, level + sense * 13 * order
                near, far = (6.0, left + reach) if end == "start" else (right + SIDE_COLUMN - 6, right - reach)
                shapes.append(f'<line class="layout-run" x1="{near:g}" y1="{y:g}" x2="{far:.1f}" y2="{y:g}"/>')
                anchor, at = ("start", far + 5) if end == "start" else ("end", far - 5)
                shapes.append(f'<text class="layout-length" x="{at:.1f}" y="{y + 4:g}" text-anchor="{anchor}">+{bars_text(entry["bars"], bar)}, '
                              f'{entry["length_mm"]:,.0f}</text>')
                spoken.append(f'{entry["bars"]} more at the {name} end {entry["length_mm"]:,.0f} mm from the {end} column')
        for end in ENDS:
            for order, entry in enumerate(cuts[face][end]["short_of_column"], start=1):
                begin, stop = entry["from_mm"] * scale, SIDE_SPAN + SIDE_COLUMN - 6 if end == "start" else -SIDE_COLUMN + 6
                near = left + (begin if end == "start" else SIDE_SPAN - begin)
                y = level + sense * 13 * order
                shapes.append(f'<line class="layout-run" x1="{near:.1f}" y1="{y:g}" x2="{left + stop:g}" y2="{y:g}"/>')
                anchor, at = ("end", near - 5) if end == "start" else ("start", near + 5)
                shapes.append(f'<text class="layout-length" x="{at:.1f}" y="{y + 4:g}" text-anchor="{anchor}">+{bars_text(entry["bars"], bar)} from '
                              f'{entry["from_mm"]:,.0f}</text>')
                spoken.append(f'{entry["bars"]} more {name} bars begin {entry["from_mm"]:,.0f} mm from the {end} column')
    label = f'Side view of the beam with the most bars: {"; ".join(spoken)}.'
    member = (report["members"] if "members" in report else report["member_forces"])["beams"][index]
    return f'''<figure class="panel layout-figure layout-side"><svg viewBox="0 0 {2 * SIDE_COLUMN + SIDE_SPAN:g} {SIDE_TOP + SIDE_DEPTH + 30:g}"
      role="img" aria-label="{escape(label)}">{"".join(shapes)}</svg><figcaption>Where the bars end, seen from the side: the beam with the
      most bars, {escape(workspace_beam_design.place(report, index))} in story {escape(member["level"])}. Lengths in mm from the column
      face; the height is not to scale.</figcaption></figure>'''


def length_cell(entries: list) -> str:
    if not entries:
        return "<td>None</td>"
    return f'<td>{" · ".join(format(entry["length_mm"], ",.0f") for entry in entries)}</td>'


def cutoff_section(report: dict) -> str:
    if not with_cutoffs(report):
        return ""
    part = report[KEY]["beams"]
    block, rows, inside = part["cutoffs"], [], any(row["short_bottom_bars"] for row in part["stories"])
    for row in reversed(part["stories"]):
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{length_cell(row["top_lengths_mm"])}{length_cell(row["bottom_lengths_mm"])}'
                    + (f'<td>{row["short_bottom_bars"] or "None"}</td>' if inside else "") + "</tr>")
    exception = (", except in the beams counted on the right of the table: there an earthquake bends the beam most to one side of the middle, and some bottom "
                 "bars reach only one of the two columns") if inside else ""
    saved = 1 - block["steel_kg"] / block["steel_uncut_kg"] if block["steel_uncut_kg"] else 0.0
    return f'''<h3>Where the beam bars may end</h3>
      <p>The bars added at a column are needed only near it, because the bending fades towards the middle of the beam. This is how far
      they must reach into the span, measured from the face of the column. The other bars run all the way{exception}. Where there are
      two lengths, some of the added bars stop first and the rest later, because no more than half may end at one place.</p>
      {beam_side(report)}
      <div class="panel table-scroll" role="region" aria-label="Lengths of the added beam bars of every story" tabindex="0"><table><thead><tr>
      <th scope="col">Story</th><th scope="col">Added top bars, longest (mm)</th><th scope="col">Added bottom bars, longest (mm)</th>
      {'<th scope="col">Beams with one-sided bottom bars</th>' if inside else ""}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>
      <p>The main bars of all beams weigh <strong>{block["steel_kg"] / 1000:,.1f} t</strong> with these lengths, {saved * 100:.0f} % less than if
      every bar ran from column to column. Hooks, laps and waste come on top. The CSV file gives the pieces of every beam.</p>'''


def closer_ties(report: dict) -> str:
    columns = report[KEY].get("columns")
    if not columns or not columns["counts"]["closer_ties"]:
        return ""
    return (f'<p><strong>Closer ties.</strong> At {columns["counts"]["closer_ties"]} columns the beams with these bars are as strong as the '
            'columns, or the two could not be compared. Their ties are no further apart than half the smaller column width over the full '
            'height, with a crosstie each way (KDS 41 17 00, 9.5.1 (2)).</p>')


def cutoff_scope(report: dict) -> str:
    if rc_cutoffs.CHECK in report["checks"] and not with_cutoffs(report):
        return " Where bars may end is not worked out, because the beams are too narrow for two bars side by side."
    if not with_cutoffs(report):
        return " <strong>This result was saved before Windforma worked out where bars may end along the span.</strong>"
    return (' Bars end by KDS 14 20 52, 4.4: past the point where the bars left are strong enough by the effective depth or 12 bar diameters, '
            'at least the anchorage length from the column, and only where the shear is at most two thirds of the strength there or the bars '
            'left are twice what is needed. A third of the top bars runs past the point where the bending changes sides. The moments along '
            'the span come from the floor loads of the analysis; between the sections of an earthquake analysis they are taken as '
            'straight lines, which is on the safe side.')


def legs_text(report: dict) -> str:
    return ("Stirrups have two legs, and more where bars between the corners must be held." if is_special(report) else
            "Stirrups have two legs.")


def limit_rows(report: dict) -> str:
    rows = []
    for row in report[KEY][rc_special.KEY]["limits"]:
        name, unit = LIMIT_NAMES[row["name"]]
        shown = [f'{value:,.0f} {unit}' if unit else f"{value:.2f}" for value in (row["value"], row["limit"])]
        rows.append(f'<tr><th scope="row">{name}</th><td>{shown[0]}</td><td>{"at least" if row["at_least"] else "at most"} {shown[1]}</td>'
                    f'<td>{row["clause"]}</td><td>{"Met" if row["adequate"] else "<strong>Not met</strong>"}</td></tr>')
    return "".join(rows)


def special_rows(report: dict) -> str:
    block, members, rows = report[KEY], report["member_forces"], []
    for story in reversed(block["beams"]["stories"]):
        beams = [row["stirrups"]["capacity"] for beam, row in zip(members["beams"], block["beams"]["beams"], strict=True)
                 if beam["level"] == story["id"] and row]
        columns = [row for column, row in zip(members["columns"], block["columns"]["columns"], strict=True)
                   if column["story"] == story["id"]]
        shears = [part for row in columns for part in row["capacity"].values()]
        most = max(shears, key=lambda part: part["shear_n"])
        ratio = next(row for row in block["joints"]["stories"] if row["id"] == story["id"]).get("strength_ratio")
        beam = f'{max(row["ends"]["shear_n"] for row in beams) / 1000:,.0f}' if beams else "Not placed"
        rows.append(f'<tr><th scope="row">{escape(story["id"])}</th><td>{beam}</td><td>{most["shear_n"] / 1000:,.0f}</td>'
                    f'<td>{max(row["ties"]["leg_distance_mm"] for row in columns):,.0f}</td>'
                    f'<td>{format(ratio["value"], ".2f") if ratio else "Not compared"}</td></tr>')
    return "".join(rows)


def special_section(report: dict) -> str:
    if not is_special(report):
        return ""
    return f'''<h3>Special moment frame</h3>
      <p>This system is meant to survive a strong earthquake by letting its beams bend beyond the strength of their steel, again and
      again, without breaking. So the beams and columns must never fail in shear first. Windforma takes the bars as placed, lets them
      reach 1.25 times their yield strength, and designs the hoops for the shear that goes with it (KDS 14 20 80, 4.4.4 and 4.5.5),
      not for the smaller forces of the analysis.</p>
      <div class="panel table-scroll" role="region" aria-label="Shear at the strength of the bars of every story" tabindex="0"><table><thead><tr>
      <th scope="col">Story</th><th scope="col">Beam shear when its bars yield (kN)</th><th scope="col">Column shear (kN)</th>
      <th scope="col">Column bars held every (mm)</th><th scope="col">Columns ÷ beams</th></tr></thead><tbody>{special_rows(report)}</tbody></table></div>
      <p>The beam shear adds the factored weight on the beam. Near the columns the concrete counts for nothing where the earthquake makes up
      at least half of it, and the hoops carry it all. The column shear takes both ends at the strength of the column over the axial
      forces of the earthquake, but no more than the beams at that joint can pass on, and never less than the analysis gives. The column
      ends also get enough ties to hold the concrete core, 0.09 or 0.3 (A<sub>g</sub> / A<sub>ch</sub> − 1) times s h<sub>c</sub> f<sub>ck</sub> /
      f<sub>yh</sub> (4.5.4 (1)), no further apart than a quarter of the column width, 6 bar diameters and 100 to 150 mm by the distance of
      the held bars (4.5.4 (2)). Between the ends they stay within 6 bar diameters and 150 mm (4.5.4 (6)).</p>
      <div class="panel table-scroll" role="region" aria-label="Size limits of a special moment frame" tabindex="0"><table><thead><tr>
      <th scope="col">Size limit</th><th scope="col">Here</th><th scope="col">Limit</th><th scope="col">KDS 14 20 80</th><th scope="col">Result</th></tr>
      </thead><tbody>{limit_rows(report)}</tbody></table></div>
      <p>Not worked out: slab bars, which make the beams stronger and raise their shear and the strength asked of the columns (4.5.2
      (2)), columns that stand on walls (4.5.4 (5)), couplers and welds (4.1.6 and 4.1.7), and the ties at the foundation.</p>'''


def seismic_scope(report: dict) -> str:
    if report[KEY]["beams"]["hoop_zone_mm"] is None:
        return " Seismic detailing is not included."
    if is_special(report):
        return (' Every section of a beam has at least 1.4 b d / f<sub>y</sub> of steel at the top and at the bottom and at most 2.5 % (KDS 14 20 80, '
                '4.4.2 (1)); the bars as placed keep the bottom strength at a column at half of the top and every section at a quarter of the '
                'strongest end (4.4.2 (2)). Stirrups and ties are closed, with 135° hooks. In the hoops of the beam ends every other bar is held '
                'by a leg (4.4.3 (3)).')
    return (' Hoops at the member ends follow KDS 14 20 80, 4.3.4 and 4.3.5: the first within 50 mm of the column in beams and within half a '
            'spacing of the joint in columns, closed, with 135° hooks. The bars as placed also keep the bottom strength at a column at '
            'one third of the top and every section at one fifth of the strongest end (4.3.4 (1)).')


def design_section(report: dict) -> str:
    if not present(report):
        return ""
    part = report[KEY]["beams"]
    shown, panel = figure(report), f'<div class="panel padded reading-panel">{reading(report)}</div>'
    skin = (" <strong>These beams are deeper than 900 mm and also need thin bars along their sides</strong> (KDS 14 20 20, 4.2.3 (6)), "
            "which are not placed here." if part["skin_bars_needed"] else "")
    steep = (" <strong>For steel above 550 MPa KDS 14 20 52, 4.1.2 (5) sets extra conditions on the anchorage that are not checked.</strong>"
             if part["anchorage"]["conditions_above_550_mpa_not_checked"] else "")
    return f'''<section class="diagnostics load-combinations bar-layout" aria-labelledby="bars-heading">
      <h2 id="bars-heading">Bar arrangement</h2>
      {verdict(report)}
      {f'<div class="layout-overview">{shown}{panel}</div>' if shown else panel}
      <p>The sections above say how many square millimetres of steel are needed. This one turns that into bars you can order and
      place: how many, how thick, in how many layers, and how far apart the stirrups and ties stand. The strength of each section is
      then worked out again from the bars as placed. Each value is the largest number of bars, or the closest spacing, of its story;
      the CSV files list every beam and column.</p>
      <h3>Beams</h3>
      {beam_table(report)}
      {cutoff_section(report)}
      {column_table(report)}
      {closer_ties(report)}
      {special_section(report)}
      {lengths(report)}
      {lap_text(report)}
      <div class="panel padded">{basis(report)}</div>
      <p class="assumptions">All beams use one bar size and all columns of a story another, for simple building. Every beam keeps a
      bar in each corner of its stirrups; at least a sixth of the top steel runs through midspan and a quarter of the bottom steel into the
      columns (KDS 14 20 50, 4.7.1; KDS 14 20 52, 4.4.2 (1)), and beams in line get equal bars where they meet, so that the bars run
      through the joint. Clear gaps follow KDS 14 20 50, 4.2.2, cover 4.3.1 for members indoors, and the gap that keeps cracks fine
      KDS 14 20 20, 4.2.3 (4) for a dry room with two thirds of f<sub>y</sub> in the bars. <strong>Outdoors, in the ground or near the sea more
      cover is needed.</strong> {legs_text(report)} Column ties hold every corner bar and every other bar, or every bar where the gap
      is 150 mm or more (KDS 14 20 50, 4.4.2 (3)). A column is judged at the loading that set its steel, with its
      corner bars at the entered distance from both faces. Anchorage takes the shorter of
      the two methods of KDS 14 20 52, 4.1.2, without counting stirrups in the general one.{seismic_scope(report)}{skin}{steep}{cutoff_scope(report)} Not
      included: clashes between beam and column bars, slab bars, torsion bars, column starter bars and
      foundations. <strong>This is a first arrangement for a structural engineer to check, not a construction drawing.</strong> Bar sizes
      are those of KS D 3504. The limits of the designs above apply here too.</p></section>'''


def facts_row(report: dict):
    if not present(report):
        return None
    chosen = report[KEY]["inputs"]
    names = {"beam_bar": "beam bars", "column_bar": "column bars", "tie_bar": "stirrups and ties"}
    entered = [f"{names[key]} {value}" for key, value in chosen.items() if value]
    return "Bar arrangement", f'{" · ".join(entered)}, as entered' if entered else "bar sizes chosen by Windforma"


def cutoff_item(report: dict):
    if rc_cutoffs.CHECK not in report["checks"] or not with_cutoffs(report):
        return None
    return (rc_cutoffs.CHECK, "Moments along the beams",
            'From the forces at one end and the floor loads, the moments along every beam have to arrive at the solved moments at '
            f'midspan and at the other end, in every load case. Largest relative difference {report["errors"][rc_cutoffs.ERROR]:.1e}.')


def check_item(report: dict):
    if CHECK not in report["checks"] or not present(report):
        return None
    return (CHECK, "Strength of the bars as placed",
            'The strength of every beam section with its real bars, layer by layer, is found a second time with another solver and '
            'moments taken about the concrete block; the columns are integrated again over the outline of the compressed concrete, and '
            f'the joints from the free body of their upper half. Largest relative difference {report["errors"][ERROR]:.1e}.')
