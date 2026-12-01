from pathlib import Path
import tempfile
import unittest

from windforma.stl import inspect_stl
from windforma.stl_topology import shell_topology
from windforma.stl_transform import ascii_surface, normalize_stl


A, B, C, D = (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)
TETRAHEDRON = [(A, C, B), (A, B, D), (A, D, C), (B, C, D)]


class TopologyTest(unittest.TestCase):
    def test_closed_volume_and_inward_shell(self):
        report = shell_topology(TETRAHEDRON, 2)
        self.assertTrue(report["outward_nonzero_shells"])
        self.assertAlmostEqual(report["components"][0]["signed_volume_m3"], 8 / 6)
        inward = shell_topology([(a, c, b) for a, b, c in TETRAHEDRON], 1)
        self.assertTrue(inward["closed_and_consistently_oriented"])
        self.assertFalse(inward["outward_nonzero_shells"])

    def test_reports_open_nonmanifold_and_pinched_geometry(self):
        self.assertEqual(shell_topology(TETRAHEDRON[:-1], 1)["open_edges"], 3)
        duplicate = shell_topology(TETRAHEDRON + [TETRAHEDRON[0]], 1)
        self.assertEqual(duplicate["nonmanifold_edges"], 3)
        self.assertEqual(duplicate["duplicate_faces"], 1)
        # Two shells meeting at one vertex each have closed edges but form a pinched surface.
        reflected = [tuple(tuple(-value for value in point) for point in t[::-1]) for t in TETRAHEDRON]
        pinched = shell_topology(TETRAHEDRON + reflected, 1)
        self.assertEqual(pinched["open_edges"], 0)
        self.assertEqual(pinched["pinched_vertices"], 1)
        self.assertFalse(pinched["closed_and_consistently_oriented"])

    def test_normalizes_units_and_references_without_overwriting(self):
        triangles = [tuple(tuple((value + 3) * 1000 for value in point) for point in t)
                     for t in TETRAHEDRON]
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.stl", Path(tmp) / "normalized.stl"
            source.write_bytes(ascii_surface(triangles))
            result = normalize_stl(source, output, 0.001)
            self.assertEqual(result["origin_in_source_units_xyz"], (3500, 3500, 3000))
            self.assertAlmostEqual(result["volumes_m3"][0], 1 / 6)
            report = inspect_stl(output, 1)
            self.assertEqual(report["bounds_min_xyz_m"], (-0.5, -0.5, 0))
            self.assertEqual(report["bounds_max_xyz_m"], (0.5, 0.5, 1))
            with self.assertRaises(FileExistsError):
                normalize_stl(source, output, 0.001)
