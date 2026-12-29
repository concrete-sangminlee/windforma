"""Present the member forces of a response spectrum result combined with gravity loads by KDS 41 12 00."""

from html import escape

from . import workspace_snow
from .load_combinations import DEAD, DESIGN_KEY, KEY, LIVE, ONE_FLOOR, REDUCED_LIVE_FACTOR, ROOF_IN_USE, ROOF_LIVE, SNOW, UNUSED_ROOF_KN_M2
from .member_forces import KEY as MEMBERS_KEY
from .seismic_design import KEY as SEISMIC_KEY
from .time_history import PERMANENT_KEY


COMBINATION_FILE = "load-combinations.csv"
QUANTITIES = (("columns", "compression_n", "Column compression", "kN"), ("columns", "tension_n", "Column tension", "kN"),
              ("columns", "moment_nm", "Column moment", "kN·m"), ("columns", "shear_n", "Column shear", "kN"),
              ("beams", "end_moment_nm", "Beam end moment", "kN·m"), ("beams", "midspan_moment_nm", "Beam midspan moment", "kN·m"),
              ("beams", "shear_n", "Beam shear", "kN"))
CASE_NAMES = {DEAD: "Dead load D", LIVE: "Live load L", ROOF_LIVE: "Roof live load Lr", SNOW: "Snow S"}


def block(report):
    code = report.get(SEISMIC_KEY)
    return code.get(DESIGN_KEY) if code else None


def present(report):
    return bool(block(report)) and KEY in report


def formulas(combos):
    return {row["equation"]: row["formula"] for row in combos["combinations"]}


def place(report, kind, index):
    member = report[MEMBERS_KEY][kind][index]
    if kind == "columns":
        return f'the column at x {member["x_m"]:g} m, y {member["y_m"]:g} m'
    (x0, y0), (x1, y1) = member["start_xy_m"], member["end_xy_m"]
    return f'the {member["direction"].upper()} beam from ({x0:g}, {y0:g}) to ({x1:g}, {y1:g}) m'


def largest(combos, kind, quantity):
    rows = [(row[kind][quantity]["value"], row["id"], row[kind][quantity]) for row in combos["stories"] if row[kind][quantity]]
    return max(rows, key=lambda item: item[0]) if rows else None


def governed(combos, equation):
    return [label.lower() for kind, quantity, label, _ in QUANTITIES
            if any(row[kind][quantity] and row[kind][quantity]["combination"] == equation for row in combos["stories"])]


def equation(combos, name):
    return next(row.get("clause_equation", name) for row in combos["combinations"] if row["equation"] == name)


def reading(report, combos):
    names = formulas(combos)
    value, story, entry = largest(combos, "columns", "compression_n")
    text = (f'<p>The largest column compression is <strong>{value / 1000:,.0f} kN</strong>, in story {escape(story)} at '
            f'{place(report, "columns", entry["member"])}, under {escape(names[entry["combination"]])} '
            f'(KDS 41 12 00 Eq. {escape(equation(combos, entry["combination"]))}).')
    seismic = sorted({*governed(combos, "1.7-5"), *governed(combos, "1.7-7")})
    if seismic:
        text += (' The combinations with the earthquake govern somewhere for: ' + ", ".join(escape(name) for name in seismic)
                 + '.')
    else:
        text += ' The combinations with the earthquake govern nowhere: gravity alone sets every largest force.'
    pulled = largest(combos, "columns", "tension_n")
    if pulled:
        tension, where, row = pulled
        text += (f' Under {escape(names[row["combination"]])} a column pulls up: <strong>{tension / 1000:,.0f} kN</strong> of '
                 f'tension in story {escape(where)} at {place(report, "columns", row["member"])}, so its foundation and '
                 'splices have to hold it down.')
    else:
        text += ' No column goes into tension, not even under the lightest gravity with the earthquake, 0.9D + 1.0E.'
    return text + '</p>'


