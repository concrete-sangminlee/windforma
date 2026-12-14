"""Present the accidental torsion of a response spectrum result: where the force is moved to and what the twist adds."""

from html import escape

from .accidental_torsion import KEY, SUITE_DRIFT_KEY
from .seismic_design import AMPLIFIED_CATEGORIES, CATEGORY_KEY, KEY as DESIGN_KEY


VIEW_WIDTH = 420
PLAN_CENTRE_X = 172
ABOVE_PLAN = 48
BELOW_PLAN = 44
PLAN_SPACE = (224, 170)
OVERHANG = 16
HEAD = (7, 3.5)


def metres(value):
    return f"{value:.3g}"


def plan_figure(report):
    frame, directions = report["frame"], report[KEY]["directions"]
    xs, ys = frame["column_lines_x_m"], frame["column_lines_y_m"]
    length, width = frame["plan_m"]
    scale = min(PLAN_SPACE[0] / length, PLAN_SPACE[1] / width)
    half_w, half_h = length * scale / 2, width * scale / 2
    cx, cy = PLAN_CENTRE_X, ABOVE_PLAN + half_h
    height = ABOVE_PLAN + 2 * half_h + BELOW_PLAN
    left, right, top, bottom = cx - half_w, cx + half_w, cy - half_h, cy + half_h
    middle_x, middle_y = (xs[0] + xs[-1]) / 2, (ys[0] + ys[-1]) / 2
    parts = [f'<rect class="plan-outline" x="{left:.2f}" y="{top:.2f}" width="{2 * half_w:.2f}" height="{2 * half_h:.2f}"/>']
    parts += [f'<circle class="plan-column" cx="{cx + (x - middle_x) * scale:.2f}" cy="{cy - (y - middle_y) * scale:.2f}" r="2.4"/>'
              for x in xs for y in ys]
    spoken = []
    if "x" in directions:
        offset = directions["x"]["eccentricity_m"]
        tip = right + OVERHANG
        for sign in (-1, 1):
            y = cy + sign * offset * scale
            parts.append(f'<line class="force-line force-x" x1="{left - OVERHANG:.2f}" y1="{y:.2f}" x2="{tip - HEAD[0]:.2f}" y2="{y:.2f}"/>'
                         f'<polygon class="force-head force-x" points="{tip:.2f},{y:.2f} {tip - HEAD[0]:.2f},{y - HEAD[1]:.2f} '
                         f'{tip - HEAD[0]:.2f},{y + HEAD[1]:.2f}"/>')
        parts.append(f'<text class="plan-label" x="{tip + 8:.2f}" y="{cy - 3:.2f}">Force along X</text>'
                     f'<text class="plan-note" x="{tip + 8:.2f}" y="{cy + 12:.2f}">± {metres(offset)} m</text>')
        spoken.append(f"{metres(offset)} m to either side of the centre for the force along X")
    if "y" in directions:
        offset = directions["y"]["eccentricity_m"]
        tip = top - OVERHANG
        for sign in (-1, 1):
            x = cx + sign * offset * scale
            parts.append(f'<line class="force-line force-y" x1="{x:.2f}" y1="{bottom + OVERHANG:.2f}" x2="{x:.2f}" y2="{tip + HEAD[0]:.2f}"/>'
                         f'<polygon class="force-head force-y" points="{x:.2f},{tip:.2f} {x - HEAD[1]:.2f},{tip + HEAD[0]:.2f} '
                         f'{x + HEAD[1]:.2f},{tip + HEAD[0]:.2f}"/>')
        parts.append(f'<text class="plan-label" x="{cx:.2f}" y="{tip - 10:.2f}" text-anchor="middle">Force along Y · ± '
                     f'{metres(offset)} m</text>')
        spoken.append(f"{metres(offset)} m for the force along Y")
    parts.append(f'<circle class="plan-centre" cx="{cx}" cy="{cy:.2f}" r="4.5"/>'
                 f'<path class="plan-cross" d="M{cx - 8},{cy:.2f}H{cx + 8}M{cx},{cy - 8:.2f}V{cy + 8:.2f}"/>')
    parts.append(f'<text class="plan-note" x="{cx:.2f}" y="{bottom + OVERHANG + 20:.2f}" text-anchor="middle">{metres(length)} m</text>'
                 f'<text class="plan-note" x="{left - OVERHANG - 10:.2f}" y="{cy:.2f}" text-anchor="middle" '
                 f'transform="rotate(-90 {left - OVERHANG - 10:.2f} {cy:.2f})">{metres(width)} m</text>')
    label = (f"Floor plan of {metres(length)} by {metres(width)} m with the columns and the centre of mass. The seismic force is "
             f'assumed to act {" and ".join(spoken)}.')
    return f'''<figure class="panel torsion-plan"><svg viewBox="0 0 {VIEW_WIDTH} {height:.0f}" role="img" aria-label="{escape(label)}">
      {"".join(parts)}</svg><figcaption>Plan between the outer column lines. Dots are columns and the ring is the centre of
      mass. Each dashed line is a position the seismic force is assumed to act in: 5 % of the plan dimension to either side.
      X runs to the right and Y upwards.</figcaption></figure>'''


