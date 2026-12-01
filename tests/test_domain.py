from dataclasses import asdict
from pathlib import Path
import unittest

from windforma.config import Domain, Job
from windforma.mesh import block_mesh, horizontal_axis


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/box.toml"


class DomainTest(unittest.TestCase):
    def test_legacy_case_defaults_and_custom_bounds(self):
        original = asdict(Job.read(EXAMPLE))
        original.pop("domain")
        legacy = Job.from_mapping(original)
        self.assertEqual(legacy.domain, Domain())
        self.assertEqual(block_mesh(legacy)[2], 34617)

        original["domain"] = {
            "upstream_h": 6, "downstream_h": 18, "lateral_h": 6, "above_roof_h": 6,
        }
        case = Job.from_mapping(original)
        mesh, _, count = block_mesh(case)
        self.assertEqual(count, 57024)
        self.assertIn("(-250 -247.5 280)", mesh)
        self.assertIn("(730 247.5 280)", mesh)
        bounds, _, _ = horizontal_axis(20, 40, -1, 8, domain=case.domain)
        self.assertEqual(bounds, (-730, -10, 10, 250))
        original["domain"]["lateral_h"] = 0
        with self.assertRaisesRegex(ValueError, "domain.lateral_h"):
            Job.from_mapping(original)
