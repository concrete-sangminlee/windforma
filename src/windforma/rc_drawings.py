"""Reinforcement drawings of the marked concrete beams and columns, in millimetres, for the page and as a DXF file."""

from math import ceil

from . import rc_bars, rc_beams, rc_columns, rc_marks
from .rc_bars import BARS
from .rc_beams import BOTTOM, ENDS, TOP


FILE = "reinforcement.dxf"
CONCRETE, MAIN, TIES, DIMENSIONS, TEXT, GRID = "CONCRETE", "MAIN_BARS", "TIES", "DIMENSIONS", "TEXT", "GRID"
COLOURS = {CONCRETE: 8, MAIN: 5, TIES: 1, DIMENSIONS: 3, TEXT: 7, GRID: 9}
BREAK_MM = 300.0
HOOK_TAIL_DIAMETERS = 12.0
TIE_HOOK_MM = 75.0
CAPITAL_SHARE = 0.72
SECTION_NAMES = {"start": "A", "midspan": "B", "end": "C"}


class View:
    def __init__(self, name: str, text: float):
        self.name, self.text, self.items = name, text, []

    def line(self, layer: str, x1: float, y1: float, x2: float, y2: float) -> None:
        self.items.append(("line", layer, x1, y1, x2, y2))

    def outline(self, layer: str, x: float, y: float, width: float, height: float) -> None:
        self.items.append(("path", layer, ((x, y), (x + width, y), (x + width, y + height), (x, y + height)), True))

    def path(self, layer: str, points: tuple) -> None:
        self.items.append(("path", layer, tuple(points), False))

    def dot(self, x: float, y: float, radius: float) -> None:
        self.items.append(("circle", MAIN, x, y, radius))

    def write(self, x: float, y: float, text: str, anchor: str = "middle", size: float = 1.0, turn: float = 0.0, link=None) -> None:
        self.items.append(("text", TEXT, x, y, self.text * size, anchor, text, turn, link))

    def across(self, x1: float, x2: float, y: float, text: str) -> None:
        tick = self.text * 0.35
        self.line(DIMENSIONS, x1, y, x2, y)
        for x in (x1, x2):
            self.line(DIMENSIONS, x - tick, y - tick, x + tick, y + tick)
        self.write((x1 + x2) / 2.0, y + self.text * 0.35, text)

    def up(self, y1: float, y2: float, x: float, text: str) -> None:
        tick = self.text * 0.35
        self.line(DIMENSIONS, x, y1, x, y2)
        for y in (y1, y2):
            self.line(DIMENSIONS, x - tick, y - tick, x + tick, y + tick)
        self.write(x + self.text * 0.5, (y1 + y2) / 2.0 - self.text * 0.35, text, "start")

    def box(self) -> tuple:
        xs, ys = [], []
        for item in self.items:
            if item[0] == "line":
                xs += [item[2], item[4]]
                ys += [item[3], item[5]]
            elif item[0] == "path":
                xs += [point[0] for point in item[2]]
                ys += [point[1] for point in item[2]]
            elif item[0] == "circle":
                xs += [item[2] - item[4], item[2] + item[4]]
                ys += [item[3] - item[4], item[3] + item[4]]
            else:
                _, _, x, y, height, anchor, text, turn, _ = item
                wide = 0.62 * height * len(text)
                left = {"start": 0.0, "middle": -wide / 2.0, "end": -wide}[anchor]
                if turn:
                    xs += [x - height, x + 0.3 * height]
                    ys += [y + left, y + left + wide]
                else:
                    xs += [x + left, x + left + wide]
                    ys += [y - 0.3 * height, y + height]
        return min(xs), min(ys), max(xs), max(ys)


def spread(count: int, first: int) -> list:
    order = [place for pair in zip(range(first), reversed(range(first)), strict=True) for place in pair]
    return list(dict.fromkeys(order))[:count]


