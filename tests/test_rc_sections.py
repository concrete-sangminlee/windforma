from math import sqrt
import unittest

from windforma import rc_sections
from windforma.rc_sections import (
    BLOCK_BETA, BLOCK_ETA, BLOCK_STRAIN, BLOCK_STRENGTH_MPA, INPUTS, axis_limits, concrete_shear_n, cracking_moment_nmm,
    elastic_modulus_mpa, flexural_capacity_nmm, flexural_steel, minimum_stirrups_mm2_per_mm, read_materials, reduction_factor,
    shear_steel, shear_steel_limit_n, strain_limits, strength_at, strength_of_steel_nmm, stress_block,
)


MATERIALS = {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 400.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 65.0}
WIDTH, EFFECTIVE = 400.0, 635.0


def curve(strength):
    exponent = min(1.2 + 1.5 * ((100.0 - strength) / 60.0) ** 4, 2.0)
    peak = max(0.002 + (strength - 40.0) / 100000.0, 0.002)
    ultimate = min(0.0033 - (strength - 40.0) / 100000.0, 0.0033)
    steps = 20000
    area = moment = 0.0
    for step in range(steps):
        strain = (step + 0.5) * ultimate / steps
        stress = 1.0 - (1.0 - strain / peak) ** exponent if strain < peak else 1.0
        area += stress
        moment += stress * strain
    return area / steps, 1.0 - moment / area / ultimate


