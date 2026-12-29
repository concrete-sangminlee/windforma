"""Show what the floors of an earthquake analysis weigh and what that weight is made of."""

from html import escape

from .floor_weight import CONCRETE_KN_M3, KEY, STEEL_KN_M3, breakdown, read_build_up
from .time_history import GRAVITY_M_S2, PERMANENT_KEY


PARTS = (("slab_kn", "Slab"), ("beams_kn", "Beams"), ("columns_kn", "Columns"), ("finishes_kn", "Finishes"), ("partitions_kn", "Partitions"),
         ("facade_kn", "Outer walls"))


def plan_area(model: dict) -> float:
    return ((model["column_lines_x_m"][-1] - model["column_lines_x_m"][0]) * (model["column_lines_y_m"][-1] - model["column_lines_y_m"][0]))


def typical_floor(count: int) -> int:
    return min(1, max(count - 2, 0))


def answer(model: dict) -> dict:
    rows, area = breakdown(model, model[KEY]), plan_area(model)
    typical, roof = rows[typical_floor(len(rows))], rows[-1]
    return {name: {"mass_t": 1000.0 * sum(row.values()) / GRAVITY_M_S2 / 1000.0, "load_kn_m2": sum(row.values()) / area}
            for name, row in (("floor", typical), ("roof", roof))}


def section(report: dict) -> str:
    model = report["model"]
    if KEY not in model:
        return ""
    entered, area, heavier = read_build_up(model[KEY]), plan_area(model), PERMANENT_KEY in model
    permanent = model.get(PERMANENT_KEY, model["story_mass_kg"])
    rows = []
    for level, parts, own, mass in reversed(list(zip(report["levels"], breakdown(model, entered), permanent, model["story_mass_kg"], strict=True))):
        counted = 1000.0 * sum(parts.values()) / GRAVITY_M_S2
        typed = abs(own - counted) > 1e-6 * own
        cells = "".join(f'<td>{"–" if typed else format(parts[key] / area, ",.2f")}</td>' for key, _ in PARTS)
        rows.append(f'<tr><th scope="row">{escape(level["id"])}</th>{cells}<td>{own * GRAVITY_M_S2 / 1000 / area:,.2f}</td><td>{own / 1000:,.0f}</td>'
                    + (f"<td>{mass / 1000:,.0f}</td>" if heavier else "") + "</tr>")
    heads = "".join(f'<th scope="col">{label}</th>' for _, label in PARTS)
    shaken = ('<th scope="col">With stored goods and snow (t)</th>' if heavier else "")
    unit = CONCRETE_KN_M3 if entered["frame"] == "concrete" else STEEL_KN_M3
    return f'''<section class="diagnostics" aria-labelledby="weight-heading"><h2 id="weight-heading">What the floors weigh</h2>
      <p>Worked out from a slab of {entered["slab_mm"]:g} mm, finishes of {entered["finishes_kn_m2"]:g} kN/m² ({entered["roof_finishes_kn_m2"]:g} kN/m² on the roof),
      partition walls of {entered["partitions_kn_m2"]:g} kN/m² and outer walls of {entered["facade_kn_m2"]:g} kN per m² of wall. Slabs weigh {CONCRETE_KN_M3:g} kN/m³ and the
      beams and columns {unit:g} kN/m³. A floor carries half of the story above it and half of the story below it. With a live load, the outer walls stand on the beams at the
      edge of the plan and everything else is spread over the floor. Values are in kN per m² of the plan between the
      outer column lines; a floor whose mass was typed in shows its total only.</p>
      <div class="panel table-scroll" role="region" aria-label="Weight of every floor" tabindex="0"><table><thead><tr><th scope="col">Story</th>{heads}
      <th scope="col">Total (kN/m²)</th><th scope="col">Mass (t)</th>{shaken}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>'''
