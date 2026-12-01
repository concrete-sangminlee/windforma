import unittest

from windforma.mesh_quality import read_mesh_quality


CHECK_MESH = """    cells: 64
    Max aspect ratio = 6 OK.
    Min volume = 0.5. Max volume = 1.5.  Total volume = 64.  Cell volumes OK.
    Mesh non-orthogonality Max: 20 average: 5
    Max skewness = 2.3e-05 OK.
Mesh OK.
"""


class MeshQualityTest(unittest.TestCase):
    def test_collects_quality_and_rejects_inconsistent_data(self):
        quality = read_mesh_quality(CHECK_MESH, 64)
        self.assertEqual(quality.cells, 64)
        self.assertEqual(quality.equivalent_cell_size_m, 1.0)
        self.assertEqual(quality.mean_non_orthogonality_deg, 5)
        self.assertAlmostEqual(quality.max_skewness, 2.3e-5)
        with self.assertRaisesRegex(ValueError, "did not match"):
            read_mesh_quality(CHECK_MESH, 100)
        with self.assertRaisesRegex(ValueError, "invalid mesh quality"):
            read_mesh_quality(CHECK_MESH.replace("volume = 0.5", "volume = -0.5"))
        with self.assertRaisesRegex(ValueError, "did not pass"):
            read_mesh_quality(CHECK_MESH.replace("Mesh OK.", "Failed 1 mesh checks."))