class MaterialTests(unittest.TestCase):
    def test_inputs_are_checked_against_the_limits_of_the_code(self):
        self.assertEqual(read_materials({**MATERIALS, "concrete_strength_mpa": 27}, 700.0), MATERIALS)
        self.assertEqual(tuple(read_materials(MATERIALS, 700.0)), INPUTS)
        for wrong, message in (
                ({**MATERIALS, "concrete_strength_mpa": 17.9}, "between 18 and 90 MPa"),
                ({**MATERIALS, "concrete_strength_mpa": 90.1}, "between 18 and 90 MPa"),
                ({**MATERIALS, "rebar_yield_mpa": 601.0}, "at most 600 MPa"),
                ({**MATERIALS, "rebar_yield_mpa": 0.0}, "main bars must be above 0"),
                ({**MATERIALS, "stirrup_yield_mpa": 501.0}, "at most 500 MPa"),
                ({**MATERIALS, "bar_centre_mm": 0.0}, "below half the beam depth, 350 mm"),
                ({**MATERIALS, "bar_centre_mm": 350.0}, "below half the beam depth, 350 mm"),
                ({**MATERIALS, "rebar_yield_mpa": "400"}, "finite numbers"),
                ({**MATERIALS, "rebar_yield_mpa": True}, "finite numbers"),
                ({**MATERIALS, "bar_centre_mm": float("nan")}, "finite numbers"),
                ({key: value for key, value in MATERIALS.items() if key != "bar_centre_mm"}, "A beam design needs"),
                ({**MATERIALS, "extra": 1.0}, "A beam design needs"), ([MATERIALS], "A beam design needs")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, message):
                read_materials(wrong, 700.0)
        for limit in (18.0, 90.0):
            self.assertEqual(read_materials({**MATERIALS, "concrete_strength_mpa": limit}, 700.0)["concrete_strength_mpa"], limit)
        strong = read_materials({**MATERIALS, "rebar_yield_mpa": 600.0, "stirrup_yield_mpa": 500.0}, 700.0)
        self.assertEqual((strong["rebar_yield_mpa"], strong["stirrup_yield_mpa"]), (600.0, 500.0))

    def test_stress_block_follows_table_4_1_2(self):
        self.assertEqual(BLOCK_STRENGTH_MPA, (40.0, 50.0, 60.0, 70.0, 80.0, 90.0))
        self.assertEqual(BLOCK_STRAIN, (0.0033, 0.0032, 0.0031, 0.0030, 0.0029, 0.0028))
        self.assertEqual(BLOCK_ETA, (1.00, 0.97, 0.95, 0.91, 0.87, 0.84))
        self.assertEqual(BLOCK_BETA, (0.80, 0.80, 0.76, 0.74, 0.72, 0.70))
        for strength in (18.0, 27.0, 40.0):
            self.assertEqual(stress_block(strength), {"ultimate_strain": 0.0033, "eta": 1.0, "beta_1": 0.8})
        for index, strength in enumerate(BLOCK_STRENGTH_MPA):
            block = stress_block(strength)
            self.assertEqual((block["ultimate_strain"], block["eta"], block["beta_1"]),
                             (BLOCK_STRAIN[index], BLOCK_ETA[index], BLOCK_BETA[index]))
        middle = stress_block(55.0)
        self.assertAlmostEqual(middle["ultimate_strain"], 0.00315, places=12)
        self.assertAlmostEqual(middle["eta"], 0.96, places=12)
        self.assertAlmostEqual(middle["beta_1"], 0.78, places=12)
        for strength in (40.0, 47.0, 63.0, 90.0):
            self.assertAlmostEqual(stress_block(strength)["ultimate_strain"], 0.0033 - (strength - 40.0) / 100000.0, places=12)

    def test_stress_block_agrees_with_the_parabola_and_line_curve_of_4_1_1(self):
        for strength in BLOCK_STRENGTH_MPA:
            block = stress_block(strength)
            average, depth = curve(strength)
            with self.subTest(strength=strength):
                self.assertAlmostEqual(block["eta"] * block["beta_1"], average, delta=0.012)
                self.assertAlmostEqual(block["beta_1"] / 2.0, depth, delta=0.015)

    def test_strain_limits_follow_the_yield_strength(self):
        self.assertEqual(strain_limits(400.0), {"yield": 0.002, "compression_controlled": 0.002, "tension_controlled": 0.005,
                                                "flexural_minimum": 0.004})
        self.assertEqual(strain_limits(300.0)["tension_controlled"], 0.005)
        self.assertEqual(strain_limits(300.0)["flexural_minimum"], 0.004)
        high = strain_limits(500.0)
        self.assertAlmostEqual(high["yield"], 0.0025, places=15)
        self.assertAlmostEqual(high["tension_controlled"], 0.00625, places=15)
        self.assertAlmostEqual(high["flexural_minimum"], 0.005, places=15)
        top = strain_limits(600.0)
        self.assertAlmostEqual(top["tension_controlled"], 0.0075, places=15)
        self.assertAlmostEqual(top["flexural_minimum"], 0.006, places=15)

    def test_reduction_factor_rises_from_compression_to_tension_control(self):
        limits = strain_limits(400.0)
        self.assertEqual(reduction_factor(0.005, limits), 0.85)
        self.assertEqual(reduction_factor(0.02, limits), 0.85)
        self.assertEqual(reduction_factor(0.002, limits), 0.65)
        self.assertEqual(reduction_factor(0.0005, limits), 0.65)
        self.assertAlmostEqual(reduction_factor(0.0035, limits), 0.75, places=12)
        self.assertAlmostEqual(reduction_factor(0.004, limits), 0.65 + 0.2 * 2.0 / 3.0, places=12)
        self.assertEqual((rc_sections.PHI_TENSION, rc_sections.PHI_COMPRESSION, rc_sections.PHI_SHEAR), (0.85, 0.65, 0.75))

    def test_elastic_modulus_and_cracking_moment(self):
        self.assertAlmostEqual(elastic_modulus_mpa(27.0), 8500.0 * 31.0 ** (1.0 / 3.0), places=9)
        self.assertAlmostEqual(elastic_modulus_mpa(40.0), 8500.0 * 44.0 ** (1.0 / 3.0), places=9)
        self.assertAlmostEqual(elastic_modulus_mpa(50.0), 8500.0 * 55.0 ** (1.0 / 3.0), places=9)
        self.assertAlmostEqual(elastic_modulus_mpa(60.0), 8500.0 * 66.0 ** (1.0 / 3.0), places=9)
        self.assertAlmostEqual(elastic_modulus_mpa(80.0), 8500.0 * 86.0 ** (1.0 / 3.0), places=9)
        self.assertAlmostEqual(cracking_moment_nmm(400.0, 700.0, 27.0), 0.63 * sqrt(27.0) * 400.0 * 700.0**2 / 6.0, places=3)


