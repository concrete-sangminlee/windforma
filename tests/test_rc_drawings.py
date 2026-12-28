import json
import unittest

from windforma import rc_bars, rc_beams, rc_cutoffs, rc_drawings, rc_marks, workspace_bar_layout, workspace_drawings

import test_rc_bars
from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, MATERIALS, OPTIONS, RECORDS
from test_rc_special import designed


def plain(record):
    return json.loads(json.dumps(record))


def gaps(places):
    return [after - before for before, after in zip(places, places[1:])]


def read_dxf(text):
    lines = text.split("\n")
    assert lines.pop() == "" and len(lines) % 2 == 0
    pairs = [(int(code), value) for code, value in zip(lines[::2], lines[1::2])]
    begin = pairs.index((2, "ENTITIES"))
    found, current = [], None
    for code, value in pairs[begin + 1:]:
        if code == 0:
            if value == "ENDSEC":
                break
            current = {"kind": value}
            found.append(current)
        else:
            current.setdefault(code, value)
    return pairs, found


class TieTests(unittest.TestCase):
    def test_ties_keep_their_spacing_in_every_zone(self):
        for length, zone, close, wide, extra in ((5300.0, 1400.0, 150.0, 300.0, None), (5800.0, 1400.0, 100.0, 317.0, None),
                                                 (3300.0, 700.0, 100.0, 150.0, (1270.0, 2030.0)), (2500.0, 700.0, 100.0, 150.0, (870.0, 1630.0)),
                                                 (1500.0, 700.0, 100.0, 300.0, None), (4000.0, 0.0, 300.0, 300.0, None)):
            places = rc_marks.tie_places(length, zone, close, wide, extra)
            self.assertAlmostEqual(places[0], 50.0)
            self.assertAlmostEqual(places[-1], length - 50.0)
            for before, after in zip(places, places[1:]):
                near = before < zone - 1e-6 or after > length - zone + 1e-6
                lapped = extra is not None and after > extra[0] + 1e-6 and before < extra[1] - 1e-6
                self.assertGreater(after, before)
                self.assertLessEqual(after - before, (close if near or lapped else wide) + 1e-6, (length, before, after))
        self.assertEqual(rc_marks.tie_places(5300.0, 1400.0, 150.0, 300.0)[:10], [50.0 + 150.0 * step for step in range(10)])
        self.assertEqual(rc_marks.tie_places(80.0, 0.0, 100.0, 100.0), [40.0])
        self.assertEqual(rc_marks.joint_ties(700.0, 200.0), [50.0, 250.0, 450.0, 650.0])

    def test_laps_go_where_the_system_allows_them(self):
        self.assertEqual(rc_marks.lap_state(3300.0, 760.0, None, None), {"place": "above_floor", "from_mm": 0.0, "length_mm": 760.0, "fits": True})
        middle = rc_marks.lap_state(3300.0, 760.0, 700.0, rc_beams.INTERMEDIATE)
        self.assertEqual((middle["place"], middle["from_mm"], middle["fits"], middle["close_ties"]), ("middle", 1270.0, True, False))
        self.assertTrue(rc_marks.lap_state(3300.0, 1650.0, 700.0, rc_beams.SPECIAL)["fits"])
        self.assertFalse(rc_marks.lap_state(3300.0, 1660.0, 700.0, rc_beams.SPECIAL)["fits"])
        self.assertTrue(rc_marks.lap_state(3300.0, 1900.0, 700.0, rc_beams.INTERMEDIATE)["fits"])
        self.assertFalse(rc_marks.lap_state(3300.0, 1910.0, 700.0, rc_beams.INTERMEDIATE)["fits"])

    def test_story_names_are_shortened_to_ranges(self):
        stories = ["L01", "L02", "L03", "L04", "Roof"]
        self.assertEqual(rc_drawings.story_ranges(["L03", "L01", "L02", "Roof"], stories), "L01 to L03, Roof")


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class MarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record, cls.span = designed()

    def marks(self):
        return self.record[rc_bars.KEY]["beams"][rc_marks.KEY]

    def test_every_beam_gets_one_mark_with_enough_steel(self):
        part = self.record[rc_bars.KEY]["beams"]
        members = [member["member"] for entry in self.marks() for member in entry["members"]]
        self.assertEqual(sorted(members), list(range(len(part["beams"]))))
        self.assertLess(len(self.marks()), len(members) / 3)
        self.assertEqual([entry["mark"] for entry in self.marks()], [f"B{number}" for number in range(1, len(self.marks()) + 1)])
        for entry in self.marks():
            self.assertLessEqual(entry["utilization"], 1.0)
            for member in entry["members"]:
                row = part["beams"][member["member"]]
                self.assertEqual(entry["clear_mm"], row["cutoffs"]["clear_mm"])
                for zone in rc_bars.ZONES:
                    self.assertLessEqual(entry["stirrups"][zone]["spacing_mm"], row["stirrups"][zone]["spacing_mm"])
                for end, own in zip(("start", "end"), ("end", "start") if member["reversed"] else ("start", "end")):
                    for face in ("top", "bottom"):
                        self.assertEqual(entry["layers"][end][face], row["faces"][own][face]["layers"])
                        self.assertEqual(entry["layers"]["midspan"][face], row["faces"]["midspan"][face]["layers"])
                        mine, shared = row["cutoffs"][face][own], entry["cutoffs"][face][end]
                        for one, common in zip(mine["beyond_column"], shared["beyond_column"], strict=True):
                            self.assertEqual(one["bars"], common["bars"])
                            self.assertGreaterEqual(common["length_mm"], one["length_mm"])
                        for one, common in zip(mine["short_of_column"], shared["short_of_column"], strict=True):
                            self.assertEqual(one["bars"], common["bars"])
                            self.assertLessEqual(common["from_mm"], one["from_mm"])

    def test_the_shared_lengths_are_allowed_for_every_beam(self):
        block, part = self.record[rc_beams.KEY], self.record[rc_bars.KEY]["beams"]
        geometry = rc_bars.beam_geometry(block["section"], MATERIALS, part["bar"], part["stirrup"])
        checked = 0
        for entry in self.marks():
            for member in entry["members"]:
                index = member["member"]
                beam = rc_cutoffs.Beam(self.span, index, block, geometry, entry["stirrups"], {})
                for end, own in zip(("start", "end"), ("end", "start") if member["reversed"] else ("start", "end")):
                    for face in ("top", "bottom"):
                        left = sum(entry["layers"][end][face])
                        for cut in entry["cutoffs"][face][end]["beyond_column"]:
                            left -= cut["bars"]
                            place = cut["length_mm"] if own == "start" else beam.clear - cut["length_mm"]
                            self.assertTrue(beam.may_end(face, place, left), (entry["mark"], index, face, end))
                            checked += 1
        self.assertGreater(checked, 100)

    def test_ends_say_whether_the_bars_run_on(self):
        beams = self.record["member_forces"]["beams"]
        for entry in self.marks():
            for member in entry["members"]:
                beam = beams[member["member"]]
                for end, own in zip(("start", "end"), ("end", "start") if member["reversed"] else ("start", "end")):
                    place = beam[f"{own}_xy_m"]
                    meets = [other for other in beams if other["level"] == beam["level"] and other["direction"] == beam["direction"]
                             and other is not beam and place in (other["start_xy_m"], other["end_xy_m"])]
                    self.assertEqual(entry["ends"][end], "through" if meets else "hook")

    def test_beams_whose_shared_lengths_clash_are_marked_apart(self):
        clear = 5300.0

        class Free:
            def __init__(self):
                self.clear, self.known = clear, {}

            def strength(self, count):
                return {"effective_depth_mm": 635.0}

            def may_end(self, face, place, left):
                return True

        def row(left, right):
            faces = {place: {face: {"bars": count} for face in ("top", "bottom")} for place, count in (("start", 4), ("midspan", 2), ("end", 4))}
            none = {"beyond_column": [], "short_of_column": []}
            return {"faces": faces, "cutoffs": {"top": {end: {"beyond_column": [{"bars": 2, "length_mm": size}], "short_of_column": []}
                                                       for end, size in (("start", left), ("end", right))},
                                                "bottom": {"start": none, "end": none}}}

        anchorage = {face: {"lap_mm": 1630.0} for face in ("top", "bottom")}
        rows = [row(1500.0, 1900.0), row(1900.0, 1500.0)]
        self.assertIsNone(rc_marks.common_cuts([Free(), Free()], rows, [False, False], anchorage, 25.4))
        found = rc_marks.common_cuts([Free(), Free()], rows, [False, True], anchorage, 25.4)
        self.assertEqual([found["top"][end]["beyond_column"][0]["length_mm"] for end in ("start", "end")], [1500.0, 1900.0])
        self.assertIsNotNone(rc_marks.common_cuts([Free()], rows[:1], [False], anchorage, 25.4))

    def test_shared_cuts_move_until_every_beam_allows_them(self):
        class Strict:
            clear = 5300.0

            def __init__(self, reach, start):
                self.reach, self.start = reach, start

            def strength(self, count):
                return {"effective_depth_mm": 635.0}

            def may_end(self, face, place, left):
                return place >= self.reach if face == "top" else place <= self.start

        none = {"beyond_column": [], "short_of_column": []}

        def row(length, begin, spacing):
            faces = {place: {"top": {"bars": top}, "bottom": {"bars": bottom}} for place, top, bottom in
                     (("start", 4, 2), ("midspan", 2, 3), ("end", 2, 3))}
            return {"faces": faces, "stirrups": {"ends": {"spacing_mm": spacing}, "middle": {"spacing_mm": 2 * spacing}},
                    "cutoffs": {"top": {"start": {"beyond_column": [{"bars": 2, "length_mm": length}], "short_of_column": []}, "end": none},
                                "bottom": {"start": {"beyond_column": [], "short_of_column": [{"bars": 1, "from_mm": begin}]}, "end": none}}}

        rows, anchorage = [row(1300.0, 700.0, 150.0), row(1500.0, 900.0, 125.0)], {face: {"lap_mm": 1630.0} for face in ("top", "bottom")}
        for limits, length, begin in (((0.0, 9999.0), 1500.0, 700.0), ((1720.0, 610.0), 1750.0, 600.0)):
            found = rc_marks.common_cuts([Strict(0.0, 9999.0), Strict(*limits)], rows, [False, False], anchorage, 25.4)
            self.assertEqual(found["top"]["start"]["beyond_column"], [{"bars": 2, "length_mm": length}])
            self.assertEqual(found["bottom"]["start"]["short_of_column"], [{"bars": 1, "from_mm": begin}])
        self.assertIsNone(rc_marks.common_cuts([Strict(0.0, 9999.0), Strict(0.0, -1.0)], rows, [False, False], anchorage, 25.4))
        self.assertEqual(rc_marks.stirrups_of(rows), {"legs": 2, "ends": {"spacing_mm": 125.0}, "middle": {"spacing_mm": 250.0}})

    def test_columns_share_a_mark_only_when_built_alike(self):
        part, columns = self.record[rc_bars.KEY]["columns"], self.record["member_forces"]["columns"]
        self.assertEqual(sorted(index for entry in part[rc_marks.KEY] for index in entry["members"]), list(range(len(columns))))
        for entry in part[rc_marks.KEY]:
            for index in entry["members"]:
                row = part["columns"][index]
                self.assertEqual((entry["bar"], entry["tie"], entry["legs"]), (row["bar"], row["tie"], row["ties"]["legs"]))
                self.assertEqual(entry["spacing_mm"], {zone: row["ties"][zone]["spacing_mm"] for zone in rc_bars.COLUMN_ZONES})
                self.assertEqual((entry["base"], entry["roof"]), (columns[index]["story"] == "L01", columns[index]["story"] == "L10"))
            places = rc_marks.column_ties(entry)
            lap = entry["lap"]
            self.assertTrue(lap["close_ties"] and lap["fits"])
            for before, after in zip(places, places[1:]):
                if after > lap["from_mm"] + 1e-6 and before < lap["from_mm"] + lap["length_mm"] - 1e-6:
                    self.assertLessEqual(after - before, entry["spacing_mm"]["ends"] + 1e-6)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {"special": plain(designed()[0]), **{name: RECORDS[name] for name in RECORDS}}

    def test_beam_drawings_show_the_bars_of_their_mark(self):
        for name, record in self.records.items():
            state = rc_drawings.state_of(record)
            zone, diameter = state["part"]["hoop_zone_mm"], state["part"]["geometry"]["diameter_mm"]
            for entry in state["part"][rc_marks.KEY]:
                side, sections = rc_drawings.beam_drawing(entry, state)["views"]
                dots = [item for item in sections.items if item[0] == "circle"]
                step = 620.0
                for order, place in enumerate(("start", "midspan", "end")):
                    mine = [item for item in dots if order * step <= item[2] <= order * step + 400.0]
                    for face, chosen in (("top", [item for item in mine if item[3] > 350.0]), ("bottom", [item for item in mine if item[3] < 350.0])):
                        self.assertEqual(len(chosen), sum(entry["layers"][place][face]), (name, entry["mark"], place, face))
                    for item in mine:
                        self.assertTrue(state["part"]["geometry"]["cover_mm"] + diameter / 2 < item[2] - order * step < 400.0)
                self.assertEqual(len(set(dots)), len(dots))
                ties = [item for item in side.items if item[1] == rc_drawings.TIES]
                self.assertEqual(len(ties), len(rc_marks.beam_ties(entry, zone)))
                for face in ("top", "bottom"):
                    pieces = rc_drawings.runs(entry, face)
                    for place, at in (("start", 0.0), ("midspan", entry["clear_mm"] / 2), ("end", entry["clear_mm"])):
                        there = sum(piece["bars"] for piece in pieces if (piece["from_mm"] is None or piece["from_mm"] <= at)
                                    and (piece["to_mm"] is None or piece["to_mm"] >= at))
                        if place != "midspan" or not any(piece["to_mm"] and piece["from_mm"] is None and piece["to_mm"] >= at for piece in pieces):
                            self.assertGreaterEqual(there, sum(entry["layers"][place][face]))
                words = " ".join(item[6] for item in side.items if item[0] == "text")
                self.assertIn(f'{entry["clear_mm"]:,.0f} clear', words)
                for end in ("start", "end"):
                    for cut in entry["cutoffs"]["top"][end]["beyond_column"]:
                        self.assertIn(f'{cut["bars"]}-D25, to {cut["length_mm"]:,.0f} from the {"left" if end == "start" else "right"} column', words)

    def test_hooks_stay_inside_the_column(self):
        state = rc_drawings.state_of(self.records["special"])
        entry = next(entry for entry in state["part"][rc_marks.KEY] if entry["ends"] == {"start": "through", "end": "hook"})
        points = rc_drawings.bar_line(entry, {"from_mm": None, "to_mm": None}, 100.0, "bottom", state)
        reach = 700.0 - 65.0 - 20.0
        self.assertAlmostEqual(points[-1][0], entry["clear_mm"] + reach - 12.7)
        self.assertAlmostEqual(points[-1][1], 100.0 + 12 * 25.4)
        self.assertEqual(points[0], (-1000.0, 100.0))
        self.assertGreaterEqual(reach, state["part"]["anchorage"]["hook_mm"])

    def test_column_drawings_show_ties_and_laps(self):
        for name, record in self.records.items():
            state = rc_drawings.state_of(record)
            for entry in state["columns"][rc_marks.KEY]:
                side, section = rc_drawings.column_drawing(entry, state)["views"]
                self.assertEqual(sum(1 for item in section.items if item[0] == "circle"), state["columns"]["bars"])
                levels = sorted(item[3] for item in side.items if item[1] == rc_drawings.TIES)
                self.assertTrue(all(0 < level < entry["height_mm"] for level in levels))
                self.assertLessEqual(max(gaps(levels)), max(entry["spacing_mm"].values()) + 1e-6)
                words = [item[6] for item in side.items if item[0] == "text"]
                self.assertIn(f'Lap {entry["lap"]["length_mm"]:,.0f}', words)
                self.assertEqual(entry["lap"]["place"], "above_floor" if state["columns"]["hoop_zone_mm"] is None else "middle", name)

    def test_plans_name_every_member_once(self):
        for record in self.records.values():
            state = rc_drawings.state_of(record)
            plans = [drawing for drawing in rc_drawings.drawings(record) if drawing["kind"] == "plan"]
            self.assertEqual(sum(plan["count"] for plan in plans), len(record["levels"]))
            shown = sum(plan["count"] * sum(1 for item in plan["views"][0].items if item[0] == "text" and item[8]) for plan in plans)
            self.assertEqual(shown, len(state["members"]["beams"]) + len(state["members"]["columns"]))
            swapped = sum(plan["count"] * sum(1 for item in plan["views"][0].items if item[0] == "text" and item[8] and item[6].endswith("R"))
                          for plan in plans)
            self.assertEqual(swapped, sum(member["reversed"] for entry in state["part"][rc_marks.KEY] for member in entry["members"]))
            self.assertGreater(swapped, 0)

    def test_the_cad_file_holds_every_shape(self):
        for record in self.records.values():
            pairs, found = read_dxf(rc_drawings.dxf(record))
            self.assertEqual(pairs[:4], [(0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1009")])
            self.assertEqual(pairs[-1], (0, "EOF"))
            self.assertEqual(sum(1 for pair in pairs if pair == (0, "SECTION")), sum(1 for pair in pairs if pair == (0, "ENDSEC")))
            items = [item for drawing in rc_drawings.drawings(record) for view in drawing["views"] for item in view.items]
            for kind, name in (("line", "LINE"), ("path", "POLYLINE"), ("circle", "CIRCLE")):
                self.assertEqual(sum(1 for item in items if item[0] == kind), sum(1 for entity in found if entity["kind"] == name))
            self.assertEqual(sum(len(item[2]) for item in items if item[0] == "path"), sum(1 for entity in found if entity["kind"] == "VERTEX"))
            self.assertEqual(sum(1 for entity in found if entity["kind"] == "SEQEND"), sum(1 for item in items if item[0] == "path"))
            self.assertLessEqual({entity[8] for entity in found}, set(rc_drawings.COLOURS))
            self.assertEqual({entity[40] for entity in found if entity["kind"] == "CIRCLE"}, {"12.700"})
            texts = [entity[1] for entity in found if entity["kind"] == "TEXT"]
            self.assertTrue(all(text.isascii() for text in texts))
            self.assertIn("not a construction drawing", texts[0])
            boxes = {}
            for entity in found:
                if entity["kind"] == "TEXT" and entity[1].startswith(("Beam B", "Column C", "Plan P")):
                    boxes[entity[1]] = (entity[10], entity[20])
            self.assertEqual(len(set(boxes.values())), len(rc_drawings.drawings(record)))

    def test_a_failed_arrangement_and_foreign_names_are_written_safely(self):
        record = plain(self.records["special"])
        record[rc_bars.KEY]["adequate"] = False
        self.assertIn("DO NOT BUILD FROM IT", rc_drawings.dxf(record))
        self.assertIn("do not build", workspace_drawings.section(record))
        self.assertEqual(rc_drawings.dxf_text("지하\\1\n%%c"), "\\U+C9C0\\U+D558/1 %c")

    def test_laps_that_do_not_fit_ask_for_couplers(self):
        record = plain(self.records["special"])
        record[rc_bars.KEY]["columns"][rc_marks.KEY][0]["lap"]["fits"] = False
        record[rc_bars.KEY]["columns"][rc_marks.KEY][1]["laps_side_by_side"] = False
        record[rc_bars.KEY]["beams"]["anchorage"]["top"]["lap_mm"] = 3100.0
        notes = {drawing["mark"]: " ".join(drawing["notes"]) for drawing in rc_drawings.drawings(record)}
        self.assertIn("use couplers", notes["C1"])
        self.assertIn("lap half of them at a time", notes["C2"])
        self.assertIn("Laps do not fit between the hoops", notes["B1"])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class DrawingPageTests(unittest.TestCase):
    def test_the_page_offers_every_drawing_and_opens_with_a_plan(self):
        for record in RECORDS.values():
            section, found = workspace_drawings.section(record), rc_drawings.drawings(record)
            self.assertEqual(section.count("<option "), len(found))
            self.assertEqual(section.count("<figure "), len(found))
            self.assertEqual(section.count(" hidden>"), len(found) - 1)
            self.assertIn('id="drawing-p1" data-drawing="P1">', section)
            for drawing in found:
                self.assertIn(f'id="drawing-{drawing["mark"].lower()}"', section)
            self.assertIn(section, workspace_bar_layout.design_section(record))
            self.assertIn((rc_drawings.FILE, "Reinforcement drawings"), workspace_bar_layout.files(record))
            self.assertEqual(workspace_bar_layout.content_of(record, rc_drawings.FILE), rc_drawings.dxf(record))

    def test_story_names_are_escaped(self):
        record = json.loads(json.dumps(RECORDS["response spectrum"]).replace('"L01"', '"<b>1"'))
        section = workspace_drawings.section(record)
        self.assertIn("&lt;b&gt;1", section)
        self.assertNotIn("<b>1", section)

    def test_results_without_marks_have_no_drawings(self):
        record = plain(RECORDS["response spectrum"])
        del record[rc_bars.KEY]["beams"][rc_marks.KEY]
        self.assertEqual(workspace_drawings.section(record), "")
        self.assertFalse(workspace_bar_layout.holds(record, rc_drawings.FILE))
        self.assertIn('id="bars-heading"', workspace_bar_layout.design_section(record))

    def test_beams_without_columns_can_be_drawn_alone(self):
        record = plain(RECORDS["response spectrum"])
        del record[rc_bars.KEY]["columns"]
        self.assertEqual({drawing["kind"] for drawing in rc_drawings.drawings(record)}, {"plan", "beam"})
        self.assertNotIn("columns to", workspace_drawings.section(record))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class DrawingCommandTests(unittest.TestCase):
    run_command = test_rc_bars.LayoutCommandTests.run_command

    def test_the_command_writes_the_cad_file(self):
        base = ("analyze-response-spectrum", "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i", "--live-load", "2.5")
        code, output, _ = self.run_command(*base, *OPTIONS, "--column-bars", "4", "--format", "drawings-dxf")
        self.assertEqual(code, 0)
        self.assertGreater(len(read_dxf(output)[1]), 1000)
        code, _, errors = self.run_command(*base, "--format", "drawings-dxf")
        self.assertEqual(code, 1)
        self.assertIn("--format drawings-dxf requires --concrete-strength", errors)


if __name__ == "__main__":
    unittest.main()
