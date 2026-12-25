import csv
from io import StringIO
import json
from math import ceil, sqrt
import unittest

from windforma import joint_moments, load_combinations, rc_bars, rc_beams, rc_columns, rc_cutoffs, rc_joints, seismic_design, wind_combinations
from windforma.frame_analysis import Frame
from windforma.rc_cutoffs import CHECK, ERROR, MOMENT_LIMIT
from windforma.seismic_design import KEY as SEISMIC_KEY
from windforma.time_history import building_frame

from test_rc_bars import A25, D25, beam_design
from test_rc_beams import assert_alike
from test_rc_columns import HAS_NUMPY, HAS_OPENSEES, MATERIALS, RECORDS
from test_rc_joints import SECTION, heights_of, members_of
from test_rc_bars import LayoutCommandTests


CLEAR = 8000.0
LD = 1000.0


def strength(count, layers=None):
    layers = layers or [min(count, 5), max(count - 5, 0)]
    force = count * A25 * 400
    return 0.85 * (A25 * 400 * (layers[0] * 635 + layers[1] * 584.6) - force**2 / (2 * 0.85 * 40 * 400)) / 1e6


def inputs_of(record):
    members, gravity = members_of(record), record[load_combinations.KEY]
    if SEISMIC_KEY in record:
        frame, lateral = building_frame(record["model"])[0], True
    else:
        frame, lateral = Frame(record["model"], [{"id": row["id"], "node_xyz_m": (0.0, 0.0, row["z_m"])} for row in record["levels"]]), False
    flexibility = record[rc_beams.KEY][rc_beams.JOINTS_KEY]["sway_flexibility_per_n"]
    state, loads = rc_columns.state_of(frame, flexibility), gravity["floor_load_n_m2"]
    totals = load_combinations.beam_totals(frame, loads)
    if lateral:
        inputs = seismic_design.beam_inputs(record, record["model"], totals, state)
    else:
        multiplier = record[load_combinations.DESIGN_KEY][wind_combinations.MULTIPLIER]
        inputs = wind_combinations.beam_inputs(members, gravity, multiplier, record["model"], totals, state)
    return frame, loads, state, inputs, members


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class CutTests(unittest.TestCase):
    def beam(self, top=None, bottom=None, shear=0.0, rules=False, clear=CLEAR):
        import numpy as np

        places = np.linspace(0.0, clear, 1601)
        curve = {face: np.maximum(np.vectorize(shape, otypes=[float])(places), 0.0) if shape else np.zeros(1601)
                 for face, shape in (("top", top), ("bottom", bottom))}
        pushed = np.vectorize(shear, otypes=[float])(places) if callable(shear) else np.full(1601, shear)
        span = {"clear_mm": np.array([clear]), "places_mm": places[None], "shear_n": pushed[None],
                "demand_nm": {face: values[None] * 1000 for face, values in curve.items()}}
        block = beam_design([0], rules=rules)
        geometry = rc_bars.beam_geometry(SECTION, MATERIALS, "D25", "D10")
        stirrups = {zone: {"spacing_mm": spacing} for zone, spacing in (("ends", 150.0), ("middle", 300.0))}
        return rc_cutoffs.Beam(span, 0, block, geometry, stirrups, {})

    def test_no_more_than_half_of_the_bars_end_at_one_place(self):
        self.assertEqual([rc_cutoffs.stages(*pair) for pair in ((3, 2), (4, 2), (5, 2), (7, 2), (9, 2), (2, 2))],
                         [[(1, 2)], [(2, 2)], [(2, 3), (1, 2)], [(3, 4), (2, 2)], [(4, 5), (2, 3), (1, 2)], []])

    def test_bars_run_past_the_point_where_they_are_needed(self):
        beam = self.beam(top=lambda x: 400 * (1 - x / 3000))
        free = 3000 * (1 - strength(2) / 400)
        self.assertGreater(free + 635, LD)
        expected = ceil((free + 635) / 50) * 50
        self.assertEqual(beam.from_column("top", "start", 4, 2, LD), [{"bars": 2, "length_mm": expected}])
        self.assertEqual(beam.from_column("top", "start", 4, 2, 2222.0), [{"bars": 2, "length_mm": 2250.0}])
        mirrored = self.beam(top=lambda x: 400 * (1 - (CLEAR - x) / 3000))
        self.assertEqual(mirrored.from_column("top", "end", 4, 2, LD), [{"bars": 2, "length_mm": expected}])

    def test_the_bars_that_go_on_are_anchored_beyond_the_first_cut(self):
        beam = self.beam(top=lambda x: 500 * (1 - x / 3000))
        first, second = (3000 * (1 - strength(count) / 500) for count in (3, 2))
        rows = beam.from_column("top", "start", 5, 2, LD)
        self.assertEqual([row["bars"] for row in rows], [2, 1])
        begin = ceil(max(first + 635, LD) / 50) * 50
        self.assertEqual([row["length_mm"] for row in rows], [begin, ceil(max(second + 635, first + LD, begin + 635) / 50) * 50])
        far = beam.from_column("top", "start", 5, 2, 2400.0)
        self.assertEqual([row["length_mm"] for row in far], [2400.0, ceil((first + 2400) / 50) * 50])

    def test_a_third_of_the_top_bars_passes_the_point_of_inflection(self):
        beam = self.beam(top=lambda x: strength(2) * 0.9 * (1 - x / 3000))
        third = beam.from_column("top", "start", 7, 2, LD)
        self.assertEqual(third[-1]["length_mm"], ceil((3000 + max(635, CLEAR / 16)) / 50) * 50)
        self.assertLess(beam.from_column("top", "start", 6, 2, LD)[-1]["length_mm"], 3000)
        long = self.beam(top=lambda x: strength(2) * 0.9 * (1 - x / 3000), clear=16000.0)
        self.assertEqual(long.from_column("top", "start", 7, 2, LD)[-1]["length_mm"], 4000.0)

    def test_shear_moves_the_end_out_of_the_tension_zone(self):
        concrete = 0.75 * sqrt(40) / 6 * 400 * 635
        full = concrete + 0.75 * 2 * 71.33 * 400 * 635 / 300
        shape = {"top": lambda x: 200 * (1 - x / 3000)}
        self.assertEqual(self.beam(**shape, shear=full * 0.66).from_column("top", "start", 4, 2, LD)[0]["length_mm"], 1000.0)
        pushed = self.beam(**shape, shear=full * 0.74).from_column("top", "start", 4, 2, LD)[0]["length_mm"]
        steel = 2 * A25 / 2 * 400
        doubled = 0.85 * steel * (635 - steel / (2 * 0.85 * 40 * 400)) / 1e6
        self.assertEqual(pushed, ceil(3000 * (1 - doubled / 200) / 50) * 50)
        self.assertEqual(self.beam(**shape, shear=full * 0.76).from_column("top", "start", 4, 2, LD)[0]["length_mm"], 3000.0)

    def test_hoops_at_the_ends_carry_more_shear(self):
        beam = self.beam(rules=True)
        near, far = beam.shear_strength(1000.0, 635.0), beam.shear_strength(1500.0, 635.0)
        self.assertAlmostEqual(near - far, 0.75 * 2 * 71.33 * 400 * 635 * (1 / 150 - 1 / 300))
        self.assertEqual(near, beam.shear_strength(CLEAR - 1000.0, 635.0))

    def test_bottom_bars_begin_before_they_are_needed(self):
        beam = self.beam(bottom=lambda x: 400 - 400 * ((x - 5000) / 3000) ** 2)
        free = 5000 - 3000 * sqrt(1 - strength(2) / 400)
        self.assertEqual(beam.between(4, 2, "start", LD), [{"bars": 2, "from_mm": (free - 635) // 50 * 50}])
        self.assertEqual(beam.between(4, 2, "start", 4000.0), [{"bars": 2, "from_mm": 1000.0}])
        self.assertEqual(beam.between(4, 2, "end", 4000.0), [{"bars": 2, "from_mm": 0.0}])
        aside = self.beam(bottom=lambda x: 400 - 400 * ((x - 7000) / 1000) ** 2)
        self.assertEqual(aside.between(4, 2, "start", 100.0), [{"bars": 2, "from_mm": 4000.0}])

    def test_bars_that_cannot_end_are_run_through(self):
        faces = {place: {"top": {"bars": count}, "bottom": {"bars": below}} for place, count, below in
                 (("start", 4, 2), ("midspan", 2, 3), ("end", 4, 2))}
        anchorage = {face: {"development_mm": LD, "lap_mm": 1300.0} for face in ("top", "bottom")}
        flat = self.beam(top=lambda x: 230.0, bottom=lambda x: 0.0)
        self.assertEqual(rc_cutoffs.lifts(flat, faces, rc_cutoffs.cut(flat, faces, anchorage), anchorage)["midspan", "top"], 3)
        calm = self.beam(top=lambda x: 300 * (1 - x / 1000), bottom=lambda x: 200 - 200 * ((x - 4000) / 3000) ** 2)
        self.assertEqual(rc_cutoffs.lifts(calm, faces, rc_cutoffs.cut(calm, faces, anchorage), anchorage), {})
        long = {**anchorage, "bottom": {"development_mm": 4000.0, "lap_mm": 1300.0}}
        self.assertEqual(rc_cutoffs.lifts(calm, faces, rc_cutoffs.cut(calm, faces, long), long), {("start", "bottom"): 3, ("end", "bottom"): 3})

    def test_thick_bars_need_room_where_the_bending_changes_sides(self):
        beam = self.beam(bottom=lambda x: 200 * (x / 1000 - 1) if x < 4000 else 600.0, shear=150000.0)
        self.assertAlmostEqual(beam.inflection_ratio("start", 2, LD), LD * 150000 / (strength(2) / 0.85 * 1e6))
        self.assertIsNone(self.beam(bottom=lambda x: 100.0).inflection_ratio("start", 2, LD))

    def test_least_steel_holds_along_the_span(self):
        import numpy as np

        self.assertEqual(rc_cutoffs.required(np.array([0.0, 60.0, 90.0, 115.0, 200.0]), 100.0).tolist(), [0.0, 80.0, 120.0, 120.0, 200.0])


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class MomentTests(unittest.TestCase):
    def test_a_uniformly_loaded_beam_by_hand(self):
        import numpy as np

        parts, places = np.array([[60e3, 60e3, -40e3, -40e3, 50e3]]), np.array([[0.0, 1.5, 3.0, 6.0]])
        moment, shear = rc_cutoffs.curves(parts, np.full((1, 16), 20e3), np.array([6.0]), places)
        self.assertTrue(np.allclose(moment[0], [-40e3, -40e3 + 60e3 * 1.5 - 20e3 * 1.5**2 / 2, 50e3, -40e3]))
        self.assertTrue(np.allclose(shear[0], [60e3, 30e3, 0.0, -60e3]))
        bound, _ = rc_cutoffs.bounded(np.array([[5.0, 5.0, 100.0, 60.0, 20.0]]), np.array([6.0]), places)
        self.assertEqual(bound[0].tolist(), [100.0, 60.0, 20.0, 60.0])

    def test_envelopes_meet_the_design_moments_and_close_at_the_far_end(self):
        import numpy as np

        for name, record in RECORDS.items():
            frame, loads, _, inputs, members = inputs_of(record)
            beams = members["beams"]
            spans = np.array([joint_moments.span(beam) for beam in beams])
            intensities = rc_cutoffs.beam_intensities(frame, loads)
            found, _, error = rc_cutoffs.envelope(inputs, intensities, [beam["direction"] for beam in beams], spans,
                                                  np.column_stack((0 * spans, spans / 2, spans)))
            for face in rc_beams.FACES:
                asked = [[row["flexure"][place][face]["moment_nm"] for place in ("start", "midspan", "end")]
                         for row in record[rc_beams.KEY]["beams"]]
                self.assertLess(np.abs(found[face] - asked).max(), 1e-6, name)
            self.assertLess(error, 1e-12)
            wrong = {case: values * 1.01 for case, values in intensities.items()}
            self.assertGreater(rc_cutoffs.envelope(inputs, wrong, [beam["direction"] for beam in beams], spans,
                                                   np.column_stack((0 * spans, spans)))[2], MOMENT_LIMIT)


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class RecordedCutoffTests(unittest.TestCase):
    def test_bundled_records_hold_the_cutoffs_of_their_own_forces(self):
        for name, record in RECORDS.items():
            frame, loads, state, inputs, members = inputs_of(record)
            span = rc_cutoffs.span_state(inputs, frame, loads, members["beams"], record["model"], record[rc_beams.KEY])
            axial, shaken = None, None
            if SEISMIC_KEY in record:
                cases, lateral = seismic_design.column_forces(record)
                axial, shaken = rc_columns.axial_range(cases, inputs["combos"], lateral), record[SEISMIC_KEY]["directions"]
            again = rc_bars.design(members["columns"], members["beams"], record["model"], record[rc_beams.KEY], record[rc_joints.KEY],
                                   heights_of(record), record[rc_columns.KEY], axial, shaken, None, span)
            with self.subTest(record=name):
                assert_alike(self, json.loads(json.dumps(again)), record[rc_bars.KEY])
                self.assertEqual(list(record["checks"])[-2:], [rc_bars.CHECK, CHECK])
                self.assertTrue(record["checks"][CHECK] and record[rc_bars.KEY]["adequate"])
                self.assertEqual(record["tolerances"][ERROR], MOMENT_LIMIT)

    def test_no_recorded_beam_is_short_of_steel_anywhere(self):
        import numpy as np

        for name, record in RECORDS.items():
            frame, loads, _, inputs, members = inputs_of(record)
            beams, model = members["beams"], record["model"]
            spans = np.array([joint_moments.span(beam) for beam in beams])
            places = np.array([np.linspace(0.35, span - 0.35, 997) for span in spans])
            moments, _, _ = rc_cutoffs.envelope(inputs, rc_cutoffs.beam_intensities(frame, loads), [beam["direction"] for beam in beams],
                                                spans, places)
            self.assertEqual((model["column_width_x_m"], model["column_depth_y_m"]), (0.7, 0.7))
            block = record[rc_bars.KEY]
            pieces = {}
            for line in csv.DictReader(StringIO(rc_cutoffs.cutoff_csv(beams, block))):
                key = (line["member"], line["story_id"], float(line["x_m"]), float(line["y_m"]), line["face"])
                pieces.setdefault(key, []).append((int(line["bars"]), float(line["from_mm"]), float(line["to_mm"])))
            cracking = 0.63 * sqrt(40) * 400 * 700**2 / 6 / 1e6
            for index, beam in enumerate(beams):
                for face in rc_beams.FACES:
                    rows = pieces["beam_" + beam["direction"], beam["level"], *beam["start_xy_m"], face]
                    at = (places[index] - 0.35) * 1000
                    counts = sum(count * ((at >= begin - 1e-6) & (at <= stop + 1e-6)) for count, begin, stop in rows)
                    asked = moments[face][index] / 1000
                    asked = np.maximum(asked, np.minimum(1.2 * cracking, asked * 4 / 3))
                    held = np.array([strength(int(count)) for count in counts])
                    self.assertGreaterEqual(counts.min(), 2)
                    self.assertLessEqual((asked / held).max(), 1 + 1e-5, (name, index, face))
                    placed = block["beams"]["beams"][index]["faces"]
                    self.assertEqual([int(counts[0]), int(counts[498]), int(counts[-1])],
                                     [placed[place][face]["bars"] for place in ("start", "midspan", "end")])

    def test_bars_cover_the_largest_moment_beside_midspan(self):
        found = [entry["bottom"]["bars"] for row in RECORDS["record suite"][rc_bars.KEY]["beams"]["beams"]
                 for entry in (row["faces"]["midspan"],) if entry["bottom"]["governed_by"] == rc_bars.SPAN_MOMENT]
        self.assertTrue(found and min(found) >= 3)

    def test_the_weight_is_that_of_the_listed_pieces(self):
        for name, record in RECORDS.items():
            members, block = members_of(record), record[rc_bars.KEY]
            total = 0.0
            for line in csv.DictReader(StringIO(rc_cutoffs.cutoff_csv(members["beams"], block))):
                begins, stops = float(line["from_mm"]) == 0, float(line["to_mm"]) == float(line["clear_span_mm"])
                total += int(line["bars"]) * (float(line["length_mm"]) + 350 * (begins + stops))
            self.assertAlmostEqual(block["beams"]["cutoffs"]["steel_kg"], total * A25 * 7850e-9, places=6)
            self.assertLess(block["beams"]["cutoffs"]["steel_kg"], block["beams"]["cutoffs"]["steel_uncut_kg"], name)

    def test_beams_too_narrow_for_two_bars_get_no_cutoffs(self):
        record = RECORDS["wind"]
        frame, loads, _, inputs, members = inputs_of(record)
        block = {**record[rc_beams.KEY], "section": {**SECTION, "width_mm": 170.0}}
        span = rc_cutoffs.span_state(inputs, frame, loads, members["beams"], record["model"], block)
        found = rc_bars.design(members["columns"], members["beams"], record["model"], block, record[rc_joints.KEY], heights_of(record),
                               span=span)
        self.assertNotIn("cutoffs", found["beams"])
        self.assertFalse(found["adequate"])
        self.assertEqual(len(rc_cutoffs.cutoff_csv(members["beams"], found).splitlines()), 1)

    def test_beams_too_weak_beside_midspan_or_with_loose_bars_fail(self):
        record = RECORDS["wind"]
        frame, loads, _, inputs, members = inputs_of(record)
        span = rc_cutoffs.span_state(inputs, frame, loads, members["beams"], record["model"], record[rc_beams.KEY])

        def designed(changed):
            return rc_bars.design(members["columns"], members["beams"], record["model"], record[rc_beams.KEY], record[rc_joints.KEY],
                                  heights_of(record), span={**span, **changed})["beams"]

        self.assertTrue(designed({})["adequate"])
        weak = designed({"demand_nm": {**span["demand_nm"], "bottom": span["demand_nm"]["bottom"] * 10}})
        self.assertEqual((weak["counts"]["flexure_inadequate"], weak["counts"]["stirrups_too_close"], weak["adequate"]), (0, 0, False))
        self.assertEqual((weak["cutoffs"]["counts"][rc_cutoffs.TOO_WEAK], weak["counts"]["beams"]), (120, 120))
        loose = designed({"shear_n": span["shear_n"] * 1.3})
        self.assertGreater(loose["cutoffs"]["counts"][rc_cutoffs.SMALL_BARS], 0)
        self.assertEqual((loose["cutoffs"]["counts"][rc_cutoffs.TOO_WEAK], loose["adequate"]), (0, False))

    def test_stories_state_the_longest_added_bars(self):
        for record in RECORDS.values():
            part, members = record[rc_bars.KEY]["beams"], members_of(record)
            for story in part["stories"]:
                rows = [row["cutoffs"] for beam, row in zip(members["beams"], part["beams"], strict=True) if beam["level"] == story["id"]]
                first = [row["top"][end]["beyond_column"][0]["length_mm"] for row in rows for end in ("start", "end")
                         if row["top"][end]["beyond_column"]]
                self.assertEqual(story["top_lengths_mm"][0]["length_mm"], max(first))
                self.assertEqual(story["short_bottom_bars"], sum(rc_cutoffs.starts_inside(row) for row in rows))
                for row in rows:
                    for end in ("start", "end"):
                        for entry in row["top"][end]["beyond_column"]:
                            self.assertGreaterEqual(entry["length_mm"], 0.6 * D25 * 400 / sqrt(40) * 1.3)
                            self.assertEqual(entry["length_mm"] % 50, 0)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class CutoffCommandTests(unittest.TestCase):
    run_command = LayoutCommandTests.run_command

    def test_commands_write_and_refuse_the_cutoffs(self):
        base = ("analyze-frame", "--live-load", "2.5", "--wind-load-multiplier", "2")
        code, output, _ = self.run_command(*base, "--concrete-strength", "40", "--rebar-yield", "400", "--bar-centre", "65", "--format",
                                           "beam-cutoffs-csv")
        lines = list(csv.DictReader(StringIO(output)))
        self.assertEqual((code, {line["adequate"] for line in lines}, len({tuple(line.values())[:6] for line in lines})), (0, {"yes"}, 120))
        code, _, errors = self.run_command(*base, "--format", "beam-cutoffs-csv")
        self.assertEqual(code, 1)
        self.assertIn("requires --concrete-strength", errors)


del LayoutCommandTests


if __name__ == "__main__":
    unittest.main()
