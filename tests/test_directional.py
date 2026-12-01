import json
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.directional import STUDY_FILE, prepare_directions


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