class FlexureTests(unittest.TestCase):
    def test_tension_controlled_steel_matches_the_closed_form(self):
        for strength, rebar, moment in ((27.0, 400.0, 250e6), (40.0, 400.0, 338e6), (24.0, 500.0, 120e6), (60.0, 600.0, 400e6)):
            block = stress_block(strength)
            stress = block["eta"] * 0.85 * strength
            resistance = moment / (0.85 * WIDTH * EFFECTIVE**2)
            ratio = stress / rebar * (1.0 - sqrt(1.0 - 2.0 * resistance / stress))
            result = flexural_steel(moment, WIDTH, EFFECTIVE, strength, rebar)
            with self.subTest(strength=strength, rebar=rebar):
                self.assertTrue(result["adequate"])
                self.assertAlmostEqual(result["steel_mm2"], ratio * WIDTH * EFFECTIVE, delta=1e-9 * ratio * WIDTH * EFFECTIVE)
                self.assertEqual(result["reduction_factor"], 0.85)
                self.assertGreaterEqual(result["net_tensile_strain"], strain_limits(rebar)["tension_controlled"])
                depth = result["steel_mm2"] * rebar / (stress * WIDTH)
                self.assertAlmostEqual(0.85 * result["steel_mm2"] * rebar * (EFFECTIVE - depth / 2.0), moment, delta=1e-9 * moment)
                self.assertAlmostEqual(result["neutral_axis_mm"], depth / block["beta_1"], delta=1e-9 * depth)
                self.assertAlmostEqual(strength_of_steel_nmm(result["steel_mm2"], WIDTH, EFFECTIVE, strength, rebar), moment,
                                       delta=1e-9 * moment)

    def test_no_moment_needs_no_steel(self):
        for moment in (0.0, -5e6):
            self.assertEqual(flexural_steel(moment, WIDTH, EFFECTIVE, 27.0, 400.0),
                             {"adequate": True, "steel_mm2": 0.0, "neutral_axis_mm": None, "net_tensile_strain": None,
                              "reduction_factor": None})

    def test_between_the_strain_limits_the_reduction_factor_falls_and_the_strain_stays_allowed(self):
        for strength, rebar in ((27.0, 400.0), (40.0, 500.0), (70.0, 600.0)):
            block, limits = stress_block(strength), strain_limits(rebar)
            controlled, deepest = axis_limits(EFFECTIVE, block, limits)
            low = strength_at(controlled, WIDTH, EFFECTIVE, strength, block, limits)[0]
            high = strength_at(deepest, WIDTH, EFFECTIVE, strength, block, limits)[0]
            capacity = flexural_capacity_nmm(WIDTH, EFFECTIVE, strength, rebar)
            with self.subTest(strength=strength, rebar=rebar):
                self.assertGreater(high, low)
                self.assertAlmostEqual(capacity, high, delta=1e-12 * high)
                edge = flexural_steel(low, WIDTH, EFFECTIVE, strength, rebar)
                self.assertAlmostEqual(edge["net_tensile_strain"], limits["tension_controlled"], delta=1e-9)
                moment = (low + high) / 2.0
                result = flexural_steel(moment, WIDTH, EFFECTIVE, strength, rebar)
                self.assertTrue(result["adequate"])
                self.assertLess(result["reduction_factor"], 0.85)
                self.assertGreater(result["reduction_factor"], 0.65)
                self.assertLess(result["net_tensile_strain"], limits["tension_controlled"])
                self.assertGreaterEqual(result["net_tensile_strain"], limits["flexural_minimum"])
                self.assertAlmostEqual(result["reduction_factor"], reduction_factor(result["net_tensile_strain"], limits), places=12)
                self.assertAlmostEqual(strength_of_steel_nmm(result["steel_mm2"], WIDTH, EFFECTIVE, strength, rebar), moment,
                                       delta=1e-9 * moment)
                most = flexural_steel(high, WIDTH, EFFECTIVE, strength, rebar)
                self.assertTrue(most["adequate"])
                self.assertAlmostEqual(most["net_tensile_strain"], limits["flexural_minimum"], delta=1e-9)
                self.assertAlmostEqual(most["steel_mm2"], rc_sections.block_force_per_mm(WIDTH, strength, block) * deepest / rebar,
                                       delta=1e-6 * most["steel_mm2"])
                beyond = flexural_steel(high * 1.0001, WIDTH, EFFECTIVE, strength, rebar)
                self.assertEqual(beyond, {"adequate": False, "steel_mm2": None, "neutral_axis_mm": None,
                                          "net_tensile_strain": None, "reduction_factor": None})

    def test_strength_of_given_steel_handles_bars_that_do_not_yield(self):
        block, limits = stress_block(27.0), strain_limits(400.0)
        steel = 14000.0
        strength = strength_of_steel_nmm(steel, WIDTH, EFFECTIVE, 27.0, 400.0)
        low, high = 1.0, EFFECTIVE
        for _ in range(200):
            axis = (low + high) / 2.0
            strain = block["ultimate_strain"] * (EFFECTIVE - axis) / axis
            if block["eta"] * 0.85 * 27.0 * WIDTH * block["beta_1"] * axis > steel * min(strain * 200000.0, 400.0):
                high = axis
            else:
                low = axis
        strain = block["ultimate_strain"] * (EFFECTIVE - axis) / axis
        self.assertLess(strain, limits["yield"])
        expected = 0.65 * steel * strain * 200000.0 * (EFFECTIVE - block["beta_1"] * axis / 2.0)
        self.assertAlmostEqual(strength, expected, delta=1e-9 * expected)


