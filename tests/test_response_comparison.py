import copy
import json
import unittest

from windforma.response_comparison import compare_records, demand_change, read_record, signed_peak
from windforma.workspace_example import TOWER
from windforma.workspace_response import plot_indices


RAW = (TOWER / "building-response.json").read_bytes()


class ComparisonTests(unittest.TestCase):
    def test_unchanged_result_and_signed_peaks(self):
        result = compare_records(RAW, RAW)
        self.assertTrue(result["comparable"])
        row = result["axes"]["x"]["stories"][-1]
        self.assertEqual(row["peak_drift_ratio"]["magnitude_change_pct"], 0.)
        self.assertLess(row["peak_displacement_m"]["baseline"]["signed"], 0)
        self.assertAlmostEqual(row["peak_displacement_m"]["baseline"]["time_s"], .61)
        self.assertEqual(signed_peak([-2., 2.], [0., 1.]), {"signed": -2., "time_s": 0.})
        self.assertIsNone(demand_change(0., 1.))
        self.assertEqual(demand_change(-2., 1.), -50.)

    def test_node_layout_file_identity_review_and_loading_are_separate_gates(self):
        a = json.loads(RAW)
        for label, change in (
            ("Node schedule", lambda r: r["sha256"].update(schedule_csv="1" * 64)),
            ("Pressure surface", lambda r: r["sha256"].update(pressure_vtp="2" * 64)),
            ("Load ramp", lambda r: r["model"].update(ramp_s=.6)),
            ("Sample times", lambda r: r["time_s"].__setitem__(1, .004)),
            ("Attachment layout or applied nodal actions", lambda r: r["axes"]["y"]["stories"][0].update(force_n=1.)),
        ):
            b = copy.deepcopy(a)
            change(b)
            with self.subTest(label=label):
                result = compare_records(RAW, json.dumps(b).encode())
                self.assertIn(label, result["differences"])
                self.assertEqual(result["axes"], {})
                self.assertFalse(result["comparable"])
        a["axes"]["x"]["checks"]["static"] = False
        a["verified"] = False
        result = compare_records(json.dumps(a).encode(), RAW)
        self.assertEqual(result["unverified"], ["Baseline"])
        self.assertEqual(result["axes"], {})

    def test_invalid_record_and_graph_extrema(self):
        for invalid in (b"{}", b'{"schema_version": 1}', b"null"):
            with self.assertRaises(ValueError):
                read_record(invalid)
        bad = json.loads(RAW)
        bad["axes"]["y"]["stories"][0]["displacement_m"]["opensees"].pop()
        with self.assertRaisesRegex(ValueError, "attachment"):
            read_record(json.dumps(bad))
        values = [0.] * 64000
        values[24], values[25] = 3., -5.
        selected = plot_indices(values)
        self.assertTrue({0, 24, 25, 63999} <= set(selected))
        self.assertLessEqual(len(selected), 1222)
