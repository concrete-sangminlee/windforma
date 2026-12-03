from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma.config import Building
from windforma.stl_tap_bands import benchmark_tap_bands


class TapBandTests(unittest.TestCase):
    def test_bins_signed_tap_bias_and_distinguishes_area_means(self):
        result = {"quality": {"status": "screening_checks_passed"}}
        reference = {"inlet_reference_pressure": {"height_cp": ((0, 0.1), (4, 0.1))}}
        area = {"north": {"cp_area_weighted": -0.3}}
        locations = [(-0.8, 1.0, 0.2), (0.8, 1.0, 3.8)]
        samples = {"sampling_method": "fixture", "samples": [
            {"id": str(index), "xyz_m": xyz, "wall_xyz_m": xyz, "wall_distance_m": 0, "cp": cp}
            for index, (xyz, cp) in enumerate(zip(locations, (0.3, -0.1), strict=True), 1)
        ]}
        with TemporaryDirectory() as folder:
            case = Path(folder)
            (case / "inputs.json").write_text('{"building":{"width_m":2,"depth_m":2,"height_m":4},'
                                              '"wind":{"from_deg":270,"reference_speed_m_s":10,'
                                              '"reference_height_m":4,"roughness_length_m":0.01}}')
            csv = case / "taps.csv"
            csv.write_text("id,facade,x_m,y_m,z_m,observed_cp\n1,north,-0.8,1,0.2,-0.4\n2,north,0.8,1,3.8,-0.5\n")
            with patch("windforma.stl_tap_bands.rotated_facade_summary",
                       return_value=(result, b"summary", Building(2, 2, 4), area, reference)), patch(
                           "windforma.stl_tap_bands.sample_stl_coordinates", return_value=samples,
                       ):
                report = benchmark_tap_bands(case, csv, rotation=0, max_distance_m=0.01, source="Fixture",
                                              inlet_reference=True)
            north = report["facades"]["north"]
            self.assertEqual([row["z_min_m"] for row in north["bands"]], [0, 3])
            self.assertEqual([row["start_percent"] for row in north["span_strips"]], [0, 80])
            self.assertAlmostEqual(north["bias_cp"], 0.45)
            self.assertAlmostEqual(north["tap_minus_area_mean_cp"], 0.3)
