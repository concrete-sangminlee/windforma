from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from windforma.workspace import (
    PAGE_SIZE, case_folders, is_case_file, read_report, render_case, render_numerical_checks, render_wall_layer_checks,
    render_workspace, scan_cases,
)
from windforma.workspace_setup import setup_job, setup_name
from windforma.workspace_view import pressure_preview


class WorkspaceTests(unittest.TestCase):
    def test_case_scan_skips_an_inaccessible_sibling(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            readable = root / "example"
            unreadable = root / "protected"
            readable.mkdir()
            unreadable.mkdir()
            (readable / "inputs.json").write_text("{}")

            def check(path):
                if path.parent == unreadable:
                    raise PermissionError(path)
                return is_case_file(path)

            with patch("windforma.workspace.is_case_file", side_effect=check):
                self.assertEqual(case_folders(root), [readable])

    def test_case_names_support_international_letters_and_normalize_composed_forms(self):
        for name, expected in (("  Cafe\u0301-東京  ", "Café-東京"), ("दिल्ली-45", "दिल्ली-45"),
                               ("서울_270", "서울_270"), ("𠀀" * 63, "𠀀" * 63)):
            self.assertEqual(setup_name({"name": name}), expected)
        for name in ("東京/北京", "Tower\\building", "a\u202eb", "-a", "𠀀" * 64):
            with self.assertRaisesRegex(ValueError, "Case name"):
                setup_name({"name": name})

    def test_pressure_preview_preserves_spaced_samples_and_first_extrema(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "pressure.csv"
            cp = [0, -8, 2, -8, 4, 5, 6, 9]
            raw = "x_m,y_m,z_m,area_x_m2,area_y_m2,area_z_m2,cp\n"
            raw += "\n".join(f"{x},0,0,0,2,0,{value}" for x, value in enumerate(cp))
            path.write_text(raw, encoding="utf-8")
            with patch("windforma.workspace_view.PREVIEW_TRIANGLES", 3):
                preview = pressure_preview(path, (0, 0, 0), 1)
                self.assertEqual(preview["sample_count"], 8)
                self.assertEqual(preview["cp_range"], (-8, 9))
                self.assertEqual([row[0] for row in preview["samples"]], [0, 1, 2, 5, 7])
                minimum = preview["extrema"]["minimum"]
                self.assertEqual(minimum, {"sample_index": 1, "data_row": 2, "centre_m": [1, 0, 0], "pressure_pa": None})
                maximum = preview["extrema"]["maximum"]
                self.assertEqual(maximum["data_row"], 8)
                self.assertEqual(preview["samples"][maximum["sample_index"]][-1], 9)
                path.write_text(raw.replace("4,0,0,0,2,0,4", "4,0,0,0,0,0,4"), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Invalid face data in pressure row 6"):
                    pressure_preview(path, (0, 0, 0), 1)

    def test_pressure_extrema_keep_original_coordinates_and_pressure_for_equal_faces(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "pressure.csv"
            path.write_text("pressure_pa,cp,y_m,x_m,z_m,area_z_m2,area_y_m2,area_x_m2\n"
                            "\n-130.71,-0.5,11.3456789,-5.9876543,4,1,0,0\n"
                            "-130.71,-0.5,15,6,8,1,0,0\n", encoding="utf-8")
            preview = pressure_preview(path, (3, 4, 5), 36)
            self.assertEqual(preview["extrema"]["minimum"], preview["extrema"]["maximum"])
            self.assertEqual(preview["extrema"]["minimum"], {
                "sample_index": 0, "data_row": 1, "centre_m": [-5.9876543, 11.3456789, 4], "pressure_pa": -130.71,
            })

    def test_wall_layer_checks_use_actual_face_and_cell_coverage(self):
        coverage = {"requested_layer_cells": 615, "retained_layer_cells": 149,
                    "cell_coverage_percent": 24.2276, "last_reported_face_coverage_percent": 45.8537}
        mesh = {"wall_layer_coverage": coverage}
        page = render_wall_layer_checks(mesh)
        self.assertEqual(page, render_wall_layer_checks({"mesh": mesh}))
        self.assertIn("149", page)
        self.assertIn("24.2<small>%</small>", page)
        self.assertIn("45.9<small>%</small>", page)
        self.assertEqual(render_wall_layer_checks({}), "")

    def test_transient_cases_have_their_own_state_and_model_time(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            case = root / "transient"
            case.mkdir()
            (case / "inputs.json").write_text("{}")
            (case / "summary.json").write_text('{"schema_version":1,"screening_status":"screening_checks_passed"}')
            (case / "transient-plan.json").write_text(
                '{"schema_version":1,"kind":"transient_urans_plan","time_step_s":0.002,'
                '"duration_s":0.64,"steps":320}'
            )
            self.assertIn("Awaiting transient results", render_workspace(root, status="transient_pending"))
            page = render_case(root, case.name)
            self.assertIn("0.002<small>s</small>", page)
            self.assertNotIn("Numerical checks passed", page)
            (case / "transient-summary.json").write_text(
                '{"schema_version":1,"kind":"transient_urans_execution","sample_count":320,'
                '"plan":{"time_step_s":0.002,"duration_s":0.64,"steps":320}}'
            )
            page = render_case(root, case.name)
            self.assertIn("Transient run complete", page)
            self.assertIn("Saved load samples", page)
            self.assertIn("Transient run summary", page)

    def test_case_states_and_escaping(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, report, content in (
                ("<checked>", "stl-summary.json", '{"schema_version":1,"quality":{"status":"screening_checks_passed"}}'),
                ("abl", "abl-summary.json", '{"schema_version":1,"screening_status":"review_needed"}'),
                ("bad", "summary.json", "{"),
                ("mesh", "stl-checked-mesh.json", "{}"),
                ("ready", "stl-mesh.json", "{}"),
                ("unknown", "other.json", "{}"),
            ):
                folder = root / name
                folder.mkdir()
                (folder / "inputs.json").write_text("{}", encoding="utf-8")
                (folder / report).write_text(content, encoding="utf-8")
            (root / "not-a-case").mkdir()
            self.assertEqual([entry.status for entry in scan_cases(case_folders(root))],
                             ["passed", "review", "unavailable", "meshed", "prepared", "prepared"])
            page = render_workspace(root)
            self.assertIn("&lt;checked&gt;", page)
            self.assertNotIn("<checked>", page)
            self.assertNotIn("not-a-case", page)
            self.assertIsNone(render_case(root, "../escape"))
            self.assertIsNone(render_case(root, "not-a-case"))
            filtered = render_workspace(root, "  ABL ", "review")
            self.assertIn("1 / 6 cases", filtered)
            self.assertIn('href="/case?name=abl&amp;q=', filtered)
            self.assertNotIn('href="/case?name=mesh"', filtered)
            self.assertIn("No cases match the filters", render_workspace(root, "<other>"))

    def test_pagination_keeps_the_filter_and_clamps_a_missing_page(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index in range(PAGE_SIZE + 1):
                folder = root / f"case-{index:03d}"
                folder.mkdir()
                (folder / "inputs.json").touch()
                (folder / "summary.json").write_text('{"schema_version":1,"screening_status":"screening_checks_passed"}')
            with patch("windforma.workspace.read_report", wraps=read_report) as read:
                first = render_workspace(root, "case-")
                self.assertEqual(read.call_count, PAGE_SIZE)
            with patch("windforma.workspace.read_report", wraps=read_report) as read:
                render_workspace(root, "case-040", status="passed")
                self.assertEqual(read.call_count, 1)
            self.assertEqual(first.count('<th scope="row">'), PAGE_SIZE)
            self.assertIn('href="/?q=case-&amp;page=2" rel="next"', first)
            last = render_workspace(root, "case-", page=99)
            self.assertEqual(last.count('<th scope="row">'), 1)
            self.assertIn('href="/case?name=case-040&amp;q=case-&amp;page=2"', last)
            self.assertNotIn('rel="next"', last)

    def test_case_details_use_mesh_and_load_units(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "서풍 + 270°"
            folder.mkdir()
            (folder / "inputs.json").write_text("{}", encoding="utf-8")
            (folder / "stl-summary.json").write_text('''{
                "schema_version": 1,
                "quality": {"status": "screening_checks_passed"},
                "wind_from_deg": 270,
                "mesh": {"mesh_quality": {"cells": 12345}},
                "force_n": {"along_wind": 123456},
                "base_moment_nm": {"overturning_resultant": 1234000}
            }''', encoding="utf-8")
            page = render_case(root, folder.name)
            self.assertIn("270.0<small>°</small>", page)
            self.assertIn("12,345", page)
            self.assertIn("123.46<small>kN</small>", page)
            self.assertIn("1,234.00<small>kN·m</small>", page)

    def test_numerical_diagnostics_separate_failed_thresholds(self):
        report = {"quality": {"last_initial_residuals": {"p": 0.01, "Ux": 0.00001},
                              "residual_limit": 0.0001, "load_window_samples": 20,
                              "required_load_window_samples": 20}}
        checks = render_numerical_checks(report)
        self.assertIn("≤ 0.0001", checks)
        self.assertIn('<span class="status review">Review</span>', checks)
        self.assertIn('<span class="status passed">Pass</span>', checks)
        self.assertEqual(render_numerical_checks({"quality": {"status": "review_required"}}), "")

    def test_setup_uses_the_existing_job_validation(self):
        values = {"name": "검증-01", "width_m": "20", "depth_m": "15", "height_m": "40",
                  "from_deg": "0", "reference_speed_m_s": "25", "reference_height_m": "10",
                  "roughness_length_m": ".1"}
        name, job = setup_job(values)
        self.assertEqual(name, "검증-01")
        self.assertEqual(job.wind.direction, (0, -1))
        self.assertEqual(job.wind.reference_speed_m_s, 25)
        _, field_conditions = setup_job({**values, "air_density_kg_m3": "1.02", "ground_roughness_length_m": "0.25"})
        self.assertEqual(field_conditions.wind.dynamic_pressure_pa, 318.75)
        self.assertEqual(field_conditions.wind.effective_ground_roughness_length_m, 0.25)
        self.assertEqual(field_conditions.wind.roughness_length_m, 0.1)
        _, domain = setup_job({**values, "upstream_h": "3.5", "lateral_h": "4", "above_roof_h": "2.5"})
        self.assertEqual((domain.domain.upstream_h, domain.domain.downstream_h, domain.domain.lateral_h,
                          domain.domain.above_roof_h), (3.5, 15, 4, 2.5))
        _, tuned = setup_job({**values, "cells_per_height": "5", "iterations": "125", "ranks": "2"})
        self.assertEqual((tuned.solver.cells_per_height, tuned.solver.iterations, tuned.solver.ranks), (5, 125, 2))
        with self.assertRaisesRegex(ValueError, "MPI ranks"):
            setup_job({**values, "ranks": "2.5"})
        _, tabulated = setup_job({**values, "inlet_csv": "height_m,mean_speed_m_s,k_m2_s2\r\n20,30,2\r\n5,15,1"})
        self.assertEqual(tabulated.wind.inlet_velocity_profile, ((5, 15), (20, 30)))
        self.assertEqual(tabulated.wind.inlet_tke_profile, ((5, 1), (20, 2)))
        with self.assertRaisesRegex(ValueError, "measured inlet profile CSV"):
            setup_job({**values, "inlet_csv": "height,wind\n5,25\n10,30"})
        with self.assertRaisesRegex(ValueError, "wind.from_deg"):
            setup_job({**values, "from_deg": "360"})
        with self.assertRaisesRegex(ValueError, "Case name"):
            setup_job({**values, "name": "../outside"})
