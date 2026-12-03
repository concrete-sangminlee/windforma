import csv
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from math import log
import tomllib
import unittest

from windforma.wind_design import ASCE, KDS, calculate_wind_design, wind_design_csv
from windforma.workspace_cladding import example_setup, setup_worksheet, worksheet_fields
from windforma.workspace_design import calculate_worksheet, design_template, render_design


class WindDesignTests(unittest.TestCase):
    def test_guided_cladding_matches_canonical_worksheets_and_restores_inputs(self):
        for standard in (KDS, ASCE):
            with self.subTest(standard=standard):
                values = example_setup(standard)
                with self.assertRaisesRegex(ValueError, "Confirm the building"):
                    setup_worksheet(standard, values)
                values["scope_confirmed"] = "yes"
                source = design_template(standard, cladding=True)
                generated = setup_worksheet(standard, values)
                self.assertEqual(tomllib.loads(generated), tomllib.loads(source))
                self.assertEqual(setup_worksheet(standard, worksheet_fields(generated, standard=standard)), generated)
                self.assertEqual(wind_design_csv(calculate_worksheet(generated), cladding_loads=True),
                                 wind_design_csv(calculate_worksheet(source), cladding_loads=True))

    def test_guided_kds_keeps_project_supplied_internal_coefficients_and_unicode(self):
        values = example_setup(KDS)
        values.update({"scope_confirmed": "yes", "case.internal_pressure": "specified", "case.internal_positive": "0.2",
                       "case.internal_negative": "-0.4", "case.internal_coefficient_source": '현장 "A" 🏙',
                       "component.0.id": "외장재 A"})
        record = calculate_worksheet(setup_worksheet(KDS, values))["wall_cladding"]
        self.assertEqual(record["internal_positive"], 0.2)
        self.assertEqual(record["internal_coefficient_source"], '현장 "A" 🏙')
        self.assertEqual(record["components"][0]["id"], "외장재 A")
        values["wind_from_deg"] = "NaN"
        with self.assertRaisesRegex(ValueError, "finite number for Wind from north"):
            setup_worksheet(KDS, values)

    def test_kds_uses_speed_factors_before_squaring_and_roof_q_for_walls(self):
        config = tomllib.loads(design_template(KDS))
        config["factors"].update(directionality_speed_factor=0.85, topographic_speed_factor=1.1,
                                 importance_class="2")
        report = calculate_wind_design(config)
        self.assertEqual([row["kzr"] for row in report["levels"][:2]], [1.0, 1.0])
        self.assertAlmostEqual(report["levels"][1]["velocity_pressure_pa"], 773.2083012500001)
        self.assertAlmostEqual(report["roof_velocity_pressure_pa"], 1081.3084127156462)
        row = report["wall_strip_loads"][1]
        self.assertEqual(row["external_pressure_reference_height_m"], 30)
        self.assertAlmostEqual(row["net_pressure_pa"], 1.8 * 1081.3084127156462 * 0.9)
        self.assertAlmostEqual(row["signed_strip_load_n"], row["net_pressure_pa"] * 12)

    def test_asce_excludes_directionality_from_q_and_keeps_internal_cases_separate(self):
        raw = design_template(ASCE)
        report = calculate_worksheet(raw)
        self.assertEqual(report["inputs_sha256"], sha256(raw.encode()).hexdigest())
        self.assertAlmostEqual(report["roof_velocity_pressure_pa"], 1930.95)
        windward, suction, leeward, _ = report["wall_strip_loads"]
        self.assertEqual(windward["external_pressure_reference_height_m"], 10)
        self.assertEqual(leeward["external_pressure_reference_height_m"], 30)
        self.assertEqual(windward["load_case"], leeward["load_case"])
        self.assertAlmostEqual(windward["net_pressure_pa"], 590.34965)
        self.assertAlmostEqual(suction["net_pressure_pa"], 1181.22035)
        self.assertAlmostEqual(leeward["net_pressure_pa"], -992.9910375)
        self.assertIn(b"negative_internal,12", wind_design_csv(report, wall_loads=True))
        self.assertIn("3-second gust", render_design(ASCE, raw, "csrf", report))

    def test_basis_and_method_mismatches_fail(self):
        config = tomllib.loads(design_template(ASCE))
        wrong = deepcopy(config)
        wrong["wind_speed_basis"] = KDS
        with self.assertRaisesRegex(ValueError, "wind speed basis"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["levels"][1]["height_m"] = 11
        with self.assertRaisesRegex(ValueError, "velocity pressure level at 10"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["factors"]["importance_speed_factor"] = 1.1
        with self.assertRaisesRegex(ValueError, "unsupported factors"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["wall_case"]["enclosure"] = "partially_enclosed"
        with self.assertRaisesRegex(ValueError, "enclosed building"):
            calculate_wind_design(wrong)

    def test_kds_low_rise_cladding_uses_distinct_roof_pressure_and_log_area_curves(self):
        config = tomllib.loads(design_template(KDS, cladding=True))
        config["cladding_case"]["topographic_speed_factor"] = 1.08
        report = calculate_wind_design(config)
        cladding = report["wall_cladding"]
        self.assertEqual(report["factors"]["terrain"], "B")
        self.assertEqual(cladding["factors"]["terrain"], "C")
        self.assertEqual(cladding["factors"]["directionality_speed_factor"], 1.0)
        qh = 0.6125 * (36 * 0.71 * 12**0.15 * 1.08)**2
        self.assertAlmostEqual(cladding["roof_velocity_pressure_pa"], qh)
        self.assertAlmostEqual(cladding["edge_width_m"], 2.2)
        field, corner, fixing = cladding["components"]
        self.assertEqual([row["zone"] for row in (field, corner, fixing)], ["4", "5", "5"])
        self.assertAlmostEqual(field["external_positive"], 2 - 0.6 * log(4) / log(50))
        self.assertAlmostEqual(corner["external_negative"], -2.8 + 1.2 * log(4) / log(50))
        self.assertEqual(fixing["external_negative"], -2.8)
        self.assertEqual(fixing["loaded_area_m2"], 0.75)
        self.assertEqual(len(fixing["coefficient_cases"]), 4)
        self.assertAlmostEqual(fixing["envelope"]["outward"]["signed_force_n"], -2.8 * qh * 0.75)

    def test_kds_high_rise_applies_height_factor_to_positive_exterior_only(self):
        config = tomllib.loads(design_template(KDS, cladding=True))
        config["mean_roof_height_m"] = config["levels"][0]["height_m"] = 30
        config["factors"]["terrain"] = "C"
        config["cladding_case"]["internal_pressure"] = "one_wall_leaky"
        config["cladding"][0].update(effective_area_m2=50, height_m=1)
        config["cladding"][1].update(effective_area_m2=2, height_m=30, corner_distance_m=2.2)
        cladding = calculate_wind_design(config)["wall_cladding"]
        self.assertEqual(cladding["method"], "kds_at_least_20_m")
        self.assertEqual((cladding["internal_positive"], cladding["internal_negative"]), (1.4, -0.8))
        field, corner, _ = cladding["components"]
        self.assertAlmostEqual(field["positive_external_height_factor"], 0.7192230933248643)
        self.assertAlmostEqual(corner["positive_external_height_factor"], 0.9352484478226214)
        self.assertEqual((field["external_positive"], field["external_negative"]), (1.2, -1.4))
        self.assertEqual((corner["zone"], corner["external_positive"], corner["external_negative"]), ("5", 1.8, -3.6))
        qh = cladding["roof_velocity_pressure_pa"]
        self.assertAlmostEqual(corner["envelope"]["outward"]["net_pressure_pa"], -5 * qh)
        self.assertAlmostEqual(corner["envelope"]["inward"]["net_pressure_pa"], (1.8 * 0.8**0.3 + 0.8) * qh)
        config["mean_roof_height_m"] = config["levels"][0]["height_m"] = config["cladding"][1]["height_m"] = 20
        config["factors"]["terrain"] = "A"
        exact_boundary = calculate_wind_design(config)["wall_cladding"]
        self.assertEqual(exact_boundary["method"], "kds_at_least_20_m")
        self.assertEqual(exact_boundary["components"][1]["positive_external_height_factor"], 1.0)

    def test_asce_cladding_signed_envelopes_minimum_and_loaded_area(self):
        config = tomllib.loads(design_template(ASCE, cladding=True))
        config["factors"]["directionality_factor"] = 1
        report = calculate_wind_design(config)
        cladding = report["wall_cladding"]
        self.assertEqual(cladding["factors"]["directionality_factor"], 0.85)
        self.assertAlmostEqual(cladding["roof_velocity_pressure_pa"], 826.22592)
        field, corner = cladding["components"]
        self.assertAlmostEqual(field["envelope"]["inward"]["net_pressure_pa"], 709.31495232)
        self.assertEqual(field["envelope"]["inward"]["design_pressure_pa"], 770)
        self.assertAlmostEqual(corner["envelope"]["outward"]["design_pressure_pa"], -934.04840256)
        self.assertAlmostEqual(corner["envelope"]["outward"]["signed_force_n"], -4203.21781152)
        self.assertEqual(corner["envelope"]["outward"]["internal_case"], "positive")
        rows = list(csv.DictReader(StringIO(wind_design_csv(report, cladding_loads=True).decode())))
        self.assertEqual(len(rows), 4)
        self.assertEqual((rows[0]["direction"], rows[0]["governing"]), ("inward", "minimum_pressure"))
        self.assertEqual((rows[3]["direction"], rows[3]["zone"]), ("outward", "5"))
        for edition, minimum in ((ASCE, 770), (KDS, 675)):
            minimum_case = tomllib.loads(design_template(edition, cladding=True))
            minimum_case["basic_speed_m_s"] = 5
            envelope = calculate_wind_design(minimum_case)["wall_cladding"]["components"][0]["envelope"]
            self.assertEqual(envelope["inward"]["design_pressure_pa"], minimum)
            self.assertEqual(envelope["outward"]["design_pressure_pa"], -minimum)

    def test_cladding_rejects_mismatched_scope_and_validates_sources(self):
        config = tomllib.loads(design_template(ASCE, cladding=True))
        for field, value, message in (
            ("least_horizontal_dimension_m", 10, "mean roof height"),
            ("scope_confirmed", False, "scope_confirmed"),
            ("directionality_factor", 0, "directionality_factor"),
        ):
            wrong = deepcopy(config)
            wrong["cladding_case"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["mean_roof_height_m"] = wrong["levels"][0]["height_m"] = 18.31
        with self.assertRaisesRegex(ValueError, "mean roof height"):
            calculate_wind_design(wrong)
        wrong = deepcopy(config)
        wrong["cladding"][0]["external_coefficient_source"] = ""
        with self.assertRaisesRegex(ValueError, "external_coefficient_source"):
            calculate_wind_design(wrong)
        config["cladding"][0].update(id="=panel", external_coefficient_source="@citation")
        report = calculate_wind_design(config)
        export = wind_design_csv(report, cladding_loads=True)
        self.assertIn(b"'=panel", export)
        self.assertIn(b"'@citation", export)
        with self.assertRaisesRegex(ValueError, "no wall strips"):
            wind_design_csv(report, wall_loads=True)
