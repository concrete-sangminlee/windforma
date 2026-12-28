"""Where the bars of concrete beams may end along the span, by KDS 14 20 52, 4.4."""

import csv
from io import StringIO
from math import ceil

from . import load_combinations, rc_bars, rc_beams, rc_sections, rc_special
from .member_forces import TIE_RELATIVE, member_place
from .rc_beams import BOTTOM, ENDS, FACES, TOP


CHECK = "bar_cutoff_moments"
ERROR = "bar_cutoff_moments_relative"
FILE = "beam-cutoffs.csv"
MOMENT_LIMIT = 1e-8
STEP_MM = 50.0
STATIONS, DRAWN = 240, 24
EXTENSION_DIAMETERS = 12.0
CUT_SHARE = 0.5
SHEAR_SHARE, DOUBLED_SHEAR_SHARE, DOUBLED_STEEL = 2.0 / 3.0, 0.75, 2.0
PAST_INFLECTION_SHARE, SPAN_SHARE = 1.0 / 3.0, 1.0 / 16.0
STEEL_DENSITY_KG_M3 = 7850.0
LOADED = (load_combinations.DEAD, load_combinations.DEAD_STAGED, load_combinations.LIVE, load_combinations.ROOF_LIVE,
          load_combinations.SNOW)
TOO_WEAK, SMALL_BARS = "too_weak_between", "bars_too_thick_at_inflection"


def beam_intensities(frame, loads: dict) -> dict:
    depths = load_combinations.tributary(frame)
    found = {case: load_combinations.intensities(frame, depths, loads[case]) for case in loads}
    return {**found, load_combinations.DEAD_STAGED: found[load_combinations.DEAD]}


def curves(parts, intensity, spans, places) -> tuple:
    import numpy as np

    moment, shear = parts[:, 2, None] + parts[:, 0, None] * places, np.repeat(parts[:, 0, None], places.shape[1], axis=1)
    if intensity is not None:
        step = spans / intensity.shape[1]
        for piece in range(intensity.shape[1]):
            begin = (piece * step)[:, None]
            covered = np.clip(places - begin, 0.0, step[:, None])
            force = intensity[:, piece, None] * covered
            moment = moment - force * (places - begin - covered / 2.0)
            shear = shear - force
    return moment, shear


def bounded(parts, spans, places) -> tuple:
    import numpy as np

    share = places / (spans[:, None] / 2.0)
    start, end, middle = (parts[:, k, None] for k in (2, 3, 4))
    moment = np.where(share <= 1.0, start + (middle - start) * share, middle + (end - middle) * (share - 1.0))
    return moment, np.repeat(parts[:, 0, None], places.shape[1], axis=1)


def envelope(inputs: dict, intensities: dict, directions: list, spans, places) -> tuple:
    import numpy as np

    count = len(spans)
    parts = {case: rc_beams.components(values, inputs["totals"].get(case, np.zeros(count)), directions)
             for case, values in inputs["cases"].items()}
    lines = {case: curves(values, intensities.get(case) if case in LOADED else None, spans, places)
             for case, values in parts.items()}
    quake = None if inputs["seismic"] is None else rc_beams.seismic_components(inputs["seismic"])
    high, low, shear = (np.full(places.shape, -np.inf) for _ in range(3))
    for name, terms in inputs["combos"]:
        extra, cases = inputs["raises"]["extra"].get(name), lines
        pushed = [None, None] if quake is None else list(bounded(quake, spans, places))
        if extra is not None and load_combinations.SEISMIC in terms:
            pushed = [first + second for first, second in zip(pushed, bounded(rc_beams.seismic_components(extra), spans, places),
                                                              strict=True)]
        elif extra is not None:
            added = curves(rc_beams.components(extra, np.zeros(count), directions), None, spans, places)
            cases = {**lines, load_combinations.WIND: tuple(first + second for first, second in zip(
                lines[load_combinations.WIND], added, strict=True))}
        most, least = load_combinations.extremes({case: values[0] for case, values in cases.items()}, pushed[0], terms)
        up, down = load_combinations.extremes({case: values[1] for case, values in cases.items()}, pushed[1], terms)
        high, low = np.maximum(high, most), np.maximum(low, -least)
        shear = np.maximum(shear, np.maximum(up, -down))
    worst = 0.0
    for case, values in parts.items():
        ends = np.column_stack((spans, spans / 2.0))
        moment, force = curves(values, intensities.get(case) if case in LOADED else None, spans, ends)
        scale = max(float(np.abs(values[:, 2:]).max()), 1.0)
        worst = max(worst, float(np.abs(moment - values[:, [3, 4]]).max()) / scale,
                    float(np.abs(force[:, 0] + values[:, 1]).max()) / max(float(np.abs(values[:, :2]).max()), 1.0))
    return {BOTTOM: np.maximum(high, 0.0), TOP: np.maximum(low, 0.0)}, shear, worst


