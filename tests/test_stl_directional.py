import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma.config import Job
from windforma.stl import decode_stl
from windforma.stl_context import CONTEXT_SURFACE
from windforma.stl_directional import STL_STUDY_FILE, prepare_stl_directions, run_stl_directions, stl_study_cases
from windforma.stl_transform import ascii_surface


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class STLDirectionalTest(unittest.TestCase):
    def test_rejects_different_surroundings_in_a_prepared_study(self):
        geometry = EXAMPLES / "geometry/trapezoid.stl"
        _, triangles = decode_stl(geometry.read_bytes())
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            context = folder / "neighbors.stl"
            context.write_bytes(ascii_surface([tuple((x - 45, y, z) for x, y, z in face) for face in triangles]))
            study = folder / "study"
            prepare_stl_directions(Job.read(EXAMPLES / "box.toml"), geometry, study, [270, 90], 2, context=context)
            self.assertEqual(len(stl_study_cases(study)), 2)
            (study / "case-002" / CONTEXT_SURFACE).write_text("changed geometry")
            with self.assertRaisesRegex(ValueError, "surrounding geometry differs"):
                stl_study_cases(study)

    def test_opposite_winds_use_opposite_inlets_and_the_same_surface(self):
        job = Job.read(EXAMPLES / "box.toml")
        geometry = EXAMPLES / "geometry/trapezoid.stl"
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "study"
            with self.assertRaisesRegex(ValueError, "unique"):
                prepare_stl_directions(job, geometry, root, [270, 270], 2)
            self.assertFalse(root.exists())
            study = prepare_stl_directions(job, geometry, root, [270, 90], 2)
            for item, face in zip(study["cases"], ("(0 4 7 3)", "(1 2 6 5)"), strict=True):
                case = root / item["directory"]
                self.assertEqual(Job.read_case(case).wind.from_deg, item["wind_from_deg"])
                self.assertIn(f"inlet {{ type patch; faces ({face}); }}",
                              (case / "system/blockMeshDict").read_text())
                mesh = json.loads((case / "stl-mesh.json").read_text())
                self.assertEqual(mesh["canonical_sha256"], study["canonical_sha256"])
            self.assertEqual(study, json.loads((root / STL_STUDY_FILE).read_text()))

    def test_runner_resumes_completed_directions_and_checks_prepared_surface(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "study"
            prepare_stl_directions(Job.read(EXAMPLES / "box.toml"), EXAMPLES / "geometry/trapezoid.stl",
                                   root, [270, 90], 2)
            west, east = (case for case, _ in stl_study_cases(root))
            (west / "log.foamToVTK.inlet").touch()
            with (patch("windforma.stl_directional.summarize_stl", return_value={"wind_from_deg": 270}) as report,
                  patch("windforma.stl_directional.run_stl_mesh") as prepare,
                  patch("windforma.stl_directional.stl_mesh_report", return_value={"wall_layer_coverage": None}),
                  patch("windforma.stl_directional.solve_stl", return_value={"wind_from_deg": 90}) as solve):
                result = run_stl_directions(root, None)
                self.assertEqual([item["wind_from_deg"] for item in result], [270, 90])
                report.assert_called_once_with(west)
                prepare.assert_called_once_with(east, None)
                solve.assert_called_once_with(east, None)
            (east / "constant/triSurface/building.stl").write_text("modified")
            with self.assertRaisesRegex(ValueError, "normalized STL differs"):
                run_stl_directions(root, None)
