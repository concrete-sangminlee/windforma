from dataclasses import asdict
from pathlib import Path
import unittest

from windforma.config import Domain, Job
from windforma.domain_diagnostics import domain_diagnostics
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


    def test_actual_clearances_and_projected_inlet_area(self):
        case = Job.read(EXAMPLE)
        log = "Overall domain bounding box (-210 -207.5 0) (610 207.5 240)"
        report = domain_diagnostics(log, case, 15 * 40)
        self.assertEqual(report["clearance_m"]["east"], 600)
        self.assertEqual(report["clearance_m"]["above_roof"], 200)
        self.assertEqual(report["projected_inlet_area_m2"], 415 * 240)
        self.assertAlmostEqual(report["projected_inlet_blockage_percent"], 60000 / (415 * 240))
        with self.assertRaisesRegex(ValueError, "invalid domain bounds"):
            domain_diagnostics(log.replace("610", "-250"), case, 600)
