from pathlib import Path
import tempfile
import unittest

from windforma.case import prepare_case
from windforma.config import Job
from windforma.mesh import FACADES, block_mesh


class EmptyABLTest(unittest.TestCase):
    def test_empty_case_keeps_domain_and_replaces_obstacle_with_fluid(self):
        source = Path(__file__).resolve().parents[1] / "examples/box.toml"
        job = Job.read(source)
        _, regular_patches, regular_count = block_mesh(job)
        _, empty_patches, empty_count = block_mesh(job, obstacle=False)
        self.assertEqual(empty_count - regular_count, 4 * 3 * 8)
        self.assertEqual(set(regular_patches) - set(empty_patches), set(FACADES))
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "abl"
            self.assertEqual(prepare_case(job, case, obstacle=False), empty_count)
            self.assertTrue((case / ".windforma-empty-abl").exists())
            self.assertNotIn("buildingLoads", (case / "system/controlDict").read_text())