def gravity_loads(report, combos, equations):
    gravity = report[KEY]
    inputs, loads = gravity["inputs"], gravity["floor_load_n_m2"]
    dead = sorted({round(value / 1000, 2) for value in loads[DEAD]})
    dead_text = f'{dead[0]:g}' if len(dead) == 1 else f'{dead[0]:g} to {dead[-1]:g}'
    if combos["live_load_factor"] == REDUCED_LIVE_FACTOR:
        factor = (f'The live load is {inputs["live_load_kn_m2"]:g} kN/m², no more than '
                  f'{combos["reduced_live_limit_kn_m2"]:g} kN/m², and the floors are not parking or public assembly, so '
                  f'KDS 41 12 00 1.7.1 (2) lets its factor in Eq. {equations} drop to {REDUCED_LIVE_FACTOR:g}.')
    else:
        factor = f'The live load keeps its full factor of 1.0 in Eq. {equations}.'
    permanent = " that stays for good" if PERMANENT_KEY in report["model"] else ""
    walls = [value / 1000 for value in gravity.get("edge_wall_load_n_m", []) if value]
    walls = f" The outer walls in it, up to {max(walls):.1f} kN per metre, stand on the beams at the edge of the plan." if walls else ""
    return (f'Dead load D is the floor weight of the model{permanent} spread over the plan, {dead_text} kN/m².{walls} Live load L is '
            f'{inputs["live_load_kn_m2"]:g} kN/m² on every floor below the roof{roof_load(inputs)}{workspace_snow.sentence(report)} {factor}')


def roof_load(inputs):
    roof = inputs["roof_live_load_kn_m2"]
    if inputs.get(ROOF_IN_USE):
        return f' and {roof:g} kN/m² on the roof, which people use, so it counts as an ordinary live load there.'
    text = f' and roof live load L<sub>r</sub> {roof:g} kN/m² on the roof.'
    if roof < UNUSED_ROOF_KN_M2:
        return text + (f' <strong>KDS 41 12 00, Table 3.2-1 asks for {UNUSED_ROOF_KN_M2:g} kN/m² on a roof that nobody uses</strong>, before any '
                       'reduction for a large area.')
    if roof > UNUSED_ROOF_KN_M2:
        return text + (' <strong>If people use the roof, as a garden, terrace, walkway or for assembly, say so in the form:</strong> its load is then '
                       'an ordinary live load, which also acts together with the earthquake.')
    return text


def combination_list(combos):
    return '<ul class="combination-list">' + "".join(
        f'<li><span>Eq. {escape(row.get("clause_equation", row["equation"]))}</span> {escape(row["formula"])}</li>'
        for row in combos["combinations"]) + '</ul>'


def earthquake_of(report):
    directions = report[SEISMIC_KEY][MEMBERS_KEY]["directions"]
    if len(directions) > 1:
        return "with both directions and the accidental torsion"
    return (f'<strong>along {directions[0].upper()} only</strong>, with its accidental torsion: the members of the other direction are not '
            'designed for an earthquake')


def loads_note(report, combos):
    return (f'<p>{gravity_loads(report, combos, "(1.7-3) and (1.7-5)")} E is the design member force of the earthquake '
            f'above, {earthquake_of(report)}. Combinations:</p>{combination_list(combos)}')


def shown(combos):
    pulled = any(row["columns"]["tension_n"] for row in combos["stories"])
    return [row for row in QUANTITIES if pulled or row[1] != "tension_n"]


