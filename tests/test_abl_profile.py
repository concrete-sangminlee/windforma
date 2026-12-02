from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest

from windforma.abl_profile import equilibrium_sigma_epsilon, inlet_profile
from windforma.case import field_conditions, prepare_case
from windforma.config import Job, Wind


class InletProfileTest(unittest.TestCase):
    def test_tabulated_tke_is_independent_and_preserves_neutral_dissipation(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        original = Job.read(example)
        data = asdict(original)
        data["wind"]["inlet_tke_profile"] = [[10, 0.1], [30, 0.5], [60, 0.2]]
        wind = Job.from_mapping(data).wind
        profile = inlet_profile(wind, [0, 20, 60, 80])
        self.assertEqual(profile["turbulent_kinetic_energy_model"], "tabulated")
        for sample, energy in zip(profile["samples"], (0.1, 0.3, 0.2, 0.2), strict=True):
            self.assertAlmostEqual(sample["k_m2_s2"], energy)
        base_fields, table_fields = field_conditions(original.wind), field_conditions(wind)
        self.assertEqual(base_fields["U"], table_fields["U"])
        self.assertEqual(base_fields["epsilon"], table_fields["epsilon"])
        self.assertIn("values ((10 0.1) (30 0.5) (60 0.2))", table_fields["k"][1])

        data["wind"]["inlet_tke_profile"] = [[10, 0], [30, 1]]
        with self.assertRaisesRegex(ValueError, "strictly positive turbulent kinetic energy"):
            Job.from_mapping(data)

    def test_tabulated_velocity_clamps_and_matches_reference(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        data = asdict(Job.read(example))
        wind_data = data["wind"]
        wind_data["inlet_velocity_profile"] = [[5, 2], [25, 4], [55, 6]]
        wind = Job.from_mapping(data).wind
        self.assertEqual(wind.inlet_velocity_profile, ((5, 2), (25, 4), (55, 6)))
        profile = inlet_profile(wind, [0, 15, 40, 80])
        self.assertEqual(profile["model"], "tabulated_velocity")
        self.assertEqual(profile["velocity_profile_scale"], 4)
        self.assertEqual([sample["mean_speed_m_s"] for sample in profile["samples"]], [8, 12, 20, 24])
        inlet = field_conditions(wind)["U"][1]
        self.assertIn("type fixedProfile; direction (0 0 1); origin 0", inlet)
        self.assertIn("values ((5 (8 0 0)) (25 (16 0 0)) (55 (24 0 0)))", inlet)

        for invalid in ([[4, 1]], [[4, 2], [4, 3]], [[4, 0], [45, 0]], [[4, 1], [45, -2]], [[4, 1], [45, True]]):
            with self.subTest(invalid=invalid):
                wind_data["inlet_velocity_profile"] = invalid
                with self.assertRaisesRegex(ValueError, "wind.inlet_velocity_profile"):
                    Job.from_mapping(data)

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
