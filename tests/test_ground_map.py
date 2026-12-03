import csv
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from windforma.abl_comparison import compare_profiles
from windforma.abl_drift import audit_profile_drift
from windforma.config import Job
from windforma.ground_map import FACES_FILE, FIELD_FILE, GroundMap, MAP_FILE, map_ground, terrain_identity
from windforma.workspace import render_ground_roughness


class GroundMapTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name)
        mesh = self.case / "constant/polyMesh"
        mesh.mkdir(parents=True)
        (self.case / FIELD_FILE).parent.mkdir()
        (mesh / "boundary").write_text("ground\n{\n type wall; nFaces 3;\n}\n")
        self.data = {"schema_version": 1, "source": "<regional survey>", "version": "A", "crs": "EPSG:32652",
                     "case_origin_en_m": [100, 200], "southwest_en_m": [100, 200], "cell_size_m": 10,
                     "case_to_grid_deg": 90, "z0_m_south_to_north": [[0.1, 0.3], [0.2, None]]}
        (self.case / "ground-centres.foam").write_text("nonuniform List<vector>\n3\n(\n(0 -10 0)\n(10 0 0)\n(0 0 0)\n)\n")

    def mapped(self):
        raw = json.dumps(self.data).encode()
        (self.case / MAP_FILE).write_bytes(raw)
        return map_ground(self.case, GroundMap.parse(raw), raw)

    def test_rotated_edge_faces_follow_native_order_and_receipt(self):
        terrain = self.mapped()
        self.assertEqual((terrain["ground_faces"], terrain["sampled_cells"]), (3, 3))
        with (self.case / FACES_FILE).open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([float(row["z0_m"]) for row in rows], [0.3, 0.2, 0.1])
        self.assertEqual([row["patch_face"] for row in rows], ["0", "1", "2"])
        self.assertIn("(\n0.3\n0.2\n0.1\n)", (self.case / FIELD_FILE).read_text())
        report = {"kind": "empty_abl", "ground_roughness": terrain}
        identity = terrain_identity(self.case, report)
        self.assertEqual(identity["field_sha256"], terrain["field_sha256"])
        page = render_ground_roughness(report)
        self.assertIn("&lt;regional survey&gt;", page)
        self.assertIn("No sampled face", page)
        self.assertNotIn("<regional survey>", page)
        for file, message in ((FIELD_FILE, "groundZ0"), (FACES_FILE, FACES_FILE), (MAP_FILE, MAP_FILE)):
            path = self.case / file
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValueError, message):
                terrain_identity(self.case, report)
            path.write_bytes(original)

    def test_reject_incomplete_coverage_before_publishing_field(self):
        for location, message in (("(20 0 0)", "outside"), ("(10 -10 0)", "masked"), ("(0 0 1)", "level ground")):
            with self.subTest(location=location):
                path = self.case / "ground-centres.foam"
                path.write_text("nonuniform List<vector>\n3\n(\n(0 0 0)\n" + location + "\n(0 0 0)\n)\n")
                with self.assertRaisesRegex(ValueError, message):
                    self.mapped()
                self.assertFalse((self.case / FACES_FILE).exists())
                self.assertFalse((self.case / FIELD_FILE).exists())

    def test_reject_geographic_degrees_bad_rows_and_invalid_values(self):
        for update in ({"crs": "EPSG:4326"}, {"z0_m_south_to_north": [[1], [1, 2]]},
                       {"case_origin_en_m": [True, 1]}, {"cell_size_m": 0}, {"version": ""},
                       {"z0_m_south_to_north": [[0]]}, {"z0_m_south_to_north": [[float("nan")]]}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                GroundMap.parse(json.dumps({**self.data, **update}).encode())

    def test_probes_bind_to_solved_map_and_scalar_cases_remain_readable(self):
        terrain = self.mapped()
        scalar = self.case / "scalar"
        scalar.mkdir()
        job = Job.read(Path(__file__).resolve().parents[1] / "examples/box.toml")
        inputs = json.dumps(asdict(job)).encode()
        base = {"kind": "empty_abl", "screening_status": "screening_checks_passed"}
        mapped = {**base, "ground_roughness": terrain}
        data = {"schema_version": 1, "kind": "empty_abl_probes", "iteration": job.solver.iterations,
                "inputs_sha256": sha256(inputs).hexdigest(), "samples": [{"xyz_m": [10, 0, 5], "station_fraction": .5,
                "velocity_xyz_m_s": [15, 0, 0], "k_m2_s2": 1, "epsilon_m2_s3": .1}]}
        for case, summary in ((scalar, base), (self.case, mapped)):
            (case / "inputs.json").write_bytes(inputs)
            (case / "abl-summary.json").write_text(json.dumps(summary))
            identity = terrain_identity(case, summary)
            probe = {**data, "ground_roughness_identity": identity} if identity else data
            (case / "probes.json").write_text(json.dumps(probe))
        for first, second in ((scalar, self.case), (self.case, scalar)):
            with self.assertRaisesRegex(ValueError, "ground roughness"):
                audit_profile_drift(first, second / "probes.json")
        args = (scalar, scalar / "probes.json", self.case, self.case / "probes.json")
        with self.assertRaisesRegex(ValueError, "ground map"):
            compare_profiles(*args)
        result = compare_profiles(*args, vary_ground_roughness=True)["ground_roughness"]
        self.assertEqual(result["candidate_map"]["map_sha256"], terrain["map_sha256"])
        self.assertIsNone(result["candidate_ground_roughness_length_m"])
