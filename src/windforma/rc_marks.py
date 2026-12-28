"""Group concrete beams and columns that can be built alike and give each group a mark."""

from math import ceil

from . import rc_bars, rc_beams, rc_cutoffs, rc_joints
from .member_forces import TIE_RELATIVE
from .rc_beams import BOTTOM, ENDS, FACES, LOCATIONS, TOP


KEY = "marks"
THROUGH, HOOK = "through", "hook"
FIRST_TIE_MM = 50.0
LAP_AT_FLOOR, LAP_AT_MIDDLE = "above_floor", "middle"
SIDES = {False: ENDS, True: tuple(reversed(ENDS))}


def turned(faces: dict, reverse: bool) -> dict:
    left, right = SIDES[reverse]
    return {"start": faces[left], "midspan": faces["midspan"], "end": faces[right]}


def shape(row: dict, ends: dict, sizes: tuple, reverse: bool) -> tuple:
    faces = turned(row["faces"], reverse)
    return (*sizes, *(ends[end] for end in SIDES[reverse]),
            *(tuple(faces[place][face]["layers"]) for place in LOCATIONS for face in (TOP, BOTTOM)), row["stirrups"].get("legs", rc_bars.LEGS))


def oriented(row: dict, ends: dict, sizes: tuple) -> tuple:
    forward, back = shape(row, ends, sizes, False), shape(row, ends, sizes, True)
    return (back, True) if back > forward else (forward, False)


def stirrups_of(rows: list) -> dict:
    return {"legs": rows[0]["stirrups"].get("legs", rc_bars.LEGS),
            **{zone: {"spacing_mm": min(row["stirrups"][zone]["spacing_mm"] for row in rows)} for zone in rc_bars.ZONES}}


def common_cuts(beams: list, rows: list, reverses: list, anchorage: dict, diameter: float):
    result, count = {}, rows[0]["faces"]
    for face in FACES:
        result[face] = {}
        for end in ENDS:
            own = [SIDES[reverse][ENDS.index(end)] for reverse in reverses]
            entries = [row["cutoffs"][face][name] for row, name in zip(rows, own, strict=True)]
            bars = max(turned(count, reverses[0])[place][face]["bars"] for place in (end, "midspan"))
            longest = max(rc_cutoffs.EXTENSION_DIAMETERS * diameter, beams[0].strength(bars)["effective_depth_mm"])
            beyond, short, left = [], [], turned(count, reverses[0])[end][face]["bars"]
            for order in range(len(entries[0]["beyond_column"])):
                cut = entries[0]["beyond_column"][order]["bars"]
                left -= cut
                length = max(entry["beyond_column"][order]["length_mm"] for entry in entries)
                if beyond:
                    length = max(length, ceil((beyond[-1]["length_mm"] + longest) / rc_cutoffs.STEP_MM - TIE_RELATIVE) * rc_cutoffs.STEP_MM)
                while length < beams[0].clear and not all(
                        beam.may_end(face, length if name == "start" else beam.clear - length, left)
                        for beam, name in zip(beams, own, strict=True)):
                    length += rc_cutoffs.STEP_MM
                beyond.append({"bars": cut, "length_mm": length})
            left = turned(count, reverses[0])["midspan"][face]["bars"]
            for order in range(len(entries[0]["short_of_column"])):
                cut = entries[0]["short_of_column"][order]["bars"]
                left -= cut
                begin = min(entry["short_of_column"][order]["from_mm"] for entry in entries)
                if short:
                    begin = min(begin, int((short[-1]["from_mm"] - longest) / rc_cutoffs.STEP_MM + TIE_RELATIVE) * rc_cutoffs.STEP_MM)
                while begin > 0 and not all(beam.may_end(face, begin if name == "start" else beam.clear - begin, left)
                                            for beam, name in zip(beams, own, strict=True)):
                    begin -= rc_cutoffs.STEP_MM
                short.append({"bars": cut, "from_mm": max(begin, 0.0)})
            result[face][end] = {"beyond_column": beyond, "short_of_column": short}
        last = [part["beyond_column"][-1]["length_mm"] if part["beyond_column"] else 0.0 for part in result[face].values()]
        if len(rows) > 1 and max(last) and sum(last) > beams[0].clear - anchorage[face]["lap_mm"]:
            return None
        if len(rows) > 1 and any(entry["from_mm"] <= 0 for part in result[face].values() for entry in part["short_of_column"]):
            return None
    return result