def story_table(combos):
    names = formulas(combos)
    quantities = shown(combos)
    rows = []
    for row in reversed(combos["stories"]):
        cells = []
        for kind, quantity, _, _ in quantities:
            entry = row[kind][quantity]
            if entry is None:
                cells.append('<td>None</td>')
                continue
            cells.append(f'<td>{entry["value"] / 1000:,.0f}<small>{escape(names[entry["combination"]])}</small></td>')
        rows.append(f'<tr><th scope="row">{escape(row["id"])}</th>{"".join(cells)}</tr>')
    heads = "".join(f'<th scope="col">{label} ({unit})</th>' for _, _, label, unit in quantities)
    return f'''<div class="panel table-scroll" role="region" aria-label="Largest combined member forces of every story"
      tabindex="0"><table><thead><tr><th scope="col">Story</th>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def combinations_section(report):
    if not present(report):
        return ""
    combos = block(report)
    return f'''<section class="diagnostics load-combinations" aria-labelledby="combinations-heading">
      <h2 id="combinations-heading">Member forces with gravity loads</h2>
      <div class="panel padded reading-panel">{reading(report, combos)}</div>
      {loads_note(report, combos)}
      <p>Each value is the largest of its kind among the members of that story, over every combination, with the
      combination that gives it underneath. A load other than the dead load is also left off where that is worse, as
      KDS 41 12 00 1.7 (2) asks, and the earthquake acts in whichever sense is worse. A column moment is the larger end
      moment about either axis; a beam end moment the larger of its two ends.{tension_note(combos)}</p>
      {story_table(combos)}
      {placement(report)}
      <p class="assumptions">KDS 41 17 00:2022 §8.1.2.1 sends the strength design combinations with the earthquake to the
      design loads of KDS 41 10 15, §1.5; its §14.4.2 names the same combinations as KDS 41 12 00, §1.7, which is the text
      Windforma follows. {gravity_model(report)}{workspace_snow.scope(report)} Wind, {workspace_snow.left_out(report)}, earth pressure,
      temperature and construction loads are not combined, and nor are the allowable stress combinations of 1.7.2.</p></section>'''


def placed(report):
    return "live_arrangements" in report[KEY]


def one_bay(report):
    return all(len(report["frame"][f"column_lines_{axis}_m"]) < 3 for axis in "xy")


def one_floor(report):
    if any(name.endswith(ONE_FLOOR) for name in report[KEY]["cases"]):
        return (": once with the same bays loaded on every floor, which bends the columns most, and once with only the floor of the beam loaded, "
                "which bends the beams most. The full live load on one floor alone is tried as well")
    return ""


def placement(report):
    if placed(report):
        return ('<p><strong>Live load on part of the floor.</strong> People and furniture do not fill every bay at once, and a loaded bay '
                'beside an empty one can bend a beam at midspan or a column more than a full floor does. Every combination therefore also '
                'runs with the live loads on every second bay and on any two bays side by side, along X and along Y, as KDS 14 20 10, 4.3.9 '
                f'(2) sets out{one_floor(report)}. Each force takes the worst of them.</p>')
    if one_bay(report) and any(name.endswith(ONE_FLOOR) for name in report[KEY]["cases"]):
        return ('<p><strong>Live load on one floor.</strong> Every combination runs with the live load on all floors and, for the beams, with the live load on '
                'their own floor alone, which bends them more because the floors above and below hold the columns less (KDS 14 20 10, 4.3.9 (1)). '
                'Each force takes the worse of the two.</p>')
    if any(report[KEY]["total_load_n"][case] > 0 for case in (LIVE, ROOF_LIVE)) and not one_bay(report):
        return ('<p><strong>This result was saved before Windforma placed the live load on part of the floor</strong> (KDS 14 20 10, 4.3.9): '
                'analyse again to allow for it.</p>')
    return ""


def staged(report):
    return "construction" in report[KEY]


def construction(report):
    if staged(report):
        return ('The dead load is analysed twice: placed on the finished frame in one step, and placed floor by floor on '
                'the frame built up to that floor, so that the shortening of the columns under the floors already built '
                'does not bend the floors above. Every combination takes, for each force, the worse of the two. Creep and '
                'shrinkage of the columns, which keep moving force between the members over the years, are not modelled.')
    return ('The dead load is placed on the finished frame in one step. Columns that carry more load for their size shorten '
            'more and drag the beams down with them, more in every story up the building, which a building levelled floor '
            'by floor as it is built shows less of. This result was saved before Windforma also placed the dead load floor '
            'by floor: analyse again to allow for it.')


def gravity_model(report):
    return (f'The slabs are not modelled: the load of every floor panel reaches its four edge beams by the 45° rule, as '
            f'triangles and trapezoids applied in {report[KEY]["segments_per_beam"]} uniform pieces per beam. The gravity '
            f'analysis is linear and first-order{"" if placed(report) else " and every live load covers a whole floor"}. {construction(report)} The whole '
            'floor weight of the model is spread over the plan, including the part that belongs to the beams and columns, '
            'so their self-weight is not added a second time.')


def tension_note(combos):
    if len(shown(combos)) == len(QUANTITIES):
        return ""
    return " No column goes into tension, so the table leaves column tension out."


def facts_row(report):
    gravity = report.get(KEY)
    if not gravity:
        return None
    inputs = gravity["inputs"]
    return ("Gravity loads", f'D floor weight · L {inputs["live_load_kn_m2"]:g} kN/m² · L<sub>r</sub> '
                             f'{inputs["roof_live_load_kn_m2"]:g} kN/m² · factor on L {gravity["live_load_factor"]:g}' + workspace_snow.fact(report))


def check_item(report):
    if "gravity_equilibrium" not in report["checks"]:
        return None
    totals = report[KEY]["total_load_n"]
    loads = " · ".join(f'{CASE_NAMES[case]} {totals[case] / 1000:,.0f} kN' for case in totals)
    twice = ", and under the dead load placed floor by floor" if staged(report) else ""
    if placed(report):
        twice += f', and under the live loads in each of {len(report[KEY]["live_arrangements"]["sets"])} arrangements'
    return ("gravity_equilibrium", "Gravity loads",
            f'Under each gravity load ({loads}){twice}, the columns of every story carry the floor loads above them, in '
            'force and in moment about both axes, and the two ends of every beam carry the load on it. Largest relative '
            'difference '
            f'{report["errors"]["gravity_equilibrium_relative"]:.1e}.')
