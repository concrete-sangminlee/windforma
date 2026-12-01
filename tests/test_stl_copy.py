from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from windforma.config import Job
from windforma.stl_copy import FILES, copy_stl_mesh


class STLCopyTest(unittest.TestCase):
    def test_copies_mesh_without_old_solution_and_preserves_source(self):
        example = Path(__file__).resolve().parents[1] / "examples/box.toml"
        job = Job.read(example)
        with tempfile.TemporaryDirectory() as tmp:
            source, destination = Path(tmp) / "original", Path(tmp) / "copy"
            for name in (*FILES, "constant/polyMesh/boundary"):
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            (source / "inputs.json").write_text(json.dumps(asdict(job)))
            (source / "stl-mesh.json").write_text('{"kind":"stl_mesh","schema_version":1}')
            (source / "log.simpleFoam").write_text("original solution")
            report = {"mesh_quality": {"cells": 1000}}
            with patch("windforma.stl_copy.stl_mesh_report", return_value=report):
                with self.assertRaisesRegex(ValueError, "positive integers"):
                    copy_stl_mesh(source, destination, ranks=0)
                result = copy_stl_mesh(source, destination, ranks=1, iterations=150)
                with self.assertRaises(FileExistsError):
                    copy_stl_mesh(source, destination)
            self.assertEqual(result["ranks"], 1)
            self.assertEqual(Job.read_case(destination).solver.iterations, 150)
            self.assertFalse((destination / "log.simpleFoam").exists())
            self.assertEqual(Job.read_case(source), job)
            self.assertEqual((source / "log.simpleFoam").read_text(), "original solution")
