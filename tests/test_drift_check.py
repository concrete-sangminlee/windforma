import copy
import json
from math import nextafter
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from windforma.drift_check import DriftLimitError, with_drift_check
from windforma.response_comparison import read_comparison
from windforma.workspace_drift import utilization
from windforma.workspace_example import TOWER


RAW = (TOWER / "building-response.json").read_bytes()


class DriftCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result, cls.records = read_comparison(RAW, RAW)

    def test_independent_history_envelope_and_project_limit(self):
        self.assertIs(with_drift_check(self.result, None), self.result)
        check = with_drift_check(self.result, "0.04")["drift_check"]
        self.assertNotIn("drift_check", self.result)
        self.assertEqual(len(check["intervals"]), 8)
        for row in check["intervals"]:
            stories = self.records[0]["axes"][row["axis"]]["stories"]
            i = next(i for i, story in enumerate(stories) if story["id"] == row["attachment"])
            upper = stories[i]["displacement_m"]["opensees"]
            lower = stories[i - 1]["displacement_m"]["opensees"] if i else [0.0] * len(upper)
            spacing = row["upper_z_m"] - row["lower_z_m"]
            series = [(u - l) / spacing * 100 for u, l in zip(upper, lower, strict=True)]
            j = max(range(len(series)), key=lambda n: abs(series[n]))
            peak = row["baseline"]
            self.assertEqual(peak, row["candidate"])
            self.assertEqual(peak["signed_peak_pct"], series[j])
            self.assertEqual(peak["time_s"], self.records[0]["time_s"][j])
            self.assertAlmostEqual(peak["utilization_pct"], abs(series[j]) / .04 * 100)
        summary = check["models"]["baseline"]
        self.assertEqual(summary["exceeded_count"], 1)
        governing = check["intervals"][summary["governing_index"]]
        self.assertEqual((governing["axis"], governing["attachment"]), ("y", "roof"))
        self.assertAlmostEqual(governing["baseline"]["utilization_pct"], 112.15962, places=5)

    def test_boundary_rounding_independent_models_and_ties(self):
        data = copy.deepcopy(self.result)
        peak = data["axes"]["y"]["stories"][-1]["peak_drift_ratio"]
        peak["candidate"]["signed"] = 0
        limit = abs(peak["baseline"]["signed"]) * 100
        for threshold, expected, display in ((limit, "at_limit", "100.00%"), (nextafter(limit, 0), "exceeds", ">100%"),
                                             (nextafter(limit, 1), "within", "<100%")):
            c = with_drift_check(data, threshold)["drift_check"]
            v = c["intervals"][c["models"]["baseline"]["governing_index"]]["baseline"]
            self.assertEqual((v["status"], utilization(v)), (expected, display))
            self.assertEqual(c["intervals"][c["models"]["candidate"]["governing_index"]]["attachment"], "upper")
        for axis in data["axes"].values():
            for row in axis["stories"]:
                row["peak_drift_ratio"]["baseline"]["signed"] = 0
        c = with_drift_check(data, limit)["drift_check"]
        self.assertEqual(c["models"]["baseline"], {"governing_index": 0, "tied_count": 8, "exceeded_count": 0})
        self.assertEqual(c["intervals"][0]["baseline"]["utilization_pct"], 0)

    def test_invalid_and_review_limits(self):
        for value in ("", "x", 0, -2, float("nan"), float("inf"), False, 1e-315):
            with self.subTest(value=value), self.assertRaises(DriftLimitError):
                with_drift_check(self.result, value)
        check = with_drift_check({**self.result, "comparable": False, "axes": {}}, .04)["drift_check"]
        self.assertEqual(check, {"status": "not_evaluated", "limit_pct": .04, "models": {}, "intervals": []})

    def test_cli_gates_only_candidate_and_retains_output(self):
        with TemporaryDirectory() as folder:
            source = TOWER / "building-response.json"
            changed = json.loads(RAW)
            for axis in changed["axes"].values():
                for story in axis["stories"]:
                    story["displacement_m"]["opensees"] = [u / 2 for u in story["displacement_m"]["opensees"]]
            variant = Path(folder) / "record.json"
            variant.write_text(json.dumps(changed))
            args = [sys.executable, "-m", "windforma", "compare-building-responses"]
            for a, b, code in ((source, variant, 0), (variant, source, 2)):
                cmd = [*args, a, b, "--drift-limit-pct", ".04"]
                output = subprocess.check_output(cmd)
                gated = subprocess.run([*cmd, "--require-candidate-within-limit"], capture_output=True)
                self.assertEqual(gated.returncode, code, gated.stderr)
                self.assertEqual(gated.stdout, output)
            missing = subprocess.run([*args, source, source, "--require-candidate-within-limit"], capture_output=True)
            self.assertEqual(missing.returncode, 1)
            self.assertIn(b"requires --drift-limit-pct", missing.stderr)
