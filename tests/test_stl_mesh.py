from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.stl_mesh import prepare_stl_mesh
from windforma.stl_transform import ascii_surface


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/box.toml"
A, B, C, D = (-1, -1, 0), (1, -1, 0), (-1, 1, 0), (0, 0, 2)
TETRAHEDRON = [(A, C, B), (A, B, D), (A, D, C), (B, C, D)]


class STLMeshTest(unittest.TestCase):
    def test_prepare_derives_box_from_stl_and_preserves_outer_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cad = root / "building.stl"
            cad.write_bytes(ascii_surface(TETRAHEDRON))
            case = root / "case"
            manifest = prepare_stl_mesh(Job.read(EXAMPLE), cad, case, 2)
            self.assertEqual(manifest["kind"], "stl_mesh")
            self.assertEqual(manifest["building_volume_m3"], 4 / 3)
            generated = Job.read_case(case)
            self.assertEqual(generated.building.height_m, 2)
            block = (case / "system/blockMeshDict").read_text()
            self.assertIn("inlet { type patch; faces ((0 4 7 3)); }", block)
            self.assertIn("ground { type wall;", block)
            snappy = (case / "system/snappyHexMeshDict").read_text()
            self.assertIn("locationInMesh (0 0 7);", snappy)
            self.assertIn("level (2 2);", snappy)
            self.assertTrue((case / "constant/triSurface/building.stl").is_file())

    def test_boundary_inventory_preserves_patch_type_and_face_count(self):
        from windforma.stl_mesh_report import read_boundary_inventory

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "boundary"
            path.write_text("""FoamFile
{
    class polyBoundaryMesh;
}
2
(
inlet
{
    type patch;
    nFaces 7;
    startFace 20;
}
building
{
    type wall;
    inGroups 1(wall);
    nFaces 12;
    startFace 27;
}
)
""")
            info = read_boundary_inventory(path)
            self.assertEqual(info, {
                "inlet": {"type": "patch", "faces": 7},
                "building": {"type": "wall", "faces": 12},
            })
