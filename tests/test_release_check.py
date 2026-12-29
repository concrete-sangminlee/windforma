from pathlib import Path
import re
import runpy
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = runpy.run_path(str(ROOT / "scripts/check-release.py"))
problems, NEEDED = CHECK["problems"], CHECK["NEEDED"]


def run(name, conclusion="success", status="completed", number="1", started="2026-01-01T00:00:00Z"):
    return {"name": name, "status": status, "conclusion": conclusion, "started_at": started,
            "details_url": f"https://github.com/owner/project/actions/runs/{number}/job/2"}


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.runs = [run(name) for name in NEEDED] + [run("Publish engineering preview", "skipped"), run("Analyze python")]

    def test_a_tested_commit_with_a_new_version_may_be_published(self):
        self.assertEqual(problems(self.runs, "0.13.0", ["v0.12.0"], "9"), [])

    def test_an_existing_or_odd_version_is_refused(self):
        self.assertIn("exists already", problems(self.runs, "0.12.0", ["v0.12.0"], "9")[0])
        self.assertIn("not a release version", problems(self.runs, "0.13.0.dev1", [], "9")[0])

    def test_missing_running_failed_and_cancelled_checks_are_refused(self):
        self.assertEqual(problems(self.runs[1:], "0.13.0", [], "9"), [f"{NEEDED[0]} has not run for this commit"])
        for changed, message in ((run(NEEDED[0], None, "in_progress"), "is still running"), (run(NEEDED[0], "cancelled"), "ended with cancelled"),
                                 (run(NEEDED[0], "skipped"), "ended with skipped"), (run("Analyze python", "failure"), "ended with failure")):
            rows = [row for row in self.runs if row["name"] != changed["name"]] + [changed]
            with self.subTest(message):
                self.assertIn(message, " ".join(problems(rows, "0.13.0", [], "9")))

    def test_only_the_last_attempt_counts_and_the_release_run_itself_does_not(self):
        rows = [*self.runs, run(NEEDED[0], "failure", started="2025-12-31T00:00:00Z"), run("Publish engineering preview", None, "in_progress", "9")]
        self.assertEqual(problems(rows, "0.13.0", [], "9"), [])
        self.assertEqual(problems([*self.runs, run(NEEDED[0], "failure", started="2026-01-02T00:00:00Z")], "0.13.0", [], "9"),
                         [f"{NEEDED[0]} ended with failure"])

    def test_the_named_checks_are_the_jobs_of_the_test_workflow(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        names = set(re.findall(r"^    name: (.+)$", text, re.M))
        versions = re.search(r"python-version: \[(.+)\]", text).group(1).replace("'", "").split(", ")
        jobs = {name for name in names if "matrix" not in name} | {f"Python {version}" for version in versions}
        self.assertEqual(set(NEEDED), jobs)

    def test_the_button_publishes_only_from_main_and_after_the_check(self):
        text = (ROOT / ".github/workflows/distribution.yml").read_text(encoding="utf-8")
        condition = ("if: startsWith(github.ref, 'refs/tags/v') || (github.event_name == 'workflow_dispatch' && inputs.publish && "
                     "github.ref == 'refs/heads/main')")
        self.assertEqual(text.count(condition), 2)
        self.assertLess(text.index("python scripts/check-release.py"), text.index("gh release create"))
        self.assertIn("needs: [build, release]", text)


if __name__ == "__main__":
    unittest.main()