def suite(report):
    return SUITE_DRIFT_KEY in report["levels"][0]


def twisted_drift(report, level, axis):
    return level[SUITE_DRIFT_KEY][axis] if suite(report) else level["drift_ratio"][axis]


def largest_share(report, axis):
    shares = []
    for level in report["levels"]:
        drift = twisted_drift(report, level, axis)
        base = drift["value"] - drift["accidental_torsion"]
        shares.append((drift["accidental_torsion"] / base if base > 0 else 0.0, level["id"]))
    return max(shares, key=lambda item: item[0])


def shear_name(report):
    if suite(report):
        rule = "mean" if report["statistic"]["rule"] == "mean" else "largest"
        return f"story shear of the suite (the {rule} of the record peaks)"
    return "combined story shear"


def verdict(report):
    twist, code = report[KEY], report.get(DESIGN_KEY)
    axis, worst = max(((axis, direction["largest_ratio"]) for axis, direction in twist["directions"].items()),
                      key=lambda item: item[1]["value"])
    limit = twist["irregular_above"]
    found = (f'The larger end of a floor moves up to <strong>{worst["value"]:.3f}</strong> times the mean of its two ends, in '
             f'{escape(worst["story"])} along {axis.upper()}.')
    if not twist["irregular"]:
        return (f'{found} That is not above {limit:g}, so the building is <strong>not torsionally irregular</strong> '
                '(Table 5.3-1, type H-1).')
    irregular = f'{found} That is above {limit:g}: the building has the <strong>torsional irregularity H-1</strong> of Table 5.3-1.'
    if not code:
        return (f'{irregular} In seismic design category C or D the torsional moments then have to be multiplied by '
                'A<sub>x</sub> (§7.2.6.5). Choose Design values to KDS 41 17 00 to have the category worked out and the factor '
                'applied.')
    category = code[CATEGORY_KEY]["governing"]
    if code[KEY]["amplified"]:
        return (f'{irregular} In seismic design category {category} the torsional moment of every story is multiplied by '
                f'A<sub>x</sub>, up to <strong>{code[KEY]["largest_amplification"]:.3f}</strong> here (§7.2.6.5).')
    return (f'{irregular} The amplification A<sub>x</sub> of §7.2.6.5 belongs to seismic design categories '
            f'{" and ".join(AMPLIFIED_CATEGORIES)}; this building is in category {category}, so the moments are used as they are.')


def reading(report):
    twist = report[KEY]
    points = [
        'Nobody knows exactly where the weight of a real floor sits, or how stiff each frame really is. KDS therefore moves the '
        f'seismic force by <strong>{twist["eccentricity_share"] * 100:g} %</strong> of the plan dimension to either side of the '
        'centre of mass (§7.2.6.4). Off centre, the force also twists the floors.',
    ]
    for axis, direction in twist["directions"].items():
        share, story = largest_share(report, axis)
        points.append(
            f'Along {axis.upper()} the force is moved by <strong>{metres(direction["eccentricity_m"])} m</strong>, '
            f'{twist["eccentricity_share"] * 100:g} % of the {metres(direction["plan_dimension_m"])} m across it. The twist adds up '
            f'to <strong>{share * 100:.1f} %</strong> to the drift at the plan edge ({escape(story)}).')
    points.append(verdict(report))
    return '<ul class="reading">' + "".join(f"<li>{point}</li>" for point in points) + "</ul>"


def story_moments(report):
    twist, code = report[KEY], report.get(DESIGN_KEY)
    axes = list(twist["directions"])
    if code and KEY in code:
        return {level["id"]: level["design_torsional_moment_nm"] for level in code["levels"]}
    return {row["id"]: {axis: twist["directions"][axis]["stories"][k]["torsional_moment_nm"] for axis in axes}
            for k, row in enumerate(twist["directions"][axes[0]]["stories"])}


