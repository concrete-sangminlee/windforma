"""Refuse to publish a version that exists already or whose commit has not passed every check."""

import json
import os
import re
import subprocess
import sys


NEEDED = ("Python 3.11", "Python 3.12", "Python 3.13", "Python 3.14", "OpenFOAM integration", "OpenFOAM browser workflow",
          "OpenFOAM imported geometry", "OpenFOAM surrounded geometry and case replay", "OpenFOAM empty-domain ABL")
PASSED = ("success", "skipped", "neutral")


def problems(runs: list, version: str, tags: list, own_run: str) -> list:
    found = []
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        found.append(f"{version!r} is not a release version")
    if f"v{version}" in tags:
        found.append(f"v{version} exists already: raise the version in pyproject.toml first")
    others = [run for run in runs if f"/actions/runs/{own_run}/" not in (run.get("details_url") or "")]
    latest = {}
    for run in sorted(others, key=lambda run: run.get("started_at") or ""):
        latest[run["name"]] = run
    for name in NEEDED:
        if name not in latest:
            found.append(f"{name} has not run for this commit")
    for name, run in sorted(latest.items()):
        if run["status"] != "completed":
            found.append(f"{name} is still running")
        elif run["conclusion"] not in (("success",) if name in NEEDED else PASSED):
            found.append(f"{name} ended with {run['conclusion']}")
    return found


def pages(path: str, key: str | None = None) -> list:
    text = subprocess.check_output(["gh", "api", "--paginate", "--slurp", path], text=True)
    return [row for page in json.loads(text) for row in (page[key] if key else page)]


def main() -> int:
    version, repository = sys.argv[1], os.environ["GITHUB_REPOSITORY"]
    runs = pages(f"repos/{repository}/commits/{os.environ['GITHUB_SHA']}/check-runs?per_page=100", "check_runs")
    tags = [row["name"] for row in pages(f"repos/{repository}/tags?per_page=100")]
    found = problems(runs, version, tags, os.environ["GITHUB_RUN_ID"])
    for line in found:
        print(f"::error::{line}")
    print("Not published." if found else f"v{version} may be published: every check of {os.environ['GITHUB_SHA'][:7]} has passed.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
