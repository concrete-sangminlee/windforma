from pathlib import Path
import tempfile
import unittest

from windforma.wall_resolution import WALLS, read_wall_y_plus


class WallResolutionTest(unittest.TestCase):
    def test_reads_statistics_at_end_of_requested_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "yPlus.dat"
            previous = "\n".join(f"399 {name} 0 5 1" for name in sorted(WALLS))
            current = "\n".join(f"400 {name} 0 60 30" for name in sorted(WALLS))
            path.write_text(f"# Time patch min max average\n{previous}\n{current}\n")
            self.assertEqual(read_wall_y_plus(path, 400)["roof"]["mean"], 30)
            with self.assertRaisesRegex(ValueError, "missing"):
                read_wall_y_plus(path, 401)
