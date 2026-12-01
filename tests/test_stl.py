from pathlib import Path
import struct
import tempfile
import unittest

from windforma.stl import decode_stl, inspect_stl


ASCII = b"""solid test
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1000 0 0
vertex 0 1000 0
endloop
endfacet
endsolid test
"""


class STLTest(unittest.TestCase):
    def test_handles_ascii_and_binary_even_with_solid_binary_header(self):
        header = b"solid binary".ljust(80, b" ")
        binary = header + struct.pack("<I12fH", 1, 0, 0, 1, 0, 0, 0, 1000, 0, 0, 0, 1000, 0, 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geometry.stl"
            for encoding, data in (("ascii", ASCII), ("binary", binary)):
                path.write_bytes(data)
                report = inspect_stl(path, 0.001)
                self.assertEqual(report["encoding"], encoding)
                self.assertEqual(report["bounds_max_xyz_m"], (1, 1, 0))
                self.assertEqual(report["surface_area_m2"], 0.5)

    def test_rejects_invalid_geometry(self):
        for data in (ASCII.replace(b"1000", b"nan"), ASCII.replace(b"endfacet", b""), b""):
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    decode_stl(data)