def story_table(report):
    twist = report[KEY]
    axes = list(twist["directions"])
    moments = story_moments(report)
    designed = DESIGN_KEY in report and KEY in report[DESIGN_KEY]
    rows = []
    for k in reversed(range(len(report["levels"]))):
        name = report["levels"][k]["id"]
        cells = [f'{moments[name][axis] / 1000:,.0f}' for axis in axes]
        cells += [f'{twist["directions"][axis]["stories"][k]["displacement_ratio"]:.3f}' for axis in axes]
        cells += [f'{twist["directions"][axis]["stories"][k]["amplification_factor"]:.3f}' for axis in axes]
        rows.append(f'<tr><th scope="row">{escape(name)}</th>' + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    moment = "Design moment" if designed else "Moment"
    heads = "".join(f'<th scope="col">{label} {axis.upper()}{unit}</th>' for label, unit in (
        (moment, " (kN·m)"), ('<span class="symbol">δ<sub>max</sub> / δ<sub>avg</sub></span>', ""),
        ('<span class="symbol">A<sub>x</sub></span>', "")) for axis in axes)
    return f'''<div class="panel table-scroll" role="region" aria-label="Accidental torsion of every story" tabindex="0"><table>
      <thead><tr><th scope="col">Story</th>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'''


def table_note(report):
    twist, code = report[KEY], report.get(DESIGN_KEY)
    ratio = ('δ<sub>max</sub> / δ<sub>avg</sub> is the larger end displacement of the floor over the mean of its two ends, with '
             'the force off centre.')
    if code and KEY in code:
        factor = (" × A<sub>x</sub>" if code[KEY]["amplified"] else "")
        applied = ("A<sub>x</sub> is applied." if code[KEY]["amplified"] else
                   "A<sub>x</sub> is listed for reference and not applied: " + (
                       "no floor is above the limit of " f'{twist["irregular_above"]:g}.' if not twist["irregular"] else
                       f'it belongs to seismic design categories {" and ".join(AMPLIFIED_CATEGORIES)}.'))
        return (f'The moment is the torsional moment about the vertical axis for member design: the design story shear × the '
                f'eccentricity{factor}, acting in either sense. {ratio} {applied}')
    return (f'The moment is elastic: the {shear_name(report)} × the eccentricity, acting in either sense. {ratio} '
            'A<sub>x</sub> = (δ<sub>max</sub> / (1.2 δ<sub>avg</sub>))², between 1 and '
            f'{twist["largest_amplification"]:g}, is listed for reference; whether it applies depends on the seismic design '
            'category.')


def torsion_section(report):
    twist = report.get(KEY)
    if not twist:
        return ""
    stiffness = " with its P-Δ stiffness" if "p_delta" in report else ""
    if suite(report):
        added = ("the largest edge drift of the twist is added to the story drift of the suite. That drift is the largest at "
                 "either plan edge and the twist may be largest at the other one, so the sum is on the safe side. The drift "
                 "charts, the story table and the drift limit check above show the records alone; the KDS design drift includes "
                 "the twist")
        within = "every time history"
    else:
        added = ("the edge drift of the twist is added to the combined drift of the modes at each plan edge, in the less "
                 "favourable sense")
        within = "the 3D modal analysis"
    return f'''<section class="diagnostics accidental-torsion" aria-labelledby="torsion-heading">
      <h2 id="torsion-heading">Accidental torsion</h2>
      <div class="torsion-overview">{plan_figure(report)}<div class="panel padded reading-panel">{reading(report)}</div></div>
      <p>{table_note(report)}</p>
      {story_table(report)}
      <p class="assumptions">Windforma applies the accidental torsion as static floor torques on the same frame{stiffness}. The
      torsional moment of a story is its {shear_name(report)} times the eccentricity ({escape(twist["code"])} §7.2.6.4), and
      {added}. The displacement ratio of Table 5.3-1 and A<sub>x</sub> of Eq. (7.2-11) come from one static solution under
      the floor forces that give these story shears, moved to either side. A<sub>x</sub> is taken from that solution
      without iteration and is never below 1. The plan dimension is the distance between the outer column lines; a floor
      that reaches beyond them needs a larger eccentricity. Torsion from an uneven column layout is part of {within}
      itself.</p></section>'''
