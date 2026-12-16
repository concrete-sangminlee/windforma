from contextlib import redirect_stderr
from io import StringIO
import json
import os
import sys
import unittest
from unittest.mock import patch

from windforma import progress, workspace_time_history
from windforma.analysis_progress import GUST_STAGES, LIMIT, AnalysisProgress, ground_stages, spectrum_stages, suite_stages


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
        stream = StringIO()
        with patch.dict(os.environ, {progress.VARIABLE: "1"}), redirect_stderr(stream):
            with self.assertRaises(RuntimeError), progress.scope("record-2"):
                progress.report("transient", 1, 4)
                raise RuntimeError
            progress.report("statistics")
        self.assertEqual([json.loads(line.removeprefix(progress.PREFIX)) for line in stream.getvalue().splitlines()],
                         [{"stage": "record-2", "part": "transient", "done": 1, "total": 4}, {"stage": "statistics"}])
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
                         ["model", "scaling", "reference", "transient", "members", "spectrum", "report"])
        self.assertEqual({stage["state"] for stage in status["stages"]}, {"pending"})
        watch({"stage": "model"})
        watch({"stage": "unknown"})
        watch({"stage": ["model"]})
        watch({})
        watch({"stage": "transient", "done": 600, "total": 2400})
        status = runs.status(KEY)
        self.assertEqual([stage["state"] for stage in status["stages"]], ["done", "done", "done", "active", "pending", "pending", "pending"])
        self.assertEqual(status["message"], "Step through the earthquake record in OpenSees")
        self.assertEqual(status["count"], {"label": "Time step", "done": 600, "total": 2400})
        self.assertAlmostEqual(status["progress"], 0.85 * 0.25)
        self.assertIsNotNone(status["stages"][0]["seconds"])
        self.assertIsNone(status["stages"][1]["seconds"])
        watch({"stage": "transient", "done": 9, "total": 3})
        self.assertNotIn("count", runs.status(KEY))
        watch({"stage": "members"})
        status = runs.status(KEY)
        self.assertAlmostEqual(status["progress"], 0.85)
        self.assertNotIn("count", status)
        self.assertIn("every column and beam", status["message"])
        watch({"stage": "spectrum"})
        self.assertAlmostEqual(runs.status(KEY)["progress"], 0.85 + 0.15 / 3)
        watch({"stage": "report"})
        self.assertAlmostEqual(runs.status(KEY)["progress"], 0.85 + 0.15 * 2 / 3)
        runs.finish(KEY, True)
        self.assertEqual(runs.status(KEY)["state"], "finished")
        runs.watch(KEY, GUST_STAGES)
        runs.finish(KEY, False)
        self.assertEqual(runs.status(KEY), {"state": "idle"})
        self.assertNotIn("scaling", [key for key, _ in ground_stages(False)])
        self.assertEqual([key for key, _ in ground_stages(True, True)][:5], ["model", "gravity", "scaling", "reference", "transient"])
        self.assertNotIn("gravity", [key for key, _ in ground_stages(True)])
        self.assertEqual([key for key, _ in GUST_STAGES], ["transfer", "model", "reference", "transient", "report"])

    def test_response_spectrum_run_lists_its_stages_and_finishes(self):
        self.assertEqual([key for key, _ in spectrum_stages()], ["model", "modes", "verification", "members", "torsion", "report"])
        self.assertEqual([key for key, _ in spectrum_stages(True)],
                         ["model", "gravity", "modes", "verification", "members", "torsion", "report"])
        self.assertEqual([key for key, _ in spectrum_stages(False, True)],
                         ["model", "modes", "verification", "members", "torsion", "loads", "report"])
        runs = AnalysisProgress()
        watch = runs.watch(KEY, spectrum_stages(True))
        for stage in ("model", "gravity", "modes"):
            watch({"stage": stage})
        status = runs.status(KEY)
        self.assertEqual([stage["state"] for stage in status["stages"]],
                         ["done", "done", "active", "pending", "pending", "pending", "pending"])
        self.assertIn("design spectrum", status["message"])
        runs.finish(KEY, True)
        status = runs.status(KEY)
        self.assertEqual((status["state"], status["message"]), ("finished", "The analysis is ready"))

    def test_suite_progress_counts_finished_records_and_the_part_inside_the_current_one(self):
        runs = AnalysisProgress()
        parts = ground_stages(False)
        stages = suite_stages(["First", "Second <b>", "Third", "Fourth"])
        self.assertEqual([key for key, _ in stages], ["record-1", "record-2", "record-3", "record-4", "statistics", "torsion", "report"])
        self.assertEqual(stages[1][1], "Record 2 of 4 · Second <b>")
        self.assertEqual([key for key, _ in suite_stages(["First", "Second"], True)],
                         ["record-1", "record-2", "statistics", "torsion", "loads", "report"])
        watch = runs.watch(KEY, stages, parts)
        self.assertIsNone(runs.status(KEY)["progress"])
        watch({"stage": "record-1", "part": "model"})
        status = runs.status(KEY)
        self.assertEqual((status["progress"], status["message"], status["remaining_s"]), (0.0, "Check the frame and its vibration modes", None))
        watch({"stage": "record-2", "part": "transient", "done": 500, "total": 1000})
        status = runs.status(KEY)
        self.assertAlmostEqual(status["progress"], (1 + 0.85 * 0.5) / 4, delta=1e-4)
        self.assertEqual(status["message"], "Step through the earthquake record in OpenSees")
        self.assertEqual(status["count"], {"label": "Time step", "done": 500, "total": 1000})
        self.assertEqual([stage["state"] for stage in status["stages"]], ["done", "active", "pending", "pending", "pending", "pending", "pending"])
        self.assertGreater(status["remaining_s"], 0)
        self.assertAlmostEqual(status["remaining_s"], status["elapsed_s"] * (1 - status["progress"]) / status["progress"], delta=1e-6)
        watch({"stage": "record-3", "part": "unknown"})
        status = runs.status(KEY)
        self.assertEqual((status["progress"], status["message"]), (0.5, "Record 3 of 4 · Third"))
        self.assertNotIn("count", status)
        watch({"stage": "record-4", "part": "report"})
        self.assertAlmostEqual(runs.status(KEY)["progress"], (3 + 0.85 + 0.15 * 2 / 3) / 4, delta=1e-4)
        watch({"stage": "statistics"})
        status = runs.status(KEY)
        self.assertEqual((status["progress"], status["message"]), (1.0, "Take the mean and the largest response of the suite"))
        self.assertIsNone(status["remaining_s"])
        runs.finish(KEY, True)
        self.assertEqual(runs.status(KEY)["state"], "finished")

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
        with self.assertRaises(TimeoutError):
            workspace_time_history.follow_analysis([sys.executable, "-c", "import time; time.sleep(30)"], None, 0.3)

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
