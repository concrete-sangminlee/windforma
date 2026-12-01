import csv
from pathlib import Path
import tempfile
import unittest

from windforma.history import (
    FIELDS, continuity_history, iteration_sections, residual_history, write_history,
)


class HistoryTest(unittest.TestCase):
    def test_aligns_iterations_and_rejects_gaps(self):
        sections = [
            f"Time = {iteration}\n\n" + "\n".join(
                f"Solving for {field}, Initial residual = {iteration * 0.01}, Final residual = 1e-6"
                for field in FIELDS
            )
            for iteration in (1, 2)
        ]
        log = "\n".join(sections)
        residuals = residual_history(iteration_sections(log, 2))
        with self.assertRaisesRegex(ValueError, "iterations do not match"):
            iteration_sections(sections[1], 2)
        with self.assertRaisesRegex(ValueError, "missing valid residuals"):
            modified = iteration_sections(log.replace("Solving for p,", "Solving for unknown,"), 2)
            residual_history(modified)

        old = "time step continuity errors : sum local = 0.1, global = 0.1, cumulative = 0.1"
        new = "time step continuity errors : sum local = 2e-06, global = -8e-10, cumulative = 1e-08"
        continuity = continuity_history([f"{old}\n{new}", new])
        self.assertAlmostEqual(continuity[0].local, 2e-6)
        self.assertAlmostEqual(continuity[0].global_error, -8e-10)
        with self.assertRaisesRegex(ValueError, "missing continuity"):
            continuity_history(["no pressure correction"])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "convergence.csv"
            write_history(path, residuals, [(1, 5, 6, 7), (2, 8, 9, 10)],
                          [(1, 11, 12, 13), (2, 14, 15, 16)], continuity)
            with path.open(newline="") as stream:
                first, second = csv.DictReader(stream)
            self.assertEqual((first["iteration"], first["p_initial_residual"]), ("1", "0.01"))
            self.assertEqual((second["force_z_n"], second["moment_z_nm"]), ("10", "16"))
            self.assertEqual(first["continuity_global"], "-8e-10")