def required(moment, cracking: float):
    import numpy as np

    return np.maximum(moment, np.minimum(rc_sections.CRACKING_MULTIPLE * cracking, rc_sections.ONE_THIRD_MORE * moment))


def stages(count: int, least: int) -> list:
    result = []
    while count > least:
        left = max(least, count - int(count * CUT_SHARE))
        result.append((count - left, left))
        count = left
    return result


class Beam:
    def __init__(self, span: dict, index: int, block: dict, geometry: dict, stirrups: dict, known: dict):
        self.clear, self.places = float(span["clear_mm"][index]), span["places_mm"][index]
        self.demand, self.shear = {face: values[index] for face, values in span["demand_nm"].items()}, span["shear_n"][index]
        self.geometry, self.stirrups, self.known = geometry, stirrups, known
        self.section, self.materials = block["section"], block["inputs"]
        self.zone = block[rc_beams.RULES_KEY]["hoop_zone_length_mm"] if rc_beams.RULES_KEY in block else None

    def strength(self, count: int) -> dict:
        if count not in self.known:
            self.known[count] = rc_bars.placed(count, self.geometry, self.section, self.materials)
        return self.known[count]

    def shear_strength(self, place: float, effective: float) -> float:
        near = min(place, self.clear - place)
        spacing = self.stirrups["ends" if self.zone is not None and near < self.zone else "middle"]["spacing_mm"]
        area = self.stirrups.get("legs", rc_bars.LEGS) * rc_bars.BARS[self.geometry["stirrup"]][1]
        steel = min(area * self.materials["stirrup_yield_mpa"] * effective / max(spacing, STEP_MM),
                    rc_sections.shear_steel_limit_n(self.section["width_mm"], effective, self.materials["concrete_strength_mpa"]))
        return rc_sections.PHI_SHEAR * (rc_sections.concrete_shear_n(self.section["width_mm"], effective,
                                                                     self.materials["concrete_strength_mpa"]) + steel)

    def may_end(self, face: str, place: float, left: int) -> bool:
        import numpy as np

        moment = float(np.interp(place, self.places, self.demand[face]))
        if moment <= 0:
            return True
        bars = self.strength(left)
        used = float(np.interp(place, self.places, self.shear)) / self.shear_strength(place, bars["effective_depth_mm"])
        if used <= SHEAR_SHARE:
            return True
        needed = rc_sections.flexural_steel(moment * 1000.0, self.section["width_mm"], bars["effective_depth_mm"],
                                            self.materials["concrete_strength_mpa"], self.materials["rebar_yield_mpa"])["steel_mm2"]
        return used <= DOUBLED_SHEAR_SHARE and needed is not None and bars["steel_mm2"] >= DOUBLED_STEEL * needed

    def holds(self, face: str, left: int):
        return self.demand[face] * 1000.0 <= self.strength(left)["strength_nmm"] * (1 + TIE_RELATIVE)

    def from_column(self, face: str, end: str, count: int, least: int, anchorage: float) -> list:
        near = self.places if end == "start" else self.clear - self.places
        half, result, before = near <= self.clear / 2.0 + 1e-6, [], None
        longest = max(EXTENSION_DIAMETERS * self.geometry["diameter_mm"], self.strength(count)["effective_depth_mm"])
        for cut, left in stages(count, least):
            weak = near[half & ~self.holds(face, left)]
            free = float(near[near > weak.max()].min()) if len(weak) and weak.max() < self.clear else 0.0
            length = max(free + longest, anchorage)
            if before is not None:
                length = max(length, before[0] + anchorage, before[1] + longest)
            if face == TOP and left < count * PAST_INFLECTION_SHARE:
                bent = near[half & (self.demand[face] > 0)]
                length = max(length, (float(near[near > bent.max()].min()) if len(bent) else 0.0) + max(longest, self.clear * SPAN_SHARE))
            length = ceil(length / STEP_MM - TIE_RELATIVE) * STEP_MM
            while length < self.clear and not self.may_end(face, length if end == "start" else self.clear - length, left):
                length += STEP_MM
            result.append({"bars": cut, "length_mm": length})
            before = (free, length)
        return result

    def between(self, count: int, least: int, end: str, anchorage: float) -> list:
        near = self.places if end == "start" else self.clear - self.places
        peak = float(near[int(self.demand[BOTTOM].argmax())])
        longest, result, before = max(EXTENSION_DIAMETERS * self.geometry["diameter_mm"], self.strength(count)["effective_depth_mm"]), [], None
        for cut, left in stages(count, least):
            weak = near[(near <= peak) & ~self.holds(BOTTOM, left)]
            free = float(near[near < weak.min()].max()) if len(weak) and weak.min() > 0 else 0.0 if len(weak) else peak
            begin = min(free - longest, peak - anchorage, self.clear / 2.0)
            if before is not None:
                begin = min(begin, before[0] - anchorage, before[1] - longest)
            begin = int(max(begin, 0.0) / STEP_MM + TIE_RELATIVE) * STEP_MM
            while begin > 0 and not self.may_end(BOTTOM, begin if end == "start" else self.clear - begin, left):
                begin -= STEP_MM
            result.append({"bars": cut, "from_mm": begin})
            before = (free, begin)
        return result

    def inflection_ratio(self, end: str, count: int, anchorage: float):
        near = self.places if end == "start" else self.clear - self.places
        peak = float(near[int(self.demand[BOTTOM].argmax())])
        still = near[(near < peak) & (self.demand[BOTTOM] <= 0)]
        if not len(still):
            return None
        place = float(still.max())
        shear = float(self.shear[int(abs(near - place).argmin())])
        return anchorage * shear / self.strength(count)["nominal_nmm"] if shear > 0 else 0.0


