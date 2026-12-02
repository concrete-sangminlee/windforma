from math import isclose
import re
from pathlib import Path
import tempfile
import unittest

from windforma.config import Job
from windforma.stl_mesh import background_mesh, prepare_stl_mesh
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
            point = tuple(map(float, re.search(r"locationInMesh \(([^)]+)\);", snappy)[1].split()))
            _, (lo, hi), divisions = background_mesh(generated)
            self.assertGreater(point[2], generated.building.height_m)
            for coordinate, a, b, count in zip(point, lo, hi, divisions, strict=True):
                cell_coordinate = (coordinate - a) * count / (b - a)
                self.assertTrue(0 < cell_coordinate < count)
                self.assertFalse(isclose(cell_coordinate, round(cell_coordinate), abs_tol=1e-8))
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

    def test_wake_box_follows_airflow_and_requires_domain_clearance(self):
        from windforma.stl_mesh import background_mesh, snappy_settings, wake_region

        job = Job.read(EXAMPLE)
        _, bounds, _ = background_mesh(job)
        region = wake_region(job, bounds, 4, 1)
        self.assertEqual(region.minimum_xyz_m, (-10, -27.5, 0))
        self.assertEqual(region.maximum_xyz_m, (170, 27.5, 60))
        self.assertIn("wake { mode inside; levels ((1e15 1)); }", snappy_settings(2, (0, 0, 140), region))
        with self.assertRaisesRegex(ValueError, "exceeds domain"):
            wake_region(job, bounds, 30, 1)

    def test_requests_absolute_layer_thickness_and_reads_retained_cells(self):
        from windforma.stl_layers import layer_cell_counts
        from windforma.stl_mesh import WallLayers, snappy_settings

        settings = snappy_settings(2, (0, 0, 140), layers=WallLayers(3, 0.45))
        self.assertIn("addLayers true;", settings)
        self.assertIn("relativeSizes false;", settings)
        self.assertIn("firstLayerThickness 0.45;", settings)
        self.assertIn("building { nSurfaceLayers 3; }", settings)
        self.assertEqual(layer_cell_counts("Snapped mesh : cells:100\nLayer mesh : cells:110\n"), (100, 110))
        with self.assertRaisesRegex(ValueError, "valid wall layer cell totals"):
            layer_cell_counts("Snapped mesh : cells:100\nLayer mesh : cells:90\n")

    def test_layer_request_cannot_succeed_with_zero_retained_cells(self):
        from unittest.mock import patch
        from windforma.stl_mesh import run_stl_mesh

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "stl-mesh.json").write_text('{"wall_layers":{"count":3}}')
            (case / "log.snappyHexMesh").write_text("Snapped mesh : cells:100\nLayer mesh : cells:100\n")
            with patch("windforma.stl_mesh.subprocess.run"):
                with self.assertRaisesRegex(ValueError, "retained no wall-layer cells"):
                    run_stl_mesh(case, None)

    def test_distance_refinement_can_coexist_with_wake(self):
        from windforma.stl_mesh import NearWallRefinement, background_mesh, snappy_settings, wake_region

        job = Job.read(EXAMPLE)
        _, bounds, _ = background_mesh(job)
        wake = wake_region(job, bounds, 4, 1)
        settings = snappy_settings(2, (0, 0, 140), wake, near_wall=NearWallRefinement(7, 3))
        self.assertIn("wake { mode inside; levels ((1e15 1)); }", settings)
        self.assertIn("building { mode distance; levels ((7 3)); }", settings)
        with self.assertRaisesRegex(ValueError, "positive distance"):
            NearWallRefinement(0, 3)
