import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from windforma.pressure_benchmark import (DATA, FACADES, baseline_predictions, evaluate,
                                         prediction_csv, read_predictions, read_split, surface_targets)
from windforma.workspace_benchmark import benchmark_view


class PressureBenchmarkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def test_case_partition_and_whole_geometry_direction_holdout(self):
        spec = read_split()
        self.assertIn("Apache License", (DATA / "LICENSE").read_text())
        self.assertIn("case_id", (DATA / "README.md").read_text())
        self.assertEqual([c["id"] for c in spec["cases"] if c["split"] == "test"], ["d-225", "d-675", "e-225", "e-675"])
        self.assertEqual(len([c for c in spec["cases"] if c["split"] == "train"]), 9)
        for change in ("geometry", "rotated", "angle", "duplicate"):
            data = json.loads((DATA / "split.json").read_bytes())
            if change == "geometry":
                data["geometries"]["d"] = data["geometries"]["a"]
            elif change == "rotated":
                data["geometries"]["d"] = {"width_m": 16, "depth_m": 20}
            elif change == "angle":
                data["cases"][-1]["from_deg"] = 45
            else:
                data["cases"][-1]["id"] = data["cases"][0]["id"]
            (self.temp / "split.json").write_text(json.dumps(data))
            with self.subTest(change=change), self.assertRaises(ValueError):
                read_split(self.temp)

    def test_predictions_never_require_test_labels_and_reject_changed_training_pressure(self):
        spec = read_split()
        folder = self.temp / "faces"
        folder.mkdir()
        for file in ("split.json", "native.json"):
            shutil.copyfile(DATA / file, self.temp / file)
        for case in spec["cases"]:
            if case["split"] == "train":
                name = case["id"] + ".csv"
                shutil.copyfile(DATA / "faces" / name, folder / name)
        self.assertEqual(baseline_predictions(self.temp), baseline_predictions())
        with (folder / "a-000.csv").open("a") as out:
            out.write("\n")
        with self.assertRaisesRegex(ValueError, "receipt"):
            baseline_predictions(self.temp)

    def test_area_weighted_native_mean_and_spatial_range(self):
        faces = self.temp / "faces"
        faces.mkdir()
        path = faces / "a-000.csv"
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("facade", "area_m2", "cp"))
            for patch in FACADES:
                writer.writerows(((patch, 1, -2), (patch, 3, 2)))
        receipt = {"faces_sha256": sha256(path.read_bytes()).hexdigest()}
        self.assertEqual(surface_targets(self.temp, "a-000", receipt)["roof"],
                         {"cp_area_weighted": 1, "cp_min": -2, "cp_max": 2})

    def test_external_submission_scoring_reproduces_baseline_and_perfect_native_score(self):
        report = evaluate()
        path = self.temp / "predictions.csv"
        path.write_text(prediction_csv(baseline_predictions()))
        self.assertEqual(evaluate(predictions=path)["metrics"], report["metrics"])
        exact = {name: {} for name in report["test_ids"]}
        for row in report["rows"]:
            exact[row["case_id"]][row["facade"]] = row["native"]
        path.write_text(prediction_csv(exact))
        self.assertTrue(all(v == 0 for metric in evaluate(predictions=path)["metrics"].values() for v in metric.values()))
        self.assertEqual(len(report["rows"]), 20)
        for target, expected in (("cp_area_weighted", 0.03145508232807529), ("cp_min", 0.08766150824603429),
                                 ("cp_max", 0.06950859932859588)):
            self.assertAlmostEqual(report["metrics"][target]["mae"], expected, places=10)

    def test_reject_invalid_or_incomplete_prediction_csv(self):
        content = prediction_csv(baseline_predictions()).splitlines()
        name, patch, *_ = content[1].split(",")
        invalid = [content[:-1], content + [content[1]], [content[0], f"{name},{patch},NaN,0,1", *content[2:]],
                   [content[0], f"{name},{patch},9,0,1", *content[2:]], [content[0], "a-000,east,0,0,0", *content[2:]]]
        for rows in invalid:
            path = self.temp / "invalid.csv"
            path.write_text("\n".join(rows))
            with self.assertRaises(ValueError):
                read_predictions(path, ["d-225", "d-675", "e-225", "e-675"])

    def test_inspector_selects_numeric_metric_and_rejects_unknown_case(self):
        page = benchmark_view("case=e-675&metric=cp_min")
        self.assertIn("Spatial minimum Cp · e-675", page)
        self.assertIn("Download predictions CSV", page)
        with self.assertRaises(ValueError):
            benchmark_view("case=a-000")