def span_state(inputs: dict, frame, loads: dict, beams: list, model: dict, block: dict) -> dict | None:
    import numpy as np

    width = np.array([model["column_width_x_m"] if beam["direction"] == "x" else model["column_depth_y_m"] for beam in beams])
    spans = np.array([rc_beams.clear_span_m(beam, model) for beam in beams]) + width
    clear = spans - width
    if clear.min() <= 0:
        return None
    inside = np.linspace(0.0, 1.0, STATIONS + 1)[None] * clear[:, None]
    demand, shear, worst = envelope(inputs, beam_intensities(frame, loads), [beam["direction"] for beam in beams], spans,
                                    inside + width[:, None] / 2.0)
    cracking = block["values"]["cracking_moment_nm"]
    zone = 2.0 * model["beam_depth_m"]
    return {"gravity_shear_n": rc_special.gravity_shears(beam_intensities(frame, loads), inputs["combos"], spans, width, zone),
            "clear_mm": clear * 1000.0, "span_mm": spans * 1000.0, "places_mm": inside * 1000.0, "shear_n": shear, "error": worst,
            "demand_nm": {face: required(values, cracking) for face, values in demand.items()}}


def cut(beam: Beam, faces: dict, anchorage: dict) -> dict:
    result = {}
    for face in FACES:
        counts = {place: faces[place][face]["bars"] for place in rc_beams.LOCATIONS}
        middle, length = counts["midspan"], anchorage[face]["development_mm"]
        result[face] = {end: {"beyond_column": beam.from_column(face, end, counts[end], middle, length) if counts[end] > middle else [],
                              "short_of_column": beam.between(middle, counts[end], end, length) if counts[end] < middle else []}
                        for end in ENDS}
    return result


def lifts(beam: Beam, faces: dict, cuts: dict, anchorage: dict) -> dict:
    result = {}
    for face in FACES:
        last = [cuts[face][end]["beyond_column"][-1]["length_mm"] if cuts[face][end]["beyond_column"] else 0.0 for end in ENDS]
        if max(last) and sum(last) > beam.clear - anchorage[face]["lap_mm"]:
            result["midspan", face] = faces["midspan"][face]["bars"] + 1
        for end in ENDS:
            if cuts[face][end]["short_of_column"] and cuts[face][end]["short_of_column"][-1]["from_mm"] <= 0:
                result[end, face] = faces[end][face]["bars"] + 1
    return result


def present(cuts: dict, faces: dict, face: str, clear: float, places):
    import numpy as np

    counts = np.full(len(places), faces["midspan"][face]["bars"])
    for end, near in zip(ENDS, (places, clear - places), strict=True):
        for row in cuts[face][end]["beyond_column"]:
            counts = counts + row["bars"] * (near <= row["length_mm"])
        for row in cuts[face][end]["short_of_column"]:
            counts = counts - row["bars"] * (near < row["from_mm"])
    return counts


def lengths_mm(cuts: dict, faces: dict, face: str, clear: float, span: float) -> tuple:
    whole = max(faces[place][face]["bars"] for place in rc_beams.LOCATIONS)
    column, total = span - clear, faces["midspan"][face]["bars"] * span
    for end in ENDS:
        total += sum(row["bars"] * (row["length_mm"] + column / 2.0) for row in cuts[face][end]["beyond_column"])
        total -= sum(row["bars"] * (row["from_mm"] + column / 2.0) for row in cuts[face][end]["short_of_column"])
    return total, whole * span


