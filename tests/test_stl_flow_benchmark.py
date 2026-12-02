from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from windforma.stl_flow_benchmark import match_velocity_samples, read_observed_flow, velocity_error


class FlowBenchmarkTests(unittest.TestCase):
    def test_velocity_vectors_follow_identifiers_and_signed_errors(self):
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "observations.csv"
            source.write_text("id,x_m,y_m,z_m,u_m_s,v_m_s,w_m_s\na,1,2,3,4,1,-2\nb,2,3,4,-1,0,1\n")
            observations, digest, kinetic = read_observed_flow(source)
            self.assertEqual(len(digest), 64)
            self.assertIsNone(kinetic)
        probes = [
            {"id": "b", "xyz_m": [2, 3, 4], "velocity_xyz_m_s": [0, 1, 2]},
            {"id": "a", "xyz_m": [1, 2, 3], "velocity_xyz_m_s": [3, 1, -1]},
        ]
        matches = match_velocity_samples(probes, observations)
        self.assertEqual([row["velocity_error_xyz_m_s"] for row in matches], [(1, 1, 1), (-1, 0, 1)])
        self.assertAlmostEqual(velocity_error([1, -1], 4)["rmse_fraction_of_reference_speed"], .25)
        with self.assertRaisesRegex(ValueError, "does not cover"):
            match_velocity_samples(probes[:1], observations)
        probes[0]["xyz_m"] = [2, 4, 3]
        with self.assertRaisesRegex(ValueError, "coordinates differ"):
            match_velocity_samples(probes, observations)

    def test_optional_measured_kinetic_energy_requires_same_probe_field(self):
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "observations.csv"
            source.write_text("id,x_m,y_m,z_m,u_m_s,v_m_s,w_m_s,k_m2_s2\na,1,2,3,4,1,-2,0.25\n")
            observations, _, kinetic = read_observed_flow(source)
        probe = {"id": "a", "xyz_m": [1, 2, 3], "velocity_xyz_m_s": [3, 1, -1]}
        with self.assertRaisesRegex(ValueError, "invalid simulated turbulent kinetic energy"):
            match_velocity_samples([probe], observations, kinetic)
        results = match_velocity_samples([{**probe, "k_m2_s2": 0.5}], observations, kinetic)
        self.assertEqual(results[0]["k_error_m2_s2"], 0.25)
