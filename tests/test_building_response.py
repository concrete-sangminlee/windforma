import csv
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from math import pi, sqrt
import unittest

from windforma.building_response import cantilever_reference, read_model, response_csv, verify_response
from windforma.workspace_example import EXAMPLE_SCHEDULE, TOWER
from windforma.workspace_response import response_view


MODEL = (TOWER / "response-model.json").read_bytes()
LOADS = (TOWER / "story-loads.csv").read_bytes()
SCHEDULE = EXAMPLE_SCHEDULE.read_bytes()
RECORD = json.loads((TOWER / "building-response.json").read_bytes())
HAS_OPENSEES = find_spec("openseespy") is not None and find_spec("numpy") is not None


class ResponseRecordTests(unittest.TestCase):
    def test_traceable_input_hashes_and_saved_limits(self):
        for k, name in (("structural_csv", "story-loads.csv"), ("schedule_csv", EXAMPLE_SCHEDULE.name),
                        ("pressure_vtp", "building.vtp"), ("pressure_table", "building_pressure.csv"),
                        ("case_inputs", "inputs.json"), ("model", "response-model.json"), ("source_summary", "stl-summary.json")):
            self.assertEqual(RECORD["sha256"][k], sha256((TOWER / name).read_bytes()).hexdigest())
        self.assertTrue(RECORD["verified"])
        self.assertEqual(RECORD["load_case"], "tower-045")
        self.assertTrue(all(RECORD["pressure_transfer_checks"].values()))

    def test_csv_tracks_node_spacing_and_identical_load_factors(self):
        rows = list(csv.DictReader(StringIO(response_csv(RECORD))))
        times = RECORD["time_s"]
        self.assertEqual(len(rows), 2 * 4 * len(times))
        selected = {row["story_id"]: row for row in rows if row["axis"] == "y" and float(row["time_s"]) == 0.25}
        self.assertEqual(len(selected), 4)
        self.assertEqual({r["load_factor"] for r in selected.values()}, {"0.5"})
        roof, upper = selected["roof"], selected["upper"]
        self.assertAlmostEqual(float(roof["opensees_drift_ratio"]),
            (float(roof["opensees_displacement_m"]) - float(upper["opensees_displacement_m"])) / 13)
        self.assertEqual(float(rows[-1]["load_factor"]), 1.)

    def test_model_and_view_validation(self):
        model = json.loads(MODEL)
        ids = list(model["mass_kg_by_story"])
        for key, value in (("mass_kg_by_story", {}), ("inertia_about_y_m4", float("nan")),
                           ("first_mode_damping_ratio", 1), ("coarse_steps", True), ("ramp_s", 8)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                read_model(json.dumps({**model, key: value}), ids)
        self.assertIn("Lateral displacement · middle · Y", response_view(RECORD, "axis=y&story=middle&quantity=displacement"))
        for query in ("story=missing", "axis=x&axis=y", "quantity=stress"):
            with self.assertRaises(ValueError):
                response_view(RECORD, query)


@unittest.skipUnless(find_spec("numpy"), "requires numpy")
class CantileverTheoryTests(unittest.TestCase):
    def test_tip_mass_closed_form_with_force_and_couple(self):
        import numpy as np
        h, m, ei, f, moment = 12., 600., 5e7, 20., -4.
        w = sqrt(3 * ei / (m * h**3))
        ramp = pi / w
        times = np.array([0., ramp/2, ramp, 2*ramp])
        omega, static, trace = cantilever_reference(np.array([h]), np.array([m]), ei,
            np.array([f]), np.array([moment]), 0., ramp, times)
        d = f * h**3 / (3*ei) + moment * h*h / (2*ei)
        self.assertAlmostEqual(omega[0], w)
        self.assertAlmostEqual(static[0], d)
        np.testing.assert_allclose(trace[:, 0], [0, d*(.5-1/pi), d, d], atol=1e-12)


@unittest.skipUnless(HAS_OPENSEES, "requires the optional structural extra")
class OpenSeesResponseTests(unittest.TestCase):
    def test_entire_record_and_time_step_refinement(self):
        result = verify_response(TOWER, LOADS, SCHEDULE, MODEL)
        self.assertTrue(result["verified"])
        self.assertEqual(RECORD["sha256"], result["sha256"])
        self.assertEqual(result["time_s"], RECORD["time_s"])
        import numpy as np
        for axis, hz in (("x", 1.4127291581), ("y", 1.2234593395)):
            data = result["axes"][axis]
            self.assertAlmostEqual(data["frequencies_hz"]["opensees"][0], hz, places=7)
            np.testing.assert_allclose(data["frequencies_hz"]["analytical"], data["frequencies_hz"]["opensees"], rtol=1e-6)
            for m in ("displacement_m", "drift_ratio"):
                coarse, fine = (data["time_step_comparison"][k][m]["max_absolute_error"] for k in ("coarse", "fine"))
                self.assertLess(fine, 0.4 * coarse)
            for story, ref in zip(data["stories"], RECORD["axes"][axis]["stories"], strict=True):
                np.testing.assert_allclose(story["displacement_m"]["opensees"], ref["displacement_m"]["opensees"], atol=1e-10)
                self.assertAlmostEqual(story["peak_drift_ratio"]["opensees"], ref["peak_drift_ratio"]["opensees"], places=10)

    def test_changed_simultaneous_load_is_rejected_before_response(self):
        altered = LOADS.replace(b"-36780.401582427745", b"-3678.401582427745")
        with self.assertRaisesRegex(ValueError, "verified pressure transfer"):
            verify_response(TOWER, altered, SCHEDULE, MODEL)
