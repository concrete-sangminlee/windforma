from base64 import b64decode
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from urllib.parse import urlencode

from windforma.comparison_report import comparison_report
from windforma.response_comparison import read_comparison
from windforma.workspace import WorkspaceHandler
from windforma.workspace_example import TOWER
from windforma.workspace_project_response import RECORD, STORE


BASE = (TOWER / "building-response.json").read_bytes()


class Downloads(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = {}

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "a" and "download" in attr:
            prefix, data = attr["href"].split(",", 1)
            if prefix != "data:application/json;base64":
                raise ValueError("Expected an embedded JSON download")
            self.files[attr["download"]] = b64decode(data, validate=True)


class ComparisonReportTests(unittest.TestCase):
    def test_original_bytes_and_both_axes_survive_nondefault_selection(self):
        raw = (BASE, BASE + b"\n")
        result, records = read_comparison(*raw)
        options = {"axis": "x", "story": "middle", "quantity": "drift"}
        html = comparison_report(result, records, raw, options)
        self.assertIn("Node-to-node drift · middle · X", html)
        self.assertIn("Global X results", html)
        self.assertIn("Global Y results", html)
        self.assertEqual(html.count("<caption>Signed displacement peaks</caption>"), 2)
        files = Downloads()
        files.feed(html)
        self.assertEqual(files.files, {"baseline.json": raw[0], "candidate.json": raw[1],
                                      "comparison.json": (json.dumps(result, indent=2) + "\n").encode()})
        self.assertIn(sha256(raw[1]).hexdigest(), html)
        with self.assertRaisesRegex(ValueError, "attachment"):
            comparison_report(result, records, raw, {"story": "absent"})

    def test_cli_returns_review_with_sources_and_no_quantitative_results(self):
        candidate = json.loads(BASE)
        candidate["model"]["ramp_s"] = .6
        candidate["axes"]["x"]["checks"]["static"] = False
        candidate["verified"] = False
        with TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.json"
            path.write_text(json.dumps(candidate), encoding="utf-8")
            args = [sys.executable, "-m", "windforma", "compare-building-responses", TOWER / "building-response.json", path]
            review = subprocess.run([*args, "--format", "html", "--drift-limit-pct", "0.04"], capture_output=True)
            self.assertEqual(review.returncode, 2, review.stderr)
            self.assertIn(b"Comparison requires review", review.stdout)
            self.assertIn(b"Resolve the comparison review before evaluating drift", review.stdout)
            self.assertNotIn(b"of limit</small>", review.stdout)
            self.assertIn(b"Load ramp", review.stdout)
            self.assertIn(b"Candidate requires verification review", review.stdout)
            self.assertNotIn(b"<svg", review.stdout)
            self.assertNotIn(b"Global X results", review.stdout)
            self.assertIn(b'SHA-256 fingerprints', review.stdout)
            invalid = subprocess.run([*args, "--story", "middle"], capture_output=True)
            self.assertEqual(invalid.returncode, 1)
            self.assertIn(b"--format html", invalid.stderr)

    def test_workspace_export_preserves_stale_warning_and_rejects_invalid_controls(self):
        with TemporaryDirectory() as folder:
            case = Path(folder)
            key = sha256(BASE).hexdigest()
            saved = case / STORE / key
            saved.mkdir(parents=True)
            (saved / RECORD).write_bytes(BASE)
            (case / "stl-summary.json").write_bytes(b"{}")
            handler = Mock()
            handler.stored_case_folder.return_value = case
            query = {"name": "project", "baseline": key, "candidate": key, "file": "html"}
            WorkspaceHandler.compare_project_responses(handler, urlencode(query))
            self.assertIn(b"differed from a saved source at export", handler.send_content.call_args.args[0])
            self.assertEqual(handler.send_content.call_args.kwargs["attachment"], "response-comparison.html")
            for params in ({"quantity": "bad"}, {"axis": "z"}, {"story": "missing"}, {"drift_limit_pct": "NaN"}, {"file": "json", "axis": "x"}, {"other": "1"}):
                with self.subTest(params=params):
                    handler.reset_mock()
                    WorkspaceHandler.compare_project_responses(handler, urlencode({**query, **params}))
                    self.assertEqual(handler.send_error.call_args.args[0], 400)
                    handler.send_content.assert_not_called()