def finish(span: dict, block: dict, geometry: dict, rows: list, anchorage: dict, known: dict) -> dict:
    import numpy as np

    kilo = geometry["area_mm2"] * STEEL_DENSITY_KG_M3 * 1e-9
    placed, whole, drawn = 0.0, 0.0, None
    fullest = max((max(row["faces"][end][TOP]["bars"] for end in ENDS), -index) for index, row in enumerate(rows) if row)[1] * -1 if any(
        rows) else None
    for index, row in enumerate(rows):
        if row is None:
            continue
        beam = Beam(span, index, block, geometry, row["stirrups"], known)
        cuts, used, bond = row["cutoffs"], {}, {}
        for face in FACES:
            counts = present(cuts, row["faces"], face, beam.clear, beam.places)
            strength = np.array([beam.strength(int(count))["strength_nmm"] for count in counts]) / 1000.0
            used[face] = float((beam.demand[face] / strength).max())
            real, all_through = lengths_mm(cuts, row["faces"], face, beam.clear, float(span["span_mm"][index]))
            placed, whole = placed + real * kilo, whole + all_through * kilo
            if index == fullest:
                pick = slice(None, None, STATIONS // DRAWN)
                drawn = {**(drawn or {"member": index, "places_mm": beam.places[pick].tolist()}),
                         face: {"moment_nm": beam.demand[face][pick].tolist()}}
        for end in ENDS:
            count = min(row["faces"][end][BOTTOM]["bars"], row["faces"]["midspan"][BOTTOM]["bars"])
            bond[end] = beam.inflection_ratio(end, count, anchorage[BOTTOM]["development_mm"])
        ratio = max((value for value in bond.values() if value is not None), default=None)
        fails = ([TOO_WEAK] if max(used.values()) > 1.0 + TIE_RELATIVE else []) + (
            [SMALL_BARS] if ratio is not None and ratio > 1.0 + TIE_RELATIVE else [])
        row["cutoffs"] = {**cuts, "clear_mm": beam.clear, "utilization": used, "inflection_ratio": ratio, "adequate": not fails,
                          **({"fails": fails} if fails else {})}
    known_rows = [row["cutoffs"] for row in rows if row]
    return {"code": rc_bars.ANCHORAGE_CODE, "step_mm": STEP_MM, "steel_kg": placed, "steel_uncut_kg": whole, "drawn": drawn,
            "counts": {name: sum(1 for row in known_rows if name in row.get("fails", ())) for name in (TOO_WEAK, SMALL_BARS)}}


def starts_inside(cuts: dict) -> bool:
    return any(cuts[BOTTOM][end]["short_of_column"] for end in ENDS)


def longest_of(rows: list, places: list, face: str) -> list:
    found = {}
    for index in places:
        for end in ENDS:
            for order, entry in enumerate(rows[index]["cutoffs"][face][end]["beyond_column"]):
                best = found.get(order)
                if best is None or entry["length_mm"] > best["length_mm"]:
                    found[order] = {"length_mm": entry["length_mm"], "member": index, "end": end}
    return [found[order] for order in sorted(found)]


def cutoff_csv(beams: list, block: dict) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    part = block["beams"]
    writer.writerow(("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "face", "bar", "bars", "column_end", "from_mm", "to_mm",
                     "length_mm", "clear_span_mm", "utilization", "adequate"))
    for beam, row in zip(beams, part["beams"], strict=True):
        if row is None or "cutoffs" not in row:
            continue
        cuts, place = row["cutoffs"], member_place("beams", beam)
        clear, answer = cuts["clear_mm"], "yes" if cuts["adequate"] else "no"
        for face in FACES:
            tail = (clear, cuts["utilization"][face], answer)
            inner = {end: cuts[face][end]["short_of_column"] for end in ENDS}
            held = row["faces"]["midspan"][face]["bars"]
            starts = {end: [entry["from_mm"] for entry in inner[end] for _ in range(entry["bars"])] for end in ENDS}
            pieces = {}
            for number in range(held):
                begin, stop = (starts[end][::-1][number] if number < len(starts[end]) else 0.0 for end in ENDS)
                pieces[begin, stop] = pieces.get((begin, stop), 0) + 1
            for (begin, stop), count in sorted(pieces.items()):
                writer.writerow((*place, face, part["bar"], count, "both" if begin == stop == 0 else "", begin, clear - stop,
                                 clear - stop - begin, *tail))
            for end in ENDS:
                for entry in cuts[face][end]["beyond_column"]:
                    size = entry["length_mm"]
                    writer.writerow((*place, face, part["bar"], entry["bars"], end, *((0.0, size) if end == "start" else
                                                                                      (clear - size, clear)), size, *tail))
    return buffer.getvalue()


def add_to(report: dict, span: dict) -> None:
    error = span["error"]
    report["errors"][ERROR] = error
    report["checks"][CHECK] = error <= MOMENT_LIMIT
    report["verified"] = all(report["checks"].values())
    report["tolerances"] = {**report["tolerances"], ERROR: MOMENT_LIMIT}