def used_by(beam, faces: dict, cuts: dict, reverse: bool) -> float:
    import numpy as np

    left, right = SIDES[reverse]
    own = {face: {left: cuts[face]["start"], right: cuts[face]["end"]} for face in FACES}
    most = 0.0
    for face in FACES:
        counts = rc_cutoffs.present(own, faces, face, beam.clear, beam.places)
        strength = np.array([beam.strength(int(count))["strength_nmm"] for count in counts]) / 1000.0
        most = max(most, float((beam.demand[face] / strength).max()))
    return most


def beam_marks(span: dict, block: dict, geometry: dict, rows: list, anchorage: dict, groups: list) -> list:
    through = {place for members in groups for place in members}
    known, found = {}, {}
    for index, row in enumerate(rows):
        if row is not None:
            ends = {end: THROUGH if (index, end) in through else HOOK for end in ENDS}
            clear = round(float(span["clear_mm"][index]), 6)
            key, reverse = oriented(row, ends, (clear, round(float(span["span_mm"][index]), 6) - clear))
            found.setdefault(key, []).append((index, reverse))
    pending, result = list(found.items()), []
    while pending:
        key, members = pending.pop(0)
        chosen, reverses = [rows[index] for index, _ in members], [reverse for _, reverse in members]
        stirrups = stirrups_of(chosen)
        beams = [rc_cutoffs.Beam(span, index, block, geometry, stirrups, known) for index, _ in members]
        cuts = common_cuts(beams, chosen, reverses, anchorage, geometry["diameter_mm"])
        if cuts is None:
            pending[:0] = [((*key, order), [member]) for order, member in enumerate(members)]
            continue
        faces = turned(chosen[0]["faces"], reverses[0])
        total = {face: rc_cutoffs.lengths_mm(cuts, faces, face, beams[0].clear, float(span["span_mm"][members[0][0]]))[0] for face in FACES}
        result.append({
            "members": [{"member": index, "reversed": reverse} for index, reverse in members], "clear_mm": beams[0].clear,
            "column_mm": key[1], "ends": {"start": key[2], "end": key[3]},
            "layers": {place: {face: faces[place][face]["layers"] for face in FACES} for place in LOCATIONS},
            "cutoffs": cuts, "stirrups": stirrups,
            "utilization": max(used_by(beam, row["faces"], cuts, reverse)
                               for beam, row, reverse in zip(beams, chosen, reverses, strict=True)),
            "steel_kg": sum(total.values()) * geometry["area_mm2"] * rc_cutoffs.STEEL_DENSITY_KG_M3 * 1e-9 * len(members)})
    result.sort(key=lambda entry: min(member["member"] for member in entry["members"]))
    return [{"mark": f"B{number}", **entry} for number, entry in enumerate(result, start=1)]


def lap_state(clear: float, lap: float, zone, system) -> dict:
    if zone is None:
        return {"place": LAP_AT_FLOOR, "from_mm": 0.0, "length_mm": lap, "fits": lap <= clear}
    room = clear / 2.0 if system == rc_beams.SPECIAL else clear - 2.0 * zone
    return {"place": LAP_AT_MIDDLE, "from_mm": (clear - lap) / 2.0, "length_mm": lap, "fits": lap <= room * (1 + TIE_RELATIVE),
            "close_ties": system == rc_beams.SPECIAL}


