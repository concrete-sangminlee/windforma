from contextlib import redirect_stderr
from io import StringIO
import json
import os
import sys
import unittest
from unittest.mock import patch

from windforma import progress, workspace_time_history
from windforma.analysis_progress import GUST_STAGES, LIMIT, AnalysisProgress, ground_stages


KEY = "0123456789abcdef0123456789abcdef"
SCRIPT = """
import sys
print('windforma-progress {"stage": "model"}', file=sys.stderr, flush=True)
print('windforma-progress not json', file=sys.stderr, flush=True)
print('windforma-progress ["list"]', file=sys.stderr, flush=True)
print('windforma-progress {"stage": "transient", "done": 5, "total": 10}', file=sys.stderr, flush=True)
print('Process 0 Terminating', file=sys.stderr, flush=True)
sys.stdout.write('{"ok": true}')
sys.exit(2)
"""


class ReporterTests(unittest.TestCase):
    def test_reports_only_when_the_caller_asks(self):
        stream = StringIO()
        with patch.dict(os.environ, {}, clear=False), redirect_stderr(stream):
            os.environ.pop(progress.VARIABLE, None)
            progress.report("model")
            self.assertEqual(stream.getvalue(), "")
            os.environ[progress.VARIABLE] = "1"
            progress.report("model")
            progress.report("transient", 3, 12)
        lines = stream.getvalue().splitlines()
        self.assertTrue(all(line.startswith(progress.PREFIX) for line in lines))
        self.assertEqual([json.loads(line.removeprefix(progress.PREFIX)) for line in lines],
                         [{"stage": "model"}, {"stage": "transient", "done": 3, "total": 12}])
        self.assertEqual((progress.stride(10), progress.stride(2400), progress.stride(0)), (1, 12, 1))


class AnalysisProgressTests(unittest.TestCase):
    def test_follows_stages_time_steps_and_the_outcome(self):
        runs = AnalysisProgress()
        self.assertIsNone(runs.watch("not-a-key", GUST_STAGES))
        self.assertIsNone(runs.watch(KEY.upper(), GUST_STAGES))
        self.assertEqual(runs.status(KEY), {"state": "idle"})
        watch = runs.watch(KEY, ground_stages(True))
        status = runs.status(KEY)
        self.assertEqual((status["state"], status["message"], status["progress"]), ("running", "Starting OpenSees", None))
        self.assertEqual([stage["key"] for stage in status["stages"]],
                         ["model", "scaling", "transient", "newmark", "exact", "spectrum", "report"])
        self.assertEqual({stage["state"] for stage in status["stages"]}, {"pending"})
        watch({"stage": "model"})
        watch({"stage": "unknown"})
        watch({"stage": ["model"]})
        watch({})
        watch({"stage": "transient", "done": 600, "total": 2400})
        status = runs.status(KEY)
        self.assertEqual([stage["state"] for stage in status["stages"]], ["done", "done", "active"] + ["pending"] * 4)
        self.assertEqual(status["message"], "Step through the earthquake record in OpenSees")
        self.assertEqual(status["count"], {"label": "Time step", "done": 600, "total": 2400})
        self.assertAlmostEqual(status["progress"], 0.85 * 0.25)
        self.assertIsNotNone(status["stages"][0]["seconds"])
        self.assertIsNone(status["stages"][1]["seconds"])
        watch({"stage": "transient", "done": 9, "total": 3})
        self.assertNotIn("count", runs.status(KEY))
        watch({"stage": "spectrum"})
        status = runs.status(KEY)
        self.assertAlmostEqual(status["progress"], 0.85 + 0.15 * 2 / 4)
        self.assertNotIn("count", status)
        runs.finish(KEY, True)
        self.assertEqual(runs.status(KEY)["state"], "finished")
        runs.watch(KEY, GUST_STAGES)
        runs.finish(KEY, False)
        self.assertEqual(runs.status(KEY), {"state": "idle"})
        self.assertNotIn("scaling", [key for key, _ in ground_stages(False)])
        self.assertEqual([key for key, _ in ground_stages(True, True)][:4], ["model", "gravity", "scaling", "transient"])
        self.assertNotIn("gravity", [key for key, _ in ground_stages(True)])

    def test_keeps_a_bounded_number_of_runs(self):
        runs = AnalysisProgress()
        keys = [f"{index:032x}" for index in range(LIMIT + 2)]
        for key in keys:
            runs.watch(key, GUST_STAGES)
        self.assertEqual([runs.status(key)["state"] for key in keys], ["idle", "idle"] + ["running"] * LIMIT)


class FollowTests(unittest.TestCase):
    def test_passes_progress_lines_to_the_watcher_and_keeps_other_messages(self):
        seen = []
        code, output, messages = workspace_time_history.follow_analysis([sys.executable, "-c", SCRIPT], seen.append)
        self.assertEqual((code, output), (2, b'{"ok": true}'))
        self.assertEqual(seen, [{"stage": "model"}, {"stage": "transient", "done": 5, "total": 10}])
        self.assertEqual(messages, ["Process 0 Terminating"])
        code, _, messages = workspace_time_history.follow_analysis([sys.executable, "-c", SCRIPT], None)
        self.assertEqual((code, len(messages)), (2, 5))

    def test_stops_an_analysis_that_runs_past_the_time_limit(self):
        with patch.object(workspace_time_history, "TIME_LIMIT_S", 0.3), self.assertRaises(TimeoutError):
            workspace_time_history.follow_analysis([sys.executable, "-c", "import time; time.sleep(30)"], None)

    def test_watched_runs_report_their_outcome(self):
        with patch.object(workspace_time_history, "PROGRESS", AnalysisProgress()) as runs:
            self.assertEqual(workspace_time_history.watched(KEY, GUST_STAGES, lambda watch: watch({"stage": "model"}) or "stored"), "stored")
            self.assertEqual(runs.status(KEY)["state"], "finished")

            def fail(watch):
                raise ValueError("stopped")

            with self.assertRaises(ValueError):
                workspace_time_history.watched(KEY, GUST_STAGES, fail)
            self.assertEqual(runs.status(KEY), {"state": "idle"})
            self.assertEqual(workspace_time_history.watched("", GUST_STAGES, lambda watch: watch), None)


if __name__ == "__main__":
    unittest.main()
