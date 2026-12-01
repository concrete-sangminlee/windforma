import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.config import Job
from windforma.stl_directional import STL_STUDY_FILE, prepare_stl_directions


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class STLDirectionalTest(unittest.TestCase):
    def test_opposite_winds_use_opposite_inlets_and_the_same_surface(self):
        job = Job.read(EXAMPLES / "box.toml")
        geometry = EXAMPLES / "geometry/trapezoid.stl"
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "study"
            with self.assertRaisesRegex(ValueError, "unique"):
                prepare_stl_directions(job, geometry, root, [270, 270], 2)
            self.assertFalse(root.exists())
            study = prepare_stl_directions(job, geometry, root, [270, 90], 2)
            for item, face in zip(study["cases"], ("(0 4 7 3)", "(1 2 6 5)"), strict=True):
                case = root / item["directory"]
                self.assertEqual(Job.read_case(case).wind.from_deg, item["wind_from_deg"])
                self.assertIn(f"inlet {{ type patch; faces ({face}); }}",
                              (case / "system/blockMeshDict").read_text())
                mesh = json.loads((case / "stl-mesh.json").read_text())
                self.assertEqual(mesh["canonical_sha256"], study["canonical_sha256"])
            self.assertEqual(study, json.loads((root / STL_STUDY_FILE).read_text()))