class ShearTests(unittest.TestCase):
    def test_concrete_strength_and_limits(self):
        self.assertAlmostEqual(concrete_shear_n(WIDTH, EFFECTIVE, 27.0), sqrt(27.0) * WIDTH * EFFECTIVE / 6.0, places=6)
        self.assertAlmostEqual(concrete_shear_n(WIDTH, EFFECTIVE, 80.0), 8.4 * WIDTH * EFFECTIVE / 6.0, places=6)
        self.assertAlmostEqual(concrete_shear_n(WIDTH, EFFECTIVE, 70.0), sqrt(70.0) * WIDTH * EFFECTIVE / 6.0, places=6)
        self.assertAlmostEqual(shear_steel_limit_n(WIDTH, EFFECTIVE, 27.0), 0.2 * (1 - 27.0 / 250.0) * 27.0 * WIDTH * EFFECTIVE,
                               places=6)
        self.assertAlmostEqual(minimum_stirrups_mm2_per_mm(WIDTH, 27.0, 400.0), 0.35 * WIDTH / 400.0, places=12)
        self.assertAlmostEqual(minimum_stirrups_mm2_per_mm(WIDTH, 40.0, 400.0), 0.0625 * sqrt(40.0) * WIDTH / 400.0, places=12)
        self.assertAlmostEqual(minimum_stirrups_mm2_per_mm(WIDTH, 80.0, 500.0), 0.0625 * sqrt(80.0) * WIDTH / 500.0, places=12)

    def test_stirrups_follow_the_three_ranges_of_the_shear(self):
        concrete = concrete_shear_n(WIDTH, EFFECTIVE, 27.0)
        minimum = minimum_stirrups_mm2_per_mm(WIDTH, 27.0, 400.0) * 1000.0
        none = shear_steel(0.5 * 0.75 * concrete, WIDTH, EFFECTIVE, 27.0, 400.0)
        self.assertEqual(none, {"adequate": True, "steel_n": 0.0, "stirrups_mm2_per_m": 0.0, "governed_by": "none",
                                "spacing_limit_mm": None})
        least = shear_steel(0.5 * 0.75 * concrete * 1.001, WIDTH, EFFECTIVE, 27.0, 400.0)
        self.assertEqual((least["governed_by"], least["steel_n"], least["spacing_limit_mm"]), ("minimum", 0.0, EFFECTIVE / 2.0))
        self.assertAlmostEqual(least["stirrups_mm2_per_m"], minimum, places=9)
        still = shear_steel(0.75 * concrete, WIDTH, EFFECTIVE, 27.0, 400.0)
        self.assertEqual(still["governed_by"], "minimum")
        force = 420e3
        strong = shear_steel(force, WIDTH, EFFECTIVE, 27.0, 400.0)
        steel = force / 0.75 - concrete
        self.assertEqual((strong["governed_by"], strong["adequate"], strong["spacing_limit_mm"]), ("strength", True, EFFECTIVE / 2.0))
        self.assertAlmostEqual(strong["steel_n"], steel, places=6)
        self.assertAlmostEqual(strong["stirrups_mm2_per_m"], steel / (400.0 * EFFECTIVE) * 1000.0, places=9)
        self.assertAlmostEqual(0.75 * (concrete + strong["stirrups_mm2_per_m"] / 1000.0 * 400.0 * EFFECTIVE), force, places=3)

    def test_heavy_shear_halves_the_spacing_and_stops_at_the_limit(self):
        concrete = concrete_shear_n(WIDTH, EFFECTIVE, 27.0)
        halving = sqrt(27.0) / 3.0 * WIDTH * EFFECTIVE
        limit = shear_steel_limit_n(WIDTH, EFFECTIVE, 27.0)
        self.assertLess(halving, limit)
        below = shear_steel(0.75 * (concrete + halving * 0.999), WIDTH, EFFECTIVE, 27.0, 400.0)
        above = shear_steel(0.75 * (concrete + halving * 1.001), WIDTH, EFFECTIVE, 27.0, 400.0)
        self.assertEqual((below["spacing_limit_mm"], above["spacing_limit_mm"]), (EFFECTIVE / 2.0, EFFECTIVE / 4.0))
        self.assertTrue(shear_steel(0.75 * (concrete + limit * 0.999), WIDTH, EFFECTIVE, 27.0, 400.0)["adequate"])
        failed = shear_steel(0.75 * (concrete + limit * 1.001), WIDTH, EFFECTIVE, 27.0, 400.0)
        self.assertEqual((failed["adequate"], failed["governed_by"]), (False, "strength"))
        deep = shear_steel(0.75 * concrete_shear_n(WIDTH, 1400.0, 27.0), WIDTH, 1400.0, 27.0, 400.0)
        self.assertEqual(deep["spacing_limit_mm"], 600.0)


if __name__ == "__main__":
    unittest.main()
