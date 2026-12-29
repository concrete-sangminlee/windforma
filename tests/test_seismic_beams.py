from contextlib import redirect_stderr, redirect_stdout
import csv
from importlib.util import find_spec
from io import StringIO
import json
import unittest

from windforma import load_combinations, member_forces, rc_beams, rc_joints, seismic_design
from windforma.cli import main
from windforma.load_combinations import DEAD, DEAD_STAGED, LIVE, ROOF_LIVE, SEISMIC
from windforma.rc_beams import (
    CHECK, ERROR, FACES, FIFTH_OF_LARGEST, INTERMEDIATE, JOINTS_KEY, KEY, LOCATIONS, ROUND_TRIP_LIMIT, RULES_KEY, THIRD_OF_TOP,
)
from windforma.seismic_design import KEY as SEISMIC_KEY, SYSTEMS, beam_csv, beam_design, beam_rules
from windforma.time_history import building_frame
from windforma.workspace_example import (
    SEISMIC_BEAMS, SEISMIC_MODEL, SPECTRUM, SPECTRUM_GRAVITY, SPECTRUM_RECORD, SUITE_DESIGN, SUITE_DRIFT_LIMIT_PCT, SUITE_RECORD,
)

from test_joint_moments import expected_raises, state_of
from test_load_combinations import OFFICE
from test_rc_beams import assert_alike
from test_record_suite import TARGET, pairs, two_way


HAS_NUMPY = find_spec("numpy") is not None
HAS_OPENSEES = HAS_NUMPY and find_spec("openseespy") is not None
RECORDS = {"response spectrum": json.loads(SPECTRUM_RECORD.read_bytes()), "record suite": json.loads(SUITE_RECORD.read_bytes())}
ENDS = ("start", "end")
SMALL_BEAMS = {"concrete_strength_mpa": 30.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0}


def totals(report):
    return load_combinations.beam_totals(building_frame(report["model"])[0], report[load_combinations.KEY]["floor_load_n_m2"])


def seismic_shears(report):
    members = report[SEISMIC_KEY][member_forces.KEY]
    forces, _ = load_combinations.seismic_forces(report, members["force_factor"],
                                                 members["torsion"] == member_forces.AMPLIFIED_PART,
                                                 members[seismic_design.CATEGORY_KEY])
    return forces["beams"][:, 0]


def worst_shear(report, index, end, multiple, raises):
    gravity = report[load_combinations.KEY]
    load = totals(report)

    def at(case):
        carried = gravity["cases"][case]["beams"][index][0]
        return carried if end == "end" else float(load[case][index]) - carried

    quake = float(seismic_shears(report)[index])
    found = {}
    for row in report[SEISMIC_KEY][load_combinations.DESIGN_KEY]["combinations"]:
        up = down = 0.0
        for case, factor in row["factors"].items():
            if case == SEISMIC:
                pushed = multiple * factor * (quake + raises[row["equation"]][index][0])
                up, down = up + pushed, down - pushed
            elif case == DEAD:
                up, down = up + factor * max(at(DEAD), at(DEAD_STAGED)), down + factor * min(at(DEAD), at(DEAD_STAGED))
            else:
                placed = [factor * at(name) for name in gravity["cases"] if name.split("@")[0] == case]
                up, down = up + max(*placed, 0.0), down + min(*placed, 0.0)
        found[row["equation"]] = max(up, -down)
    return found


class RuleChoiceTests(unittest.TestCase):
    def test_each_system_names_the_beam_rules_it_brings(self):
        self.assertIsNone(beam_rules("rc_ordinary_moment_frame"))
        self.assertEqual(beam_rules("rc_intermediate_moment_frame"), INTERMEDIATE)
        self.assertEqual(beam_rules("rc_special_moment_frame"), "special_moment_frame")
        steel = [system for system in SYSTEMS if system.startswith("steel")]
        self.assertEqual(len(steel), 3)
        for system in steel:
            with self.subTest(system=system), self.assertRaisesRegex(ValueError, "needs a reinforced concrete moment frame"):
                beam_rules(system)
        self.assertEqual(set(SYSTEMS) - set(steel), {"rc_ordinary_moment_frame", "rc_intermediate_moment_frame",
                                                     "rc_special_moment_frame"})


