import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from windforma.config import Job
from windforma.directional import STUDY_FILE, prepare_directions, run_directions, study_cases


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/box.toml"


class DirectionalTest(unittest.TestCase):
    def test_prepares_independent_cases_with_relative_manifest(self):
        job = Job.read(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "study"
            with self.assertRaisesRegex(ValueError, "unique"):
                prepare_directions(job, directory, [270, 270])
            self.assertFalse(directory.exists())

            result = prepare_directions(job, directory, [270, 45.5])
            self.assertEqual(Job.read_case(directory / "case-002").wind.from_deg, 45.5)
            self.assertEqual(result, json.loads((directory / STUDY_FILE).read_text()))
            self.assertNotEqual(result["cases"][0]["mesh_cells"], result["cases"][1]["mesh_cells"])
            self.assertEqual(job.wind.from_deg, 270)
            with self.assertRaises(FileExistsError):
                prepare_directions(job, directory, [90])


    def test_runner_reuses_completed_cases_and_rejects_parallel_writers(self):
        with tempfile.TemporaryDirectory() as tmp:
            study = Path(tmp) / "study"
            prepare_directions(Job.read(EXAMPLE), study, [270, 90])

            def write_report(job, directory, count):
                (directory / "summary.json").write_text("{}")
                return {"direction": job.wind.from_deg, "cells": count}

            with (patch("windforma.directional.run_openfoam") as solver,
                  patch("windforma.directional.summarize", side_effect=write_report)):
                first = run_directions(study, "test-launcher")
                self.assertEqual(first, run_directions(study, "test-launcher"))
                self.assertEqual(solver.call_count, 2)
                lock = study / ".windforma-run-lock"
                lock.mkdir()
                with self.assertRaisesRegex(ValueError, "another runner"):
                    run_directions(study, "test-launcher")

            path = study / STUDY_FILE
            manifest = json.loads(path.read_text())
            manifest["cases"][0]["directory"] = "../escape"
            path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "directional case path"):
                study_cases(study)
