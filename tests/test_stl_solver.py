from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from windforma.config import Job
from windforma.stl_solver import solve_stl


class STLSolverTest(unittest.TestCase):
    def test_uses_imported_wall_and_preserves_mesh_inputs(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            for child in ("system", "constant"):
                (case / child).mkdir()
            block_dict = case / "system/blockMeshDict"
            block_dict.write_text("original mesh\n")
            (case / "inputs.json").write_text(json.dumps(asdict(Job.read(example))))
            report = {
                "mesh_quality": {"cells": 1000},
                "patches": {name: {"type": "wall" if name in ("building", "ground") else "patch"}
                            for name in ("inlet", "outlet", "ground", "building")},
            }
            with (patch("windforma.stl_solver.stl_mesh_report", return_value=report),
                  patch("windforma.stl_solver.record_stl_inputs"),
                  patch("windforma.stl_solver.run_openfoam") as solver,
                  patch("windforma.stl_solver.summarize_stl", return_value={"ok": True})):
                self.assertEqual(solve_stl(case, "runner"), {"ok": True})
                solver.assert_called_once_with(case, 2, "runner")
            self.assertIn("patches (building);", (case / "system/controlDict").read_text())
            self.assertIn("building { type nutkWallFunction;", (case / "0/nut").read_text())
            self.assertEqual(block_dict.read_text(), "original mesh\n")
            with self.assertRaisesRegex(ValueError, "freshly prepared mesh"):
                solve_stl(case, "runner")
