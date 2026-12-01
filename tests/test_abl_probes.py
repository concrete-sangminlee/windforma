from pathlib import Path
import tempfile
import unittest

from windforma.abl_probes import probe_locations, read_probe_row
from windforma.config import Job


CONFIG = Path(__file__).resolve().parents[1] / "examples/box.toml"


class ABLProbeTest(unittest.TestCase):
    def test_locations_follow_wind_from_inlet_to_outlet(self):
        job = Job.read(CONFIG)
        bounds = ((-210, -207.5, 0), (610, 207.5, 240))
        self.assertEqual(probe_locations(job, bounds, [0.25, 0.5], [5, 10]), [
            (-5, 0, 5), (-5, 0, 10), (200, 0, 5), (200, 0, 10),
        ])
        with self.assertRaisesRegex(ValueError, "strictly between"):
            probe_locations(job, bounds, [0], [5])
        with self.assertRaisesRegex(ValueError, "vertical domain"):
            probe_locations(job, bounds, [0.5], [240])

    def test_reads_requested_time_and_rejects_missing_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "U"
            file.write_text("# Probe 0 (0 0 1)\n390 (1 2 3)\n400 (4 5 6)\n")
            self.assertEqual(read_probe_row(file, 400, 1, 3), [4, 5, 6])
            with self.assertRaisesRegex(ValueError, "missing probe results"):
                read_probe_row(file, 500, 1, 3)
            file.write_text("400 (1e300 0 0)\n")
            with self.assertRaisesRegex(ValueError, "out-of-mesh"):
                read_probe_row(file, 400, 1, 3)
