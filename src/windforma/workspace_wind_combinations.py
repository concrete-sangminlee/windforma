"""Present the member forces of a wind frame analysis combined with gravity loads by KDS 41 12 00."""

from html import escape

from .load_combinations import DESIGN_KEY, KEY, WIND
from .wind_combinations import MULTIPLIER
from .workspace_combinations import (
    COMBINATION_FILE, QUANTITIES, combination_list, formulas, gravity_loads, gravity_model, largest, story_table, tension_note,
)


FILE_LABEL = "Member forces under every load combination"


def present(report):
    return DESIGN_KEY in report and KEY in report


def place(report, kind, index):
    member = report["members"][kind][index]
    if kind == "columns":
        return f'the column at x {member["x_m"]:g} m, y {member["y_m"]:g} m'
    (x0, y0), (x1, y1) = member["start_xy_m"], member["end_xy_m"]
    return f'the {member["direction"].upper()} beam from ({x0:g}, {y0:g}) to ({x1:g}, {y1:g}) m'


def with_wind(combos):
    return {row["equation"] for row in combos["combinations"] if WIND in row["factors"]}


def governed(combos):
    names = with_wind(combos)
    return [label.lower() for kind, quantity, label, _ in QUANTITIES
            if any(row[kind][quantity] and row[kind][quantity]["combination"] in names for row in combos["stories"])]


def equation(combos, name):
    return next(row.get("clause_equation", name) for row in combos["combinations"] if row["equation"] == name)


def reading(report, combos):
    names = formulas(combos)
    value, story, entry = largest(combos, "columns", "compression_n")
    text = (f'<p>The largest column compression is <strong>{value / 1000:,.0f} kN</strong>, in story {escape(story)} at '
            f'{place(report, "columns", entry["member"])}, under {escape(names[entry["combination"]])} '
            f'(KDS 41 12 00 Eq. {escape(equation(combos, entry["combination"]))}).')
    wind = governed(combos)
    if wind:
        text += ' The combinations with the wind govern somewhere for: ' + ", ".join(escape(name) for name in wind) + '.'
    else:
        text += ' The combinations with the wind govern nowhere: gravity alone sets every largest force.'
    pulled = largest(combos, "columns", "tension_n")
    if pulled:
        tension, where, row = pulled
        text += (f' Under {escape(names[row["combination"]])} a column pulls up: <strong>{tension / 1000:,.0f} kN</strong> of '
                 f'tension in story {escape(where)} at {place(report, "columns", row["member"])}, so its foundation and '
                 'splices have to hold it down.')
    else:
        text += ' No column goes into tension, not even under the lightest gravity with the wind, 0.9D + 1.0W.'
    return text + '</p>'


def loads_note(report, combos):
    return (f'<p>{gravity_loads(report, combos, "(1.7-3) and (1.7-4)")} W is the member force under the CFD story loads '
            f'of this case, wind from {report["wind_from_deg"]:g}°, multiplied by <strong>{combos[MULTIPLIER]:g}</strong>, '
            f'the multiplier entered for this analysis. Combinations:</p>{combination_list(combos)}')


def combinations_section(report):
    if not present(report):
        return ""
    combos = report[DESIGN_KEY]
    return f'''<section class="diagnostics load-combinations" aria-labelledby="combinations-heading">
      <h2 id="combinations-heading">Member forces with gravity loads</h2>
      <div class="panel padded reading-panel">{reading(report, combos)}</div>
      {loads_note(report, combos)}
      <p>Each value is the largest of its kind among the members of that story, over every combination, with the
      combination that gives it underneath. A load other than the dead load is also left off where that is worse, as
      KDS 41 12 00 1.7 (2) asks: the wind acts in its one direction or not at all. A column moment is the larger end
      moment about either axis; a beam end moment the larger of its two ends.{tension_note(combos)}</p>
      {story_table(combos)}
      <p class="assumptions">The CFD story loads are mean loads of one steady field at the reference speed of the case.
      A design wind load also holds the gusts and belongs to the design wind speed, so the multiplier is yours to
      justify: the gust effect factor of your wind load calculation, times the square of the design wind speed over
      the reference speed of the case where the two differ. The factors 1.0 and 0.5 on W in KDS 41 12 00, 1.7.1 belong
      to a wind load at strength level. Only this wind direction is combined: run the other directions and give each
      member the worst of them. Across-wind and torsional wind loads from vortex shedding are not in a mean field.
      {gravity_model(report)} Earthquake, snow, rain, earth pressure, temperature and construction loads are not
      combined here, and nor are the allowable stress combinations of 1.7.2. Pattern live loads that skip spans,
      which the concrete and steel design codes ask for, are not applied.</p></section>'''