@unittest.skipUnless(HAS_NUMPY, "requires numpy")
def without_modulus(block):
    return {**block, "conditions": [row for row in block["conditions"] if row["key"] != "concrete_modulus"]}


class BundledRecordTests(unittest.TestCase):
    def test_bundled_records_hold_the_beam_design_of_their_own_forces(self):
        for name, report in RECORDS.items():
            with self.subTest(record=name):
                block = report[KEY]
                self.assertTrue(report["verified"])
                self.assertTrue(report["checks"][CHECK])
                self.assertEqual(list(report["checks"])[-5:], [CHECK, "column_design_strength", rc_joints.CHECK,
                                                                 "bar_layout_strength", "bar_cutoff_moments"])
                self.assertTrue(report["checks"]["gravity_equilibrium"])
                self.assertEqual(report["errors"][ERROR], block["strength_relative"])
                self.assertLessEqual(block["strength_relative"], ROUND_TRIP_LIMIT)
                self.assertEqual(report["tolerances"][ERROR], ROUND_TRIP_LIMIT)
                self.assertEqual(report[SEISMIC_KEY]["system"]["key"], SUITE_DESIGN["system"])
                self.assertEqual(block["inputs"], SEISMIC_BEAMS)
                self.assertEqual(block[RULES_KEY]["system"], INTERMEDIATE)
                self.assertEqual(block["combinations"],
                                 [row["equation"] for row in report[SEISMIC_KEY][load_combinations.DESIGN_KEY]["combinations"]])
                self.assertEqual(len(block["beams"]), len(report[member_forces.KEY]["beams"]))
                self.assertTrue(block["adequate"])
                again = beam_design(report, report["model"], SEISMIC_BEAMS, totals(report), state_of(report))
                assert_alike(self, json.loads(json.dumps(again)), block)

    def test_recorded_shear_is_the_worst_combination_with_the_earthquake_doubled(self):
        for name, report in RECORDS.items():
            raised, raises = 0, expected_raises(report)
            for index, row in enumerate(report[KEY]["beams"]):
                for end in ENDS:
                    entry = row["shear"][end]
                    doubled, single = (worst_shear(report, index, end, multiple, raises) for multiple in (2.0, 1.0))
                    with self.subTest(record=name, beam=index, end=end):
                        self.assertAlmostEqual(entry["shear_n"], max(doubled.values()), delta=1e-6 * entry["shear_n"])
                        self.assertAlmostEqual(entry["shear_n"], doubled[entry["combination"]], delta=1e-6 * entry["shear_n"])
                        self.assertEqual(entry["seismic_multiple"], 2.0 if entry["combination"] in ("1.7-5", "1.7-7") else 1.0)
                        self.assertLessEqual(entry["spacing_limit_mm"], report[KEY][RULES_KEY]["hoop_spacing_limit_mm"])
                    raised += max(doubled.values()) > max(single.values()) * (1.0 + 1e-9)
            self.assertGreater(raised, len(report[KEY]["beams"]), name)

    def test_recorded_steel_keeps_the_strength_floors_of_the_intermediate_frame(self):
        for name, report in RECORDS.items():
            floors = {THIRD_OF_TOP: 0, FIFTH_OF_LARGEST: 0}
            for index, row in enumerate(report[KEY]["beams"]):
                faces = row["flexure"]
                nominal = {end: {face: faces[end][face]["design_moment_nm"] / faces[end][face]["reduction_factor"]
                                 if faces[end][face]["steel_mm2"] else 0.0 for face in FACES} for end in ENDS}
                fifth = 0.85 * max(nominal[end][face] for end in ENDS for face in FACES) / 5.0
                for location in LOCATIONS:
                    for face in FACES:
                        entry = faces[location][face]
                        third = 0.85 * nominal[location]["top"] / 3.0 if location in ENDS and face == "bottom" else 0.0
                        floor = max(third, fifth)
                        with self.subTest(record=name, beam=index, location=location, face=face):
                            self.assertGreaterEqual(entry["design_moment_nm"], floor * (1.0 - 1e-9))
                            if entry["governed_by"] in floors:
                                floors[entry["governed_by"]] += 1
                                self.assertAlmostEqual(entry["design_moment_nm"], floor, delta=1e-9 * floor)
                                self.assertEqual(entry["governed_by"], THIRD_OF_TOP if third > fifth else FIFTH_OF_LARGEST)
                                self.assertGreater(entry["design_moment_nm"], entry["moment_nm"])
                            else:
                                self.assertGreaterEqual(entry["design_moment_nm"], entry["moment_nm"])
                            self.assertGreater(entry["steel_mm2"], 0.0)
            self.assertGreater(floors[THIRD_OF_TOP], 0, name)
            self.assertGreaterEqual(floors[FIFTH_OF_LARGEST], len(report[KEY]["beams"]), name)

    def test_worked_example_of_the_guide_follows_from_the_record_by_hand(self):
        report = RECORDS["response spectrum"]
        block, gravity = report[KEY], report[load_combinations.KEY]["cases"]
        top = max(block["stories"], key=lambda row: row["top_steel_mm2"]["value"])
        entry = top["top_steel_mm2"]
        index, beam = entry["member"], report[member_forces.KEY]["beams"][entry["member"]]
        self.assertEqual((top["id"], beam["direction"], beam["start_xy_m"], beam["end_xy_m"], entry["location"]),
                         ("L03", "y", [0.0, -6.5], [0.0, 0.0], "start"))
        members = report[SEISMIC_KEY][member_forces.KEY]
        forces, _ = load_combinations.seismic_forces(report, members["force_factor"],
                                                     members["torsion"] == member_forces.AMPLIFIED_PART,
                                                     members[seismic_design.CATEGORY_KEY])
        quake_shear, quake_moment = (float(value) / 1000.0 for value in forces["beams"][index][:2])
        dead, staged, live = (gravity[case]["beams"][index] for case in (DEAD, DEAD_STAGED, LIVE))
        moments = [round(value[1] / 1000.0, 1) for value in (dead, staged, live)]
        self.assertEqual((moments, round(quake_moment, 1)), ([232.4, 213.8, 41.2], 284.3))
        columns = {row["story"]: place for place, row in enumerate(report[member_forces.KEY]["columns"])
                   if (row["x_m"], row["y_m"]) == (0.0, -6.5)}
        _, (along, lateral) = seismic_design.column_forces(report)[1]
        below, above = float(lateral[columns["L03"]][6]) / 1000.0, float(lateral[columns["L04"]][4]) / 1000.0
        stories = {row["id"]: row for row in block[JOINTS_KEY]["stories"]}
        indexes = [round(stories[story]["stability_index"]["y"], 4) for story in ("L03", "L04")]
        self.assertEqual((along, round(below, 1), round(above, 1), indexes), ("y", 156.6, 134.0, [0.0686, 0.0629]))
        self.assertEqual([round(1.0 / (1.0 - value), 4) for value in indexes], [1.0737, 1.0671])
        more = 0.0737 * 156.6 + 0.0671 * 134.0
        self.assertEqual(round(more, 1), 20.5)
        self.assertAlmostEqual(block["beams"][index]["flexure"]["start"]["top"]["sway_raise_nm"] / 1000.0, more, delta=0.05)
        hogging = 1.2 * 232.4 + 284.3 + 20.5 + 0.5 * 41.2
        faces = block["beams"][index]["flexure"]
        self.assertAlmostEqual(faces["start"]["top"]["moment_nm"] / 1000.0, hogging, delta=0.1)
        self.assertEqual((round(hogging, 1), round(entry["value"]), round(faces["start"]["top"]["net_tensile_strain"], 4),
                          faces["start"]["top"]["reduction_factor"]), (604.3, 3009, 0.0156, 0.85))
        self.assertEqual(round(100.0 * entry["value"] / (400.0 * 635.0), 2), 1.18)
        sagging = 284.3 - 0.9 * 213.8
        bottom = faces["start"]["bottom"]
        self.assertAlmostEqual(bottom["moment_nm"] / 1000.0, sagging, delta=0.1)
        cracking = block["values"]["cracking_moment_nm"] / 1000.0
        self.assertEqual((round(sagging, 1), round(1.2 * cracking, 1)), (91.9, 156.2))
        nominal = 604.3 / 0.85
        self.assertEqual((round(nominal, 1), round(0.85 * nominal / 3.0, 1), round(0.85 * nominal / 5.0, 1)), (710.9, 201.4, 120.9))
        self.assertAlmostEqual(bottom["design_moment_nm"] / 1000.0, 0.85 * nominal / 3.0, delta=0.05)
        self.assertEqual((bottom["governed_by"], round(bottom["steel_mm2"])), (THIRD_OF_TOP, 954))
        middle = faces["midspan"]["top"]
        self.assertAlmostEqual(middle["design_moment_nm"] / 1000.0, 0.85 * nominal / 5.0, delta=0.05)
        self.assertEqual((middle["moment_nm"], middle["governed_by"], round(middle["steel_mm2"])), (0.0, FIFTH_OF_LARGEST, 567))
        load = totals(report)
        shears = [round((float(load[case][index]) - value[0]) / 1000.0, 1)
                  for case, value in ((DEAD, dead), (DEAD_STAGED, staged), (LIVE, live))]
        self.assertEqual((shears, round(quake_shear, 1)), ([158.6, 154.8, 28.4], 85.2))
        self.assertEqual(round((20.54 + 19.17) / 6.5, 2), 6.11)
        doubled, single = 1.2 * 158.6 + 2.0 * (85.16 + 6.11) + 0.5 * 28.4, 1.2 * 158.6 + 85.16 + 6.11 + 0.5 * 28.4
        end = block["beams"][index]["shear"]["start"]
        self.assertAlmostEqual(end["shear_n"] / 1000.0, doubled, delta=0.1)
        concrete = block["values"]["concrete_shear_n"] / 1000.0
        self.assertEqual((round(doubled, 1), round(single, 1), round(end["shear_n"] / 1000.0, 2), round(concrete, 2),
                          round(387.02 / 0.75 - 267.74, 1), round(end["steel_n"] / 1000.0, 1)),
                         (387.1, 295.8, 387.02, 267.74, 248.3, 248.3))
        self.assertEqual((round(248_300 / (400.0 * 635.0), 3), round(end["stirrups_mm2_per_m"]),
                          round((single / 0.75 - concrete) / (400.0 * 635.0) * 1e6)), (0.978, 978, 499))
        self.assertEqual((end["spacing_limit_mm"], block[RULES_KEY]["hoop_zone_length_mm"], round(2 * 71 / 0.14)),
                         (158.75, 1400.0, 1014))
        rules = [face["governed_by"] for row in block["beams"] for both in row["flexure"].values() for face in both.values()]
        ends = [row["shear"][at]["governed_by"] for row in block["beams"] for at in ENDS]
        self.assertEqual([rules.count(name) for name in ("strength", "cracking_moment", THIRD_OF_TOP, FIFTH_OF_LARGEST)],
                         [360, 188, 52, 120])
        self.assertEqual(([ends.count(name) for name in ("strength", "minimum", "none")], len(rules), len(ends)),
                         ([104, 132, 4], 720, 240))
        bare = [index for index, row in enumerate(block["beams"]) if "none" in (row["shear"][at]["governed_by"] for at in ENDS)]
        self.assertEqual({report[member_forces.KEY]["beams"][index]["level"] for index in bare}, {"L10"})
        self.assertEqual([[round(row[name]["value"]) for name in ("top_steel_mm2", "bottom_steel_mm2", "stirrups_mm2_per_m")]
                          for row in reversed(block["stories"])],
                         [[1520, 736, 395], [2237, 921, 411], [2412, 922, 539], [2598, 923, 656], [2725, 948, 746],
                          [2862, 1073, 843], [2971, 1207, 929], [3009, 1281, 978], [2952, 1270, 972], [2514, 1021, 757]])
        self.assertEqual(f'{report["errors"][ERROR]:.0e}', "1e-14")
        suite = RECORDS["record suite"]
        stories = {row["id"]: row for row in suite[KEY]["stories"]}
        self.assertEqual((round(stories["L02"]["top_steel_mm2"]["value"]), round(stories["L02"]["bottom_steel_mm2"]["value"]),
                          round(stories["L02"]["stirrups_mm2_per_m"]["value"])), (3165, 1619, 1213))
        for name, expected in (("top_steel_mm2", "L02"), ("bottom_steel_mm2", "L02"), ("stirrups_mm2_per_m", "L02")):
            self.assertEqual(max(suite[KEY]["stories"], key=lambda row: row[name]["value"])["id"], expected)
        rules = [face["governed_by"] for row in suite[KEY]["beams"] for both in row["flexure"].values() for face in both.values()]
        ends = [row["shear"][at]["governed_by"] for row in suite[KEY]["beams"] for at in ENDS]
        self.assertEqual((rules.count(THIRD_OF_TOP) + rules.count(FIFTH_OF_LARGEST), ends.count("strength")), (164, 130))
        self.assertEqual(f'{suite["errors"][ERROR]:.0e}', "1e-14")

    def test_table_of_a_record_lists_every_beam_with_the_earthquake_multiple(self):
        for name, report in RECORDS.items():
            rows = list(csv.DictReader(StringIO(beam_csv(report))))
            with self.subTest(record=name):
                self.assertEqual(len(rows), 8 * len(report[KEY]["beams"]))
                self.assertEqual({row["earthquake_multiple"] for row in rows if row["check"] == "flexure"}, {""})
                self.assertLessEqual({row["earthquake_multiple"] for row in rows if row["check"] == "shear"}, {"1.0", "2.0"})
                first = report[KEY]["beams"][0]["shear"]["start"]
                self.assertEqual((float(rows[6]["demand"]), rows[6]["combination"], float(rows[6]["earthquake_multiple"])),
                                 (first["shear_n"], first["combination"], first["seismic_multiple"]))


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class OpenSeesBeamTests(unittest.TestCase):
    def test_response_spectrum_reproduces_the_recorded_beam_design(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        record = RECORDS["response spectrum"]
        choice = {"drift_limit_pct": SUITE_DRIFT_LIMIT_PCT, "design": SUITE_DESIGN, "gravity_loads": SPECTRUM_GRAVITY}
        fresh = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), SPECTRUM, **choice, beam_materials=SEISMIC_BEAMS)
        self.assertTrue(fresh["verified"], fresh["checks"])
        assert_alike(self, json.loads(json.dumps(fresh[KEY])), record[KEY])
        plain = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), SPECTRUM, **choice)
        self.assertNotIn(KEY, plain)
        self.assertNotIn(CHECK, plain["checks"])
        self.assertNotIn(ERROR, plain["tolerances"])
        self.assertEqual(sorted(set(fresh) - set(plain)), ["bar_layout", KEY, rc_joints.KEY])
        self.assertEqual(without_modulus(fresh[SEISMIC_KEY]), without_modulus(plain[SEISMIC_KEY]))
        self.assertEqual(fresh[load_combinations.KEY], plain[load_combinations.KEY])

    def test_ordinary_frame_is_sized_for_its_larger_forces_without_the_frame_rules(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        ordinary = analyze_response_spectrum(SEISMIC_MODEL.read_bytes(), SPECTRUM,
                                             design={**SUITE_DESIGN, "system": "rc_ordinary_moment_frame"},
                                             gravity_loads=SPECTRUM_GRAVITY, beam_materials=SEISMIC_BEAMS)
        block, kept = ordinary[KEY], RECORDS["response spectrum"][KEY]
        self.assertTrue(ordinary["checks"][CHECK])
        self.assertNotIn(RULES_KEY, block)
        self.assertEqual({entry["governed_by"] for row in block["beams"] for faces in row["flexure"].values()
                          for entry in faces.values()}, {"none", "strength", "cracking_moment"})
        raises = expected_raises(ordinary)
        for index, row in enumerate(block["beams"]):
            for end in ENDS:
                entry = row["shear"][end]
                self.assertNotIn("seismic_multiple", entry)
                single = worst_shear(ordinary, index, end, 1.0, raises)
                self.assertAlmostEqual(entry["shear_n"], max(single.values()), delta=1e-6 * entry["shear_n"])
        self.assertAlmostEqual(ordinary[SEISMIC_KEY]["force_factor"] / RECORDS["response spectrum"][SEISMIC_KEY]["force_factor"],
                               5.0 / 3.0, places=12)
        most = [max(story["top_steel_mm2"]["value"] for story in part["stories"]) for part in (block, kept)]
        self.assertGreater(most[0], most[1])

    def test_analysis_refuses_a_beam_design_it_cannot_make(self):
        from windforma.spectrum_analysis import analyze_response_spectrum

        raw = SEISMIC_MODEL.read_bytes()
        full = {"design": SUITE_DESIGN, "gravity_loads": SPECTRUM_GRAVITY}
        for choice, message in (
                ({}, "A beam design needs the load combinations"),
                ({"design": SUITE_DESIGN}, "A beam design needs the load combinations"),
                ({**full, "design": {**SUITE_DESIGN, "system": "rc_special_moment_frame"}}, "special moment frame"),
                ({**full, "design": {**SUITE_DESIGN, "system": "steel_intermediate_moment_frame"}},
                 "needs a reinforced concrete moment frame")):
            with self.subTest(choice=choice), self.assertRaisesRegex(ValueError, message):
                analyze_response_spectrum(raw, SPECTRUM, **choice, beam_materials=SEISMIC_BEAMS)
        for wrong, message in (({**SEISMIC_BEAMS, "concrete_strength_mpa": 17.0}, "between 18 and 90 MPa"),
                               ({**SEISMIC_BEAMS, "stirrup_yield_mpa": 600.0}, "at most 500 MPa"),
                               ({**SEISMIC_BEAMS, "bar_centre_mm": 350.0}, "below half the beam depth, 350 mm"),
                               ({"concrete_strength_mpa": 40.0}, "A beam design needs the concrete strength")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, message):
                analyze_response_spectrum(raw, SPECTRUM, **full, beam_materials=wrong)

    def test_record_suite_designs_its_beams_from_the_design_forces_of_the_suite(self):
        from windforma.record_suite import analyze_suite

        choice = {"target": TARGET, "design": {"system": "rc_intermediate_moment_frame", "seismic_class": "i"},
                  "gravity_loads": OFFICE}
        plain = analyze_suite(two_way(), pairs(3, 120), **choice)
        summary = analyze_suite(two_way(), pairs(3, 120), **choice, beam_materials=SMALL_BEAMS)
        self.assertTrue(summary["verified"], summary["checks"])
        self.assertTrue(summary["checks"][CHECK])
        self.assertEqual(list(summary["checks"])[-4:], [CHECK, rc_joints.CHECK, "bar_layout_strength", "bar_cutoff_moments"])
        self.assertEqual(summary["tolerances"], {**plain["tolerances"], ERROR: ROUND_TRIP_LIMIT,
                                                 rc_joints.ERROR: rc_joints.STRENGTH_LIMIT, "bar_layout_strength_relative": 1e-6,
                                                "bar_cutoff_moments_relative": 1e-8})
        self.assertEqual(sorted(set(summary) - set(plain)), ["bar_layout", KEY, rc_joints.KEY])
        self.assertEqual(without_modulus(summary[SEISMIC_KEY]), without_modulus(plain[SEISMIC_KEY]))
        block = summary[KEY]
        self.assertEqual((block["inputs"], block[RULES_KEY]["system"]), (SMALL_BEAMS, INTERMEDIATE))
        assert_alike(self, json.loads(json.dumps(beam_design(summary, summary["model"], SMALL_BEAMS, totals(summary),
                                                            state_of(summary)))), block)
        raises = expected_raises(summary)
        for index, row in enumerate(block["beams"]):
            for end in ENDS:
                doubled = worst_shear(summary, index, end, 2.0, raises)
                self.assertAlmostEqual(row["shear"][end]["shear_n"], max(doubled.values()),
                                       delta=1e-6 * max(row["shear"][end]["shear_n"], 1.0))
        with self.assertRaisesRegex(ValueError, "A beam design needs the load combinations"):
            analyze_suite(two_way(), pairs(3, 120), target=TARGET, design=choice["design"], beam_materials=SMALL_BEAMS)
        with self.assertRaisesRegex(ValueError, "special moment frame"):
            analyze_suite(two_way(), pairs(3, 120), **{**choice, "design": {"system": "rc_special_moment_frame",
                                                                           "seismic_class": "i"}}, beam_materials=SMALL_BEAMS)


@unittest.skipUnless(HAS_OPENSEES, "requires the structural extra")
class BeamCommandTests(unittest.TestCase):
    DESIGN = ("--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i", "--live-load", "2.5",
              "--roof-live-load", "1")
    BEAMS = ("--concrete-strength", "40", "--rebar-yield", "400", "--bar-centre", "65")

    def run_command(self, *options):
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(["analyze-response-spectrum", *options])
        return code, output.getvalue(), messages.getvalue()

    def test_command_writes_the_design_and_its_table(self):
        code, output, _ = self.run_command("--drift-limit-pct", SUITE_DRIFT_LIMIT_PCT, *self.DESIGN, *self.BEAMS)
        self.assertEqual(code, 0)
        report = json.loads(output)
        assert_alike(self, report[KEY], RECORDS["response spectrum"][KEY])
        code, table, _ = self.run_command(*self.DESIGN, *self.BEAMS, "--format", "beams-csv")
        self.assertEqual(code, 0)
        rows = list(csv.DictReader(StringIO(table)))
        kept = list(csv.DictReader(StringIO(beam_csv(RECORDS["response spectrum"]))))
        self.assertEqual(len(rows), len(kept))
        for row, other in zip(rows, kept, strict=True):
            self.assertEqual([row[key] for key in ("member", "story_id", "check", "location", "face", "governed_by", "combination")],
                             [other[key] for key in ("member", "story_id", "check", "location", "face", "governed_by", "combination")])
            self.assertAlmostEqual(float(row["required"]), float(other["required"]), delta=1e-6 * max(1.0, float(other["required"])))

    def test_commands_refuse_half_a_design(self):
        for options, message in (
                (self.BEAMS, "A beam design needs the load combinations: give --design-system, --seismic-class and --live-load"),
                ((*self.DESIGN[:4], *self.BEAMS), "give --design-system, --seismic-class and --live-load"),
                ((*self.DESIGN, "--concrete-strength", "40"), "needs --concrete-strength, --rebar-yield and --bar-centre together"),
                ((*self.DESIGN, "--format", "beams-csv"), "--format beams-csv requires --concrete-strength"),
                (("--format", "beams-csv"), "--format beams-csv requires --design-system and --seismic-class"),
                ((*self.DESIGN[:1], "rc-special-moment-frame", *self.DESIGN[2:], *self.BEAMS), "special moment frame"),
                ((*self.DESIGN[:1], "steel-ordinary-moment-frame", *self.DESIGN[2:], *self.BEAMS),
                 "needs a reinforced concrete moment frame")):
            with self.subTest(options=options):
                code, output, messages = self.run_command(*options)
                self.assertEqual((code, output), (1, ""))
                self.assertIn(message, messages)
        output, messages = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(messages):
            code = main(["analyze-ground-motion-suite", *self.BEAMS])
        self.assertEqual((code, output.getvalue()), (1, ""))
        self.assertIn("give --design-system, --seismic-class and --live-load", messages.getvalue())


if __name__ == "__main__":
    unittest.main()
