from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest

from windforma.abl_profile import equilibrium_sigma_epsilon, inlet_profile
from windforma.case import field_conditions, prepare_case
from windforma.config import Job, Wind


class InletProfileTest(unittest.TestCase):
    def test_ground_roughness_changes_the_wall_condition_only(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        original = Job.read(example)
        data = asdict(original)
        data["wind"]["ground_roughness_length_m"] = 0.3
        modified = Job.from_mapping(data)
        before, after = field_conditions(original.wind), field_conditions(modified.wind)
        self.assertEqual(before["U"], after["U"])
        self.assertEqual(before["nut"][:-1], after["nut"][:-1])
        self.assertIn("z0 uniform 0.1", before["nut"][-1])
        self.assertIn("z0 uniform 0.3", after["nut"][-1])
        self.assertEqual(inlet_profile(original.wind, [20])["samples"], inlet_profile(modified.wind, [20])["samples"])
        data["wind"]["ground_roughness_length_m"] = 0
        with self.assertRaisesRegex(ValueError, "wind.ground_roughness_length_m"):
            Job.from_mapping(data)

    def test_matches_reference_speed_and_neutral_k_epsilon_scaling(self):
        wind = Wind(270, 20, 40, 0.1)
        ground, low, reference = inlet_profile(wind, [0, 10, 40])["samples"]
        self.assertEqual(ground["mean_speed_m_s"], 0)
        self.assertAlmostEqual(reference["velocity_xyz_m_s"][0], 20)
        self.assertEqual(reference["velocity_xyz_m_s"][1], 0)
        self.assertLess(low["mean_speed_m_s"], reference["mean_speed_m_s"])
        self.assertEqual(low["k_m2_s2"], reference["k_m2_s2"])
        self.assertAlmostEqual(low["epsilon_m2_s3"] / reference["epsilon_m2_s3"], 40.1 / 10.1)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            inlet_profile(wind, [-1])

    def test_equilibrium_diffusion_is_opt_in_and_uses_matching_coefficients(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        baseline = Job.read(example)
        self.assertFalse(baseline.solver.equilibrium_abl_diffusion)
        mapping = asdict(baseline)
        mapping["solver"]["equilibrium_abl_diffusion"] = True
        adjusted = Job.from_mapping(mapping)
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            prepare_case(adjusted, case, obstacle=False)
            model = (case / "constant/turbulenceProperties").read_text()
            self.assertIn(f"sigmaEps {equilibrium_sigma_epsilon():.12g};", model)
        self.assertAlmostEqual(equilibrium_sigma_epsilon(), 1.16736111111)
        mapping["solver"]["equilibrium_abl_diffusion"] = 1
        with self.assertRaisesRegex(ValueError, "a boolean"):
            Job.from_mapping(mapping)
