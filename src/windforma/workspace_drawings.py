"""Show the reinforcement drawings of the marked beams and columns on the result pages."""

from html import escape

from . import rc_drawings
from .rc_drawings import CONCRETE, DIMENSIONS, GRID, MAIN, TIES


LABEL = "Reinforcement drawings"
CLASSES = {CONCRETE: "draw-concrete", MAIN: "draw-bar", TIES: "draw-tie", DIMENSIONS: "draw-dimension", GRID: "draw-concrete"}
GROUPS = (("plan", "Plans"), ("beam", "Beams"), ("column", "Columns"))
MARGIN = 0.02


def identifier(mark: str) -> str:
    return f"drawing-{mark.lower()}"


def shape(item: tuple) -> str:
    kind, layer = item[:2]
    if kind == "line":
        _, _, x1, y1, x2, y2 = item
        return f'<line class="{CLASSES[layer]}" x1="{x1:.0f}" y1="{-y1:.0f}" x2="{x2:.0f}" y2="{-y2:.0f}"/>'
    if kind == "path":
        points = " ".join(f"{x:.0f},{-y:.0f}" for x, y in item[2])
        return f'<{"polygon" if item[3] else "polyline"} class="{CLASSES[layer]}" points="{points}"/>'
    if kind == "circle":
        return f'<circle class="draw-dot" cx="{item[2]:.0f}" cy="{-item[3]:.0f}" r="{item[4]:.1f}"/>'
    _, _, x, y, height, anchor, text, turn, link = item
    turned = f' transform="rotate({-turn:.0f} {x:.0f} {-y:.0f})"' if turn else ""
    shown = f'<text x="{x:.0f}" y="{-y:.0f}" font-size="{height:.0f}" text-anchor="{anchor}"{turned}>{escape(text)}</text>'
    if link is None:
        return shown
    return f'<a href="#{identifier(link)}" data-drawing-open="{link}" aria-label="Show drawing {link}, {escape(text)}">{shown}</a>'


def picture(drawing: dict, view) -> str:
    left, low, right, high = view.box()
    pad = MARGIN * max(right - left, high - low)
    label = f'{view.name} of {drawing["title"][0].lower()}{drawing["title"][1:]}' if drawing["kind"] != "plan" else (
        f'{drawing["title"]} with the marks of the beams and columns, {drawing["where"]}')
    kind = f'is-{drawing["kind"]}-{view.name.lower()}'
    role = "group" if drawing["kind"] == "plan" else "img"
    return (f'<svg class="{kind}" viewBox="{left - pad:.0f} {-high - pad:.0f} {right - left + 2 * pad:.0f} {high - low + 2 * pad:.0f}" '
            f'role="{role}" aria-label="{escape(label)}">{"".join(shape(item) for item in view.items)}</svg>')


def caption(drawing: dict) -> str:
    if drawing["kind"] == "plan":
        return f'{drawing["title"]} · {escape(drawing["where"])}'
    return f'{drawing["title"]} · {escape(drawing["where"])} · {rc_drawings.times(drawing["count"])}'


def figure(drawing: dict, first: bool) -> str:
    views = "".join(picture(drawing, view) for view in drawing["views"])
    notes = "".join(f"<li>{escape(note)}</li>" for note in drawing["notes"])
    return f'''<figure class="panel drawing" id="{identifier(drawing["mark"])}" data-drawing="{drawing["mark"]}"{"" if first else " hidden"}>
      <figcaption><strong>{caption(drawing)}</strong></figcaption>
      <div class="drawing-views table-scroll is-{drawing["kind"]}" role="region" aria-label="{escape(drawing["title"])}" tabindex="0">{views}</div>
      <ul>{notes}</ul></figure>'''


def choice(found: list) -> str:
    groups = []
    for kind, label in GROUPS:
        chosen = "".join(f'<option value="{drawing["mark"]}">{caption(drawing)}</option>' for drawing in found if drawing["kind"] == kind)
        groups.append(f'<optgroup label="{label}">{chosen}</optgroup>' if chosen else "")
    return "".join(groups)


def section(report: dict) -> str:
    if not rc_drawings.present(report):
        return ""
    found = rc_drawings.drawings(report)
    counts = {kind: sum(1 for drawing in found if drawing["kind"] == kind) for kind, _ in GROUPS}
    beams = len(rc_drawings.members_of(report)["beams"])
    kinds = f'{beams} beams come down to <strong>{counts["beam"]}</strong> kinds'
    if counts["column"]:
        kinds += f', the {len(rc_drawings.members_of(report)["columns"])} columns to <strong>{counts["column"]}</strong>'
    passed = report["bar_layout"]["adequate"]
    warning = "" if passed else ('<p class="drift-summary"><span class="status exceeded">This arrangement does not pass every check: do not build '
                                 'from these drawings</span></p>')
    return f'''<section class="diagnostics load-combinations drawings" aria-labelledby="drawings-heading" data-drawings>
      <h2 id="drawings-heading">Reinforcement drawings</h2>{warning}
      <p>The same bars as above, drawn to scale. Beams that can be built alike share one mark, such as B1: the {kinds}. Start with a
      plan, find a beam or column, and select its mark to open its drawing.</p>
      <div class="drawing-tools screen-only"><label>Drawing<select data-drawing-choice>{choice(found)}</select></label>
      <label class="check-row"><input type="checkbox" data-drawing-print>Include every drawing when printing this page</label></div>
      {"".join(figure(drawing, order == 0) for order, drawing in enumerate(found))}
      <p class="assumptions">Blue: main bars. Orange: stirrups and ties. Above and below a beam its bars are drawn once more, one by one, with
      the length each must reach from the face of the column. Every beam of one mark gets the longest bars and the closest stirrups that any
      of them needs, and those lengths are checked again for each beam. <strong>{rc_drawings.FILE}</strong>, under the downloads, holds all
      drawings at full size in millimetres for a CAD program (DXF, release 12). Not drawn: laps in the beams, spacers, slab bars, foundation
      bars and bars that meet in the joints. <strong>A structural engineer has to check these drawings before anyone builds from
      them.</strong></p></section>'''