def held(bars: int, legs: int) -> list:
    if legs - 2 >= bars - 2:
        return list(range(1, bars - 1))
    return list(range(2, bars - 1, 2))[:legs - 2] or ([(bars - 1) // 2] if legs > 2 and bars > 2 else [])


def millimetres(value: float) -> str:
    return f"{value:,.0f}"


def members_of(report: dict) -> dict:
    return report["members"] if "members" in report else report["member_forces"]


def present(report: dict) -> bool:
    return rc_marks.KEY in report.get(rc_bars.KEY, {}).get("beams", {})


def state_of(report: dict) -> dict:
    block, beams = report[rc_bars.KEY], report[rc_beams.KEY]
    return {"part": block["beams"], "columns": block.get("columns"), "section": beams["section"], "centre": beams["inputs"]["bar_centre_mm"],
            "column_section": report[rc_columns.KEY]["section"] if "columns" in block else None, "members": members_of(report),
            "model": report["model"], "stories": [level["id"] for level in report["levels"]]}


def runs(entry: dict, face: str) -> list:
    counts = {place: sum(entry["layers"][place][face]) for place in rc_beams.LOCATIONS}
    clear, cuts = entry["clear_mm"], entry["cutoffs"][face]
    starts = {end: [part["from_mm"] for part in cuts[end]["short_of_column"] for _ in range(part["bars"])][::-1] for end in ENDS}
    pieces = {}
    for number in range(counts["midspan"]):
        begin, stop = (starts[end][number] if number < len(starts[end]) else None for end in ENDS)
        pieces[begin, stop] = pieces.get((begin, stop), 0) + 1
    result = [{"bars": count, "from_mm": begin, "to_mm": None if stop is None else clear - stop}
              for (begin, stop), count in sorted(pieces.items(), key=lambda item: (item[0] != (None, None), -item[1]))]
    for end in ENDS:
        for part in cuts[end]["beyond_column"]:
            result.append({"bars": part["bars"], "from_mm": None if end == "start" else clear - part["length_mm"],
                           "to_mm": part["length_mm"] if end == "start" else None})
    return result


def bar_line(entry: dict, piece: dict, y: float, face: str, state: dict) -> tuple:
    diameter = state["part"]["geometry"]["diameter_mm"]
    reach = rc_marks.hook_reach_mm(entry["column_mm"], state["centre"]) - diameter / 2.0
    tail = HOOK_TAIL_DIAMETERS * diameter * (-1 if face == TOP else 1)
    points = []
    for end, side in (("start", -1.0), ("end", 1.0)):
        inside = piece["from_mm" if end == "start" else "to_mm"]
        edge = 0.0 if end == "start" else entry["clear_mm"]
        if inside is not None:
            found = [(inside, y)]
        elif entry["ends"][end] == rc_marks.THROUGH:
            found = [(edge + side * (entry["column_mm"] + BREAK_MM), y)]
        else:
            found = [(edge + side * reach, y + tail), (edge + side * reach, y)]
        points += found if end == "start" else found[::-1]
    return tuple(points)


def beam_elevation(entry: dict, state: dict) -> View:
    part, section, clear, column = state["part"], state["section"], entry["clear_mm"], entry["column_mm"]
    depth, bar = section["depth_mm"], part["bar"]
    view = View("Elevation", (clear + 2.0 * (column + BREAK_MM)) / 78.0)
    size, pitch = view.text, part["geometry"]["layer_pitch_mm"]
    for end, side, edge in (("start", -1.0, 0.0), ("end", 1.0, clear)):
        for x in (edge, edge + side * column):
            view.line(CONCRETE, x, -BREAK_MM, x, depth + BREAK_MM * 0.6)
        if entry["ends"][end] == rc_marks.THROUGH:
            for y in (0.0, depth):
                view.line(CONCRETE, edge + side * column, y, edge + side * (column + BREAK_MM), y)
    for y in (0.0, depth):
        view.line(CONCRETE, 0.0, y, clear, y)
    inset = part["geometry"]["cover_mm"] + part["geometry"]["stirrup_diameter_mm"] / 2.0
    for x in rc_marks.beam_ties(entry, part["hoop_zone_mm"]):
        view.line(TIES, x, inset, x, depth - inset)
    above, below = depth + BREAK_MM * 0.6 + 1.2 * size, -BREAK_MM - 1.6 * size
    for face in (TOP, BOTTOM):
        sense = 1.0 if face == TOP else -1.0
        for order, piece in enumerate(runs(entry, face)):
            level = state["centre"]
            view.path(MAIN, bar_line(entry, piece, depth - level if face == TOP else level, face, state))
            tail = HOOK_TAIL_DIAMETERS * part["geometry"]["diameter_mm"] if rc_marks.HOOK in entry["ends"].values() else 0.0
            row = max(2.6 * size, tail + 0.9 * size)
            y = above + tail + order * row if face == TOP else below - tail - order * row
            points = bar_line(entry, piece, y, face, state)
            view.path(MAIN, points)
            flat = [point[0] for point in points if point[1] == y]
            name = f'{piece["bars"]}-{bar}'
            if piece["from_mm"] is None and piece["to_mm"] is None:
                note = "all the way"
            elif piece["from_mm"] is None:
                note = f'to {millimetres(piece["to_mm"])} from the left column'
            elif piece["to_mm"] is None:
                note = f'to {millimetres(clear - piece["from_mm"])} from the right column'
            else:
                note = f'from {millimetres(piece["from_mm"])} to {millimetres(piece["to_mm"])}'
            if piece["from_mm"] is None and piece["to_mm"] is not None:
                view.write(max(flat) + size, y - 0.35 * size, f"{name}, {note}", "start")
            elif piece["to_mm"] is None and piece["from_mm"] is not None:
                view.write(min(flat) - size, y - 0.35 * size, f"{name}, {note}", "end")
            else:
                middle = clear / 2.0 if piece["from_mm"] is None else (piece["from_mm"] + piece["to_mm"]) / 2.0
                view.write(middle, y + 0.45 * size, f"{name} {note}")
            if sense < 0:
                bottom = y
    y = bottom - 3.4 * size
    zone, spacing, stirrup = part["hoop_zone_mm"], entry["stirrups"], part["stirrup"]
    places = rc_marks.beam_ties(entry, zone)
    if zone and spacing["ends"]["spacing_mm"] < spacing["middle"]["spacing_mm"] and len(places) > 2:
        gaps = [after - before for before, after in zip(places, places[1:])]
        close = next((number for number, gap in enumerate(gaps) if gap > spacing["ends"]["spacing_mm"] + 1.0), None)
    else:
        close = None
    if close is None:
        near = spacing["ends"] if zone else spacing["middle"]
        view.across(0.0, clear, y, f'{len(places)} x {stirrup} @ {near["spacing_mm"]:.0f} at most')
    else:
        left, right = places[close], places[-1 - close]
        view.across(0.0, left, y, f'{close + 1} x {stirrup} @ {spacing["ends"]["spacing_mm"]:.0f}')
        view.across(left, right, y, f'{len(places) - 2 * (close + 1)} x {stirrup} @ {spacing["middle"]["spacing_mm"]:.0f} at most')
        view.across(right, clear, y, f'{close + 1} x {stirrup} @ {spacing["ends"]["spacing_mm"]:.0f}')
    y -= 2.4 * size
    view.across(-column, 0.0, y, millimetres(column))
    view.across(0.0, clear, y, f"{millimetres(clear)} clear")
    view.across(clear, clear + column, y, millimetres(column))
    for place, x in (("start", 1.5 * rc_marks.FIRST_TIE_MM), ("midspan", clear / 2.0), ("end", clear - 1.5 * rc_marks.FIRST_TIE_MM)):
        view.line(DIMENSIONS, x, -0.4 * size, x, -1.0 * size)
        view.write(x, -2.1 * size, SECTION_NAMES[place])
    return view


def tie_hooks(view: View, x: float, y: float, inset: float) -> None:
    for shift in ((0.0, -20.0), (20.0, 0.0)):
        view.line(TIES, x + inset + shift[0], y - inset + shift[1], x + inset + shift[0] + TIE_HOOK_MM * 0.7,
                  y - inset + shift[1] - TIE_HOOK_MM * 0.7)


def beam_section(entry: dict, state: dict) -> View:
    part, section, view = state["part"], state["section"], View("Sections", 42.0)
    geometry, width, depth = part["geometry"], section["width_mm"], section["depth_mm"]
    inset, step = geometry["cover_mm"] + geometry["stirrup_diameter_mm"] / 2.0, max(width + 220.0, 520.0)
    for order, place in enumerate(SECTION_NAMES):
        x, layers = order * step, entry["layers"][place]
        view.outline(CONCRETE, x, 0.0, width, depth)
        view.outline(TIES, x + inset, inset, width - 2.0 * inset, depth - 2.0 * inset)
        tie_hooks(view, x, depth, inset)
        outer = max(layers[face][0] for face in (TOP, BOTTOM))
        for number in held(outer, entry["stirrups"]["legs"]):
            at = x + geometry["edge_mm"] + geometry["reach_mm"] * number / (outer - 1)
            view.line(TIES, at, inset, at, depth - inset)
        for face in (TOP, BOTTOM):
            first = layers[face][0]
            for layer, count in enumerate(layers[face]):
                level = state["centre"] + layer * geometry["layer_pitch_mm"]
                for number in range(first) if count == first else spread(count, first):
                    view.dot(x + geometry["edge_mm"] + geometry["reach_mm"] * number / max(first - 1, 1),
                             depth - level if face == TOP else level, geometry["diameter_mm"] / 2.0)
        middle = x + width / 2.0
        view.write(middle, depth + 24.0, f'{sum(layers[TOP])}-{part["bar"]}')
        view.write(middle, -64.0, f'{sum(layers[BOTTOM])}-{part["bar"]}')
        view.write(middle, -128.0, f'{SECTION_NAMES[place]}-{SECTION_NAMES[place]}')
    view.across(0.0, width, -230.0, millimetres(width))
    view.up(0.0, depth, 2.0 * step + width + 60.0, millimetres(depth))
    return view


def places_of(entry: dict, state: dict, kind: str) -> dict:
    found, field = {}, "level" if kind == "beams" else "story"
    for member in entry["members"]:
        index = member["member"] if kind == "beams" else member
        story = state["members"][kind][index][field]
        found[story] = found.get(story, 0) + 1
    return found


def story_ranges(names: list, stories: list) -> str:
    places, result = sorted(stories.index(name) for name in names), []
    for place in places:
        if result and place == result[-1][1] + 1:
            result[-1][1] = place
        else:
            result.append([place, place])
    return ", ".join(stories[first] if first == last else f"{stories[first]} to {stories[last]}" for first, last in result)


def times(number: int) -> str:
    return f'{number} {"piece" if number == 1 else "pieces"}'


def beam_drawing(entry: dict, state: dict) -> dict:
    part, section = state["part"], state["section"]
    geometry, anchorage = part["geometry"], part["anchorage"]
    where = story_ranges(list(places_of(entry, state, "beams")), state["stories"])
    outside = [section[key] - 2.0 * geometry["cover_mm"] for key in ("width_mm", "depth_mm")]
    legs, turned = entry["stirrups"]["legs"], sum(1 for member in entry["members"] if member["reversed"])
    notes = [f'Main bars {part["bar"]}, stirrups {part["stirrup"]}, {legs} legs, closed, {outside[0]:.0f} x {outside[1]:.0f} mm outside, '
             f'first one {rc_marks.FIRST_TIE_MM:.0f} mm from the column. Cover to the stirrups {geometry["cover_mm"]:.0f} mm.']
    if part["hoop_zone_mm"] and max(anchorage[face]["lap_mm"] for face in (TOP, BOTTOM)) > entry["clear_mm"] - 2.0 * part["hoop_zone_mm"]:
        notes.append("Laps do not fit between the hoops at the ends: use bars in one piece or couplers.")
    elif part["hoop_zone_mm"]:
        notes.append(f'Laps: top bars {rounded(anchorage["top"]["lap_mm"])} mm, bottom bars {rounded(anchorage["bottom"]["lap_mm"])} mm, at least '
                     f'{part["hoop_zone_mm"]:,.0f} mm away from both columns.')
    else:
        notes.append(f'Laps: top bars {rounded(anchorage["top"]["lap_mm"])} mm near midspan, bottom bars '
                     f'{rounded(anchorage["bottom"]["lap_mm"])} mm near the columns.')
    if rc_marks.HOOK in entry["ends"].values():
        notes.append(f'90 degree hooks in the edge column, at least {rounded(anchorage["hook_mm"])} mm from the column face to the outside of the '
                     f'hook, tail {rounded(HOOK_TAIL_DIAMETERS * geometry["diameter_mm"])} mm.')
    if turned:
        notes.append(f'{times(turned)} marked {entry["mark"]}R on the plan: left and right are swapped.')
    return {"mark": entry["mark"], "kind": "beam", "title": f'Beam {entry["mark"]}', "count": len(entry["members"]), "where": where,
            "notes": notes, "views": [beam_elevation(entry, state), beam_section(entry, state)]}


def rounded(value: float) -> str:
    return millimetres(ceil(round(value, 6) / 10.0) * 10.0)


def column_elevation(entry: dict, state: dict) -> View:
    height, clear, column = entry["height_mm"], entry["clear_mm"], state["column_section"]
    width, depth, bars = column["width_x_mm"], state["section"]["depth_mm"], state["columns"]["bars_per_face"]
    diameter, tie = BARS[entry["bar"]][0], BARS[entry["tie"]][0]
    view = View("Elevation", (height + depth) / 42.0)
    size, stub = view.text, 0.45 * width
    top = height if entry["roof"] else height + 350.0
    for x in (0.0, width):
        view.line(CONCRETE, x, -depth, x, top)
    if entry["roof"]:
        view.line(CONCRETE, 0.0, height, width, height)
    for level in (0.0, height):
        for x, side in ((0.0, -1.0), (width, 1.0)):
            for y in (level, level - depth):
                view.line(CONCRETE, x, y, x + side * stub, y)
    inset = state["centre"] - diameter / 2.0 - tie / 2.0
    places = rc_marks.column_ties(entry)
    for y in places:
        view.line(TIES, inset, y, width - inset, y)
    for y in rc_marks.joint_ties(depth, entry["spacing_mm"]["joint"]):
        view.line(TIES, inset, clear + y, width - inset, clear + y)
    lap = entry["lap"]
    begin, stop = lap["from_mm"], lap["from_mm"] + lap["length_mm"]
    edge, shift = rc_bars.edge_mm(state["centre"], diameter, tie), 1.3 * diameter
    ending = height - state["centre"]
    for number in range(bars):
        at = edge + (width - 2.0 * edge) * number / (bars - 1)
        lean = shift if number < bars / 2.0 else -shift
        view.line(MAIN, at + lean, -depth, at + lean, stop)
        if entry["roof"]:
            tail = min(HOOK_TAIL_DIAMETERS * diameter, 0.42 * width) * (1.0 if number < bars / 2.0 else -1.0)
            view.path(MAIN, ((at, begin), (at, ending), (at + tail, ending)))
        else:
            view.line(MAIN, at, begin, at, top)
    x = width + stub + 0.8 * size
    name = f'{entry["tie"]} @ '
    spacing = entry["spacing_mm"]
    zone = entry["hoop_zone_mm"]
    if zone and spacing["ends"] < spacing["middle"] and 2.0 * zone < clear:
        view.up(0.0, zone, x, f'{name}{spacing["ends"]:.0f} over {millimetres(zone)}')
        view.up(zone, clear - zone, x, f'{name}{spacing["middle"]:.0f} at most')
        view.up(clear - zone, clear, x, f'{name}{spacing["ends"]:.0f} over {millimetres(zone)}')
    else:
        view.up(0.0, clear, x, f'{name}{min(spacing["ends"], spacing["middle"]):.0f} at most')
    view.up(clear, height, x, f'{name}{spacing["joint"]:.0f} in the joint')
    far = -stub - 0.8 * size
    for y1, y2, text in ((begin, stop, f'Lap {millimetres(lap["length_mm"])}'), (0.0, begin, millimetres(begin))):
        if y2 > y1:
            view.line(DIMENSIONS, far, y1, far, y2)
            for y in (y1, y2):
                view.line(DIMENSIONS, far - 0.35 * size, y - 0.35 * size, far + 0.35 * size, y + 0.35 * size)
            view.write(far - 0.6 * size, (y1 + y2) / 2.0 - 0.35 * size, text, "end")
    view.write(far - 0.6 * size, height - 0.35 * size, "Top of beam", "end")
    view.write(far - 0.6 * size, -0.35 * size if begin > 3.0 * size else -1.6 * size, "Top of floor", "end")
    view.across(0.0, width, -depth - 2.2 * size, millimetres(width))
    return view


def column_section(entry: dict, state: dict) -> View:
    column, bars, view = state["column_section"], state["columns"]["bars_per_face"], View("Section", 42.0)
    width, depth = column["width_x_mm"], column["depth_y_mm"]
    diameter, tie, near = BARS[entry["bar"]][0], BARS[entry["tie"]][0], state["centre"]
    inset, edge = near - diameter / 2.0 - tie / 2.0, rc_bars.edge_mm(near, diameter, tie)

    def along(number, size):
        return edge + (size - 2.0 * edge) * number / (bars - 1)

    view.outline(CONCRETE, 0.0, 0.0, width, depth)
    view.outline(TIES, inset, inset, width - 2.0 * inset, depth - 2.0 * inset)
    tie_hooks(view, 0.0, depth, inset)
    for number in held(bars, entry["legs"]["y"]):
        view.line(TIES, along(number, width), inset, along(number, width), depth - inset)
    for number in held(bars, entry["legs"]["x"]):
        view.line(TIES, inset, along(number, depth), width - inset, along(number, depth))
    for i in range(bars):
        for j in range(bars):
            sides = i in (0, bars - 1), j in (0, bars - 1)
            if any(sides):
                x = along(i, width) if not sides[0] else (near if i == 0 else width - near)
                y = along(j, depth) if not sides[1] else (near if j == 0 else depth - near)
                view.dot(x, y, diameter / 2.0)
    view.write(width / 2.0, depth + 30.0, f'{4 * (bars - 1)}-{entry["bar"]}')
    view.across(0.0, width, -120.0, f"{millimetres(width)} along X")
    view.up(0.0, depth, width + 60.0, f"{millimetres(depth)} along Y")
    return view


def column_drawing(entry: dict, state: dict) -> dict:
    lap, diameter = entry["lap"], BARS[entry["bar"]][0]
    along_x, along_y = entry["legs"]["x"], entry["legs"]["y"]
    legs = f"{along_x} legs each way" if along_x == along_y else f"{along_x} legs along X and {along_y} along Y"
    cover = state["centre"] - diameter / 2.0 - BARS[entry["tie"]][0]
    notes = [f'Main bars {entry["bar"]}, closed ties {entry["tie"]} with {legs}, first one {rc_marks.FIRST_TIE_MM:.0f} mm from the floor and '
             f'from the beam. Cover to the ties {cover:.0f} mm.']
    if not lap["fits"]:
        notes.append(f'A lap of {millimetres(lap["length_mm"])} mm does not fit where laps are allowed: use couplers.')
    elif not entry["laps_side_by_side"]:
        notes.append("Lapping all bars at one level is not allowed here: lap half of them at a time or use couplers.")
    else:
        notes.append(f'Lap {millimetres(lap["length_mm"])} mm {"in the middle of the height" if lap["place"] == rc_marks.LAP_AT_MIDDLE else "above the floor"}'
                     + (f', with the ties of the column ends, {entry["spacing_mm"]["ends"]:.0f} mm apart, around it.' if lap.get("close_ties") else "."))
    if entry["base"]:
        notes.append("The bars that come out of the foundation are not designed here.")
    if entry["roof"]:
        notes.append("The hooks at the roof are drawn as a standard hook and are not checked.")
    where = story_ranges(list(places_of(entry, state, "columns")), state["stories"])
    return {"mark": entry["mark"], "kind": "column", "title": f'Column {entry["mark"]}', "count": len(entry["members"]), "where": where,
            "notes": notes, "views": [column_elevation(entry, state), column_section(entry, state)]}


def floor_marks(state: dict) -> tuple:
    beams, columns = [None] * len(state["members"]["beams"]), [None] * len(state["members"]["columns"])
    for entry in state["part"][rc_marks.KEY]:
        for member in entry["members"]:
            beams[member["member"]] = (entry["mark"], member["reversed"])
    for entry in state["columns"][rc_marks.KEY] if state["columns"] else ():
        for index in entry["members"]:
            columns[index] = entry["mark"]
    return beams, columns


def plan_drawings(state: dict) -> list:
    beams, columns = floor_marks(state)
    floors = {}
    for story in state["stories"]:
        lines = tuple((beam["direction"], tuple(beam["start_xy_m"]), tuple(beam["end_xy_m"]), mark) for beam, mark in
                      zip(state["members"]["beams"], beams, strict=True) if beam["level"] == story)
        posts = tuple((column["x_m"], column["y_m"], mark) for column, mark in zip(state["members"]["columns"], columns, strict=True)
                      if column["story"] == story)
        floors.setdefault((lines, posts), []).append(story)
    result = []
    for number, ((lines, posts), names) in enumerate(floors.items(), start=1):
        result.append({"mark": f"P{number}", "kind": "plan", "title": f"Plan P{number}", "count": len(names),
                       "where": story_ranges(names, state["stories"]),
                       "notes": ["Beams on top of these stories and the columns below them. Left is the column at the smaller X or Y. R: left and "
                                 "right are swapped."], "views": [plan_view(lines, posts, state["model"])]})
    return result


def plan_view(lines: tuple, posts: tuple, model: dict) -> View:
    xs, ys = (sorted({round(post[axis] * 1000.0, 3) for post in posts}) for axis in (0, 1))
    reach = max(xs[-1] - xs[0], ys[-1] - ys[0], 6000.0)
    view = View("Plan", reach / 48.0)
    size, wide, deep = view.text, model["column_width_x_m"] * 1000.0, model["column_depth_y_m"] * 1000.0
    half = model["beam_width_m"] * 500.0
    for direction, start, end, mark in lines:
        (x1, y1), (x2, y2) = ((value[0] * 1000.0, value[1] * 1000.0) for value in (start, end))
        name = "Not placed" if mark is None else mark[0] + ("R" if mark[1] else "")
        link = None if mark is None else mark[0]
        if direction == "x":
            for side in (-half, half):
                view.line(CONCRETE, x1 + wide / 2.0, y1 + side, x2 - wide / 2.0, y1 + side)
            view.write((x1 + x2) / 2.0, y1 + half + 0.4 * size, name, link=link)
        else:
            for side in (-half, half):
                view.line(CONCRETE, x1 + side, y1 + deep / 2.0, x1 + side, y2 - deep / 2.0)
            view.write(x1 - half - 0.4 * size, (y1 + y2) / 2.0, name, turn=90.0, link=link)
    for x, y, mark in posts:
        x, y = x * 1000.0, y * 1000.0
        view.outline(CONCRETE, x - wide / 2.0, y - deep / 2.0, wide, deep)
        if mark:
            view.write(x + wide / 2.0 + 0.4 * size, y - deep / 2.0 - 1.3 * size, mark, "start", link=mark)
    low, left = ys[0] - deep / 2.0 - 3.6 * size, xs[-1] + wide / 2.0 + 3.6 * size
    for first, second in zip(xs, xs[1:]):
        view.across(first, second, low, millimetres(second - first))
    for first, second in zip(ys, ys[1:]):
        view.up(first, second, left, millimetres(second - first))
    corner = xs[0] - wide / 2.0 - 3.0 * size, ys[0] - deep / 2.0 - 3.0 * size
    view.line(GRID, *corner, corner[0] + 2.4 * size, corner[1])
    view.line(GRID, *corner, corner[0], corner[1] + 2.4 * size)
    view.write(corner[0] + 2.8 * size, corner[1] - 0.35 * size, "X", "start")
    view.write(corner[0], corner[1] + 2.8 * size, "Y")
    return view


def drawings(report: dict) -> list:
    state = state_of(report)
    return (plan_drawings(state) + [beam_drawing(entry, state) for entry in state["part"][rc_marks.KEY]]
            + [column_drawing(entry, state) for entry in (state["columns"][rc_marks.KEY] if state["columns"] else ())])


def dxf_text(value: str) -> str:
    kept = "".join(letter if letter.isprintable() else " " for letter in value).replace("\\", "/").replace("%%", "%")
    return "".join(letter if ord(letter) < 128 else f"\\U+{ord(letter):04X}" if ord(letter) < 65536 else "?" for letter in kept)


def number(value: float) -> str:
    return f"{value + 0.0:.3f}"


def entities(view: View, dx: float, dy: float) -> list:
    result = []
    for item in view.items:
        kind, layer = item[:2]
        if kind == "line":
            _, _, x1, y1, x2, y2 = item
            result += ["0", "LINE", "8", layer, "10", number(x1 + dx), "20", number(y1 + dy), "30", "0.0", "11", number(x2 + dx),
                       "21", number(y2 + dy), "31", "0.0"]
        elif kind == "path":
            result += ["0", "POLYLINE", "8", layer, "66", "1", "10", "0.0", "20", "0.0", "30", "0.0", "70", "1" if item[3] else "0"]
            for x, y in item[2]:
                result += ["0", "VERTEX", "8", layer, "10", number(x + dx), "20", number(y + dy), "30", "0.0"]
            result += ["0", "SEQEND", "8", layer]
        elif kind == "circle":
            result += ["0", "CIRCLE", "8", layer, "10", number(item[2] + dx), "20", number(item[3] + dy), "30", "0.0", "40", number(item[4])]
        else:
            _, _, x, y, height, anchor, text, turn, _ = item
            result += words(x + dx, y + dy, CAPITAL_SHARE * height, text, anchor, turn)
    return result


def words(x: float, y: float, height: float, text: str, anchor: str = "start", turn: float = 0.0) -> list:
    aligned = {"start": 0, "middle": 1, "end": 2}[anchor]
    return ["0", "TEXT", "8", TEXT, "10", number(x), "20", number(y), "30", "0.0", "40", number(height), "1", dxf_text(text), "50", number(turn),
            *(["72", str(aligned), "11", number(x), "21", number(y), "31", "0.0"] if aligned else [])]


def sheet(drawing: dict, x: float, top: float) -> tuple:
    result, right, low, gap = [], x, top, 900.0
    result += words(x, top - 200.0, 200.0, f'{drawing["title"]}  ({drawing["where"]}, {drawing["count"]} {"stories" if drawing["kind"] == "plan" else "pieces"})')
    start = top - 600.0
    for view in drawing["views"]:
        left, bottom, far, high = view.box()
        result += entities(view, right - left, start - high)
        right, low = right + far - left + gap, min(low, start - (high - bottom))
    for order, note in enumerate(drawing["notes"], start=1):
        result += words(x, low - 160.0 * order, 90.0, note)
        right = max(right, x + 0.62 * 90.0 * len(note) + gap)
    return result, right, low - 160.0 * len(drawing["notes"])


def dxf(report: dict) -> str:
    body, y, widest = [], 0.0, 0.0
    notes = ["Windforma: first arrangement for a structural engineer to check, not a construction drawing.",
             f'Reinforcement drawings by {report[rc_bars.KEY]["code"]}. All lengths in millimetres, drawn full size (1:1). Heights of text suit 1:40 to 1:50.']
    if not report[rc_bars.KEY]["adequate"]:
        notes.insert(0, "THIS ARRANGEMENT DOES NOT PASS EVERY CHECK. DO NOT BUILD FROM IT.")
    for note in notes:
        body += words(0.0, y, 260.0, note)
        widest, y = max(widest, 0.62 * 260.0 * len(note)), y - 450.0
    found = drawings(report)
    for kind, across in (("plan", 3), ("beam", 2), ("column", 4)):
        chosen = [drawing for drawing in found if drawing["kind"] == kind]
        for first in range(0, len(chosen), across):
            x, low = 0.0, y
            for drawing in chosen[first:first + across]:
                part, x, bottom = sheet(drawing, x, y)
                body, low = body + part, min(low, bottom)
                x += 900.0
            widest, y = max(widest, x), low - 1200.0
    layers = []
    for name, colour in COLOURS.items():
        layers += ["0", "LAYER", "2", name, "70", "0", "62", str(colour), "6", "CONTINUOUS"]
    lines = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$EXTMIN", "10", "0.0", "20", number(y), "30", "0.0",
             "9", "$EXTMAX", "10", number(widest), "20", "600.0", "30", "0.0", "0", "ENDSEC",
             "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LTYPE", "70", "1", "0", "LTYPE", "2", "CONTINUOUS", "70", "0",
             "3", "Solid line", "72", "65", "73", "0", "40", "0.0", "0", "ENDTAB",
             "0", "TABLE", "2", "LAYER", "70", str(len(COLOURS)), *layers, "0", "ENDTAB", "0", "ENDSEC",
             "0", "SECTION", "2", "ENTITIES", *body, "0", "ENDSEC", "0", "EOF"]
    return "\n".join(lines) + "\n"
