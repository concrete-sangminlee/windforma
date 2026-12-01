from pathlib import Path
import unittest
from unittest.mock import patch

from windforma.config import Job
from windforma.stl_comparison import compare_stl_solves


class STLComparisonTest(unittest.TestCase):
    def test_requires_the_same_canonical_geometry(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        job = Job.read(example)
        with (patch("windforma.stl_comparison.Job.read_case", return_value=job),
              patch("windforma.stl_comparison.stl_mesh_report", side_effect=[
                  {"canonical_sha256": "one"}, {"canonical_sha256": "two"},
              ])):
            with self.assertRaisesRegex(ValueError, "same normalized surface"):
                compare_stl_solves(Path("baseline"), Path("candidate"))