def column_marks(columns: list, part: dict, heights: list, beam_depth: float, system) -> list:
    stories = [story["id"] for story in part["stories"]]
    found = {}
    for index, (column, row) in enumerate(zip(columns, part["columns"], strict=True)):
        level = stories.index(column["story"])
        here, below = part["stories"][level], part["stories"][max(level - 1, 0)]
        lap = ceil(round(max(here["lap_tension_mm"], below["lap_tension_mm"]), 6) / 10.0) * 10.0
        ties = row["ties"]
        key = (round(heights[level] * 1000.0, 6), row["bar"], row["tie"], ties["legs"]["x"], ties["legs"]["y"],
               *(ties[zone]["spacing_mm"] for zone in rc_bars.COLUMN_ZONES), lap, here["laps_fit"] and not here["above_splice_ratio"],
               level == 0, level + 1 == len(stories))
        found.setdefault(key, []).append(index)
    result = []
    for number, (key, members) in enumerate(sorted(found.items(), key=lambda item: item[1][0]), start=1):
        height, bar, tie, along_x, along_y, ends, middle, joint, lap, side_by_side, base, roof = key
        clear = height - beam_depth * 1000.0
        result.append({"mark": f"C{number}", "members": members, "height_mm": height, "clear_mm": clear, "bar": bar, "tie": tie,
                       "legs": {"x": along_x, "y": along_y}, "spacing_mm": {"ends": ends, "middle": middle, "joint": joint},
                       "hoop_zone_mm": part["hoop_zone_mm"], "laps_side_by_side": side_by_side, "base": base, "roof": roof,
                       "lap": lap_state(clear, lap, part["hoop_zone_mm"], system)})
    return result


def even(begin: float, stop: float, spacing: float) -> list:
    count = ceil((stop - begin) / spacing - TIE_RELATIVE)
    return [begin + (stop - begin) * step / count for step in range(1, count)] if count > 1 else []


def tie_places(length: float, zone: float, close: float, wide: float, extra=None) -> list:
    first, last = FIRST_TIE_MM, length - FIRST_TIE_MM
    if last <= first:
        return [length / 2.0]
    if zone <= 0 or close >= wide:
        return [first, *even(first, last, wide), last]
    steps = max(ceil((zone - first) / close - TIE_RELATIVE), 0)
    reach = first + steps * close
    blocks = [(first, reach), (length - reach, last)]
    if extra is not None:
        count = ceil((extra[1] - extra[0]) / close - TIE_RELATIVE)
        middle = (extra[0] + extra[1]) / 2.0
        blocks.insert(1, (middle - count * close / 2.0, middle + count * close / 2.0))
    if any(after[0] <= before[1] for before, after in zip(blocks, blocks[1:])):
        return [first, *even(first, last, close), last]
    places = []
    for order, (begin, stop) in enumerate(blocks):
        if order:
            places += even(blocks[order - 1][1], begin, wide)
        places += [begin + close * step for step in range(round((stop - begin) / close) + 1)]
    return places


def joint_ties(depth: float, spacing: float) -> list:
    return tie_places(depth, 0.0, spacing, spacing)


def hook_reach_mm(column_mm: float, centre: float) -> float:
    return column_mm - centre - rc_joints.COLUMN_BAR_ALLOWANCE_MM


def beam_ties(entry: dict, zone) -> list:
    spacing = entry["stirrups"]
    return tie_places(entry["clear_mm"], zone or 0.0, spacing["ends"]["spacing_mm"], spacing["middle"]["spacing_mm"])


def column_ties(entry: dict) -> list:
    lap, spacing = entry["lap"], entry["spacing_mm"]
    extra = (lap["from_mm"], lap["from_mm"] + lap["length_mm"]) if lap.get("close_ties") and lap["fits"] else None
    return tie_places(entry["clear_mm"], entry["hoop_zone_mm"] or 0.0, spacing["ends"], spacing["middle"], extra)
