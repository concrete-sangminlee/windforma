from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from windforma.abl_drift import audit_profile_drift
from windforma.abl_profile import inlet_sample
from windforma.config import Job


class ABLDriftTest(unittest.TestCase):
    def test_reports_deviation_and_supplied_acceptance_band(self):
        job = Job.read(Path(__file__).resolve().parents[1] / "examples/box.toml")
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            source = json.dumps(asdict(job)).encode()
            (case / "inputs.json").write_bytes(source)
            (case / "abl-summary.json").write_text(json.dumps({
                "kind": "empty_abl", "screening_status": "screening_checks_passed",
            }))
            row = inlet_sample(job.wind, 40)
            row.update(station_fraction=0.75, xyz_m=[0, 0, 40], velocity_xyz_m_s=[21, 0, 0])
            data = {
                "schema_version": 1, "kind": "empty_abl_probes", "iteration": 400,
                "inputs_sha256": sha256(source).hexdigest(), "samples": [row],
            }
            path = case / "probes.json"
            path.write_text(json.dumps(data))
            audit = audit_profile_drift(case, path, 2)
            self.assertAlmostEqual(audit["max_velocity_error_percent"], 5)
            self.assertFalse(audit["velocity_error_limit_passed"])
            self.assertTrue(audit_profile_drift(case, path, 6)["velocity_error_limit_passed"])
            data["iteration"] = 399
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "does not match"):
                audit_profile_drift(case, path)
