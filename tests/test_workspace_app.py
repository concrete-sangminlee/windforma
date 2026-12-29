from contextlib import redirect_stderr
from csv import DictReader
from dataclasses import asdict
from hashlib import sha256
from http.client import HTTPConnection
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from windforma import (
    desktop, foam_docker, rc_bars, rc_beams, rc_columns, rc_cutoffs, rc_joints, system_check, wind_combinations, workspace_bar_layout, workspace_beam_design, workspace_column_design,
    workspace_frame, workspace_joint_design, workspace_spectrum, workspace_suite, workspace_time_history,
)
from windforma.config import Job
from windforma.frame_analysis import MAX_LINES
from windforma.mesh import block_mesh
from windforma.runner import foam_command
from windforma.stl_mesh import background_mesh
from windforma.workspace import workspace_server
from windforma.accidental_torsion import KEY as TORSION_KEY
from windforma.load_combinations import DESIGN_KEY as COMBINATIONS_KEY, KEY as GRAVITY_KEY, combination_csv
from windforma.member_forces import KEY as MEMBERS_KEY, history_member_csv, member_csv, suite_member_csv
from windforma.seismic_design import (
    KEY as DESIGN_KEY, beam_bar_csv, beam_csv, column_bar_csv, column_csv, design_csv, joint_csv, spectrum_design_values,
)
from windforma.site_spectrum import SITE_KEY, site_spectrum
from windforma.spectrum_analysis import modes_csv, story_csv
from windforma.time_history import read_building
from windforma.workspace_example import (
    FRAME_LOADS, FRAME_MODEL, FRAME_RECORD, FRAME_SCHEDULE, GUST_HISTORY, GUST_RECORD, SEISMIC_MODEL, SEISMIC_RECORD, SEISMIC_RECORDS,
    SPECTRUM_RECORD, SUITE_DESIGN, SUITE_RECORD, SUITE_RECORDS, TOWER,
)
from windforma.workspace_members import MEMBER_FILE
from windforma.workspace_shell import mark_current, render_page, report_sheet, section_key
from windforma.workspace_static import STATIC_TYPES, static_asset
from windforma.workspace_surface import surface_scene

from test_time_history import pulse


RECORD = json.loads(FRAME_RECORD.read_bytes())
STORIES = [{"id": level["id"], "node_xyz_m": [-3.0, 0.0, level["z_m"]]} for level in RECORD["levels"]]
VALUES = {"lines_x": "-9, -3, 3", "lines_y": "-6.5 0 6.5", "young": "30", "poisson": "0.2", "column_x": "0.7",
          "column_y": "0.7", "beam_width": "0.4", "beam_depth": "0.7", "damping": "2", "ramp": "1.5", "duration": "6",
          "steps": "1200", "modes": "6", "drift_limit": "", **{f"mass_{i}": "216" for i in range(len(STORIES))}}
SYSTEM = {
    "openfoam": {"available": False, "mode": "native", "summary": "OpenFOAM not found", "launcher": "",
                 "native": {"available": False, "version": "", "missing_programs": ["simpleFoam"]},
                 "docker": {"installed": False, "running": False, "server_version": "", "image_present": False,
                            "image": foam_docker.IMAGE, "release": foam_docker.RELEASE}},
    "opensees": {"available": True, "version": "3.8.0.0", "numpy": "2.0", "summary": "OpenSeesPy 3.8.0.0"},
    "platform": {"system": "Linux", "release": "6", "machine": "x86_64", "python": "3.12", "executable": sys.executable,
                 "processors": 4},
    "packages": {"windforma": "0", "numpy": "2.0", "openseespy": "3.8.0.0", "shapely": "", "scipy": "", "pywebview": ""},
}
HISTORY_VALUES = {"stories": "3", "story_height": "3.5", "first_story_height": "4.5", "floor_mass": "150", "roof_mass": "",
                  "bays_x": "2", "bay_x": "6", "bays_y": "1", "bay_y": "7", "column_width": "0.5", "column_depth": "0.6",
                  "beam_width": "0.3", "beam_depth": "0.5", "youngs_modulus": "30", "scale_x": "1.2", "scale_y": "",
                  "damping": "5", "gravity": "include", "gravity_factor": "1", "motion": "sample", "drift_limit": "2"}
BEAM_FORM = {"concrete_strength": "40", "rebar_yield": "500", "stirrup_yield": "400", "bar_centre": "60"}
HAS_OPENSEES = find_spec("numpy") is not None and find_spec("openseespy") is not None
INLINE_SCRIPT = re.compile(r'<script(?![^>]*\bsrc=)(?![^>]*type="application/json")')


class Workspace:
    def __init__(self, root):
        self.server = workspace_server(Path(root), 0, "native")
        self.thread = Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.quiet = patch("windforma.workspace.WorkspaceHandler.log_message")
        self.quiet.start()
        self.thread.start()
        return self

    def __exit__(self, *details):
        self.quiet.stop()
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()

    def post(self, path, fields, files=()):
        boundary = "windforma-test-boundary"
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode() for key, value in fields.items()]
        parts += [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
                  f'Content-Type: application/octet-stream\r\n\r\n'.encode() + raw + b"\r\n" for key, filename, raw in files]
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        host = f"127.0.0.1:{self.server.server_port}"
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=120)
        try:
            connection.request("POST", path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}",
                                                    "Origin": f"http://{host}", "Host": host})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def token(self, path):
        return re.search(r'name="token" value="([^"]+)"', self.get(path)[2].decode())[1]

    def get(self, path):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()


class ShellTests(unittest.TestCase):
    def test_every_page_shares_the_shell_and_marks_its_section(self):
        page = render_page("Cases <1>", "<p>body</p>")
        self.assertIn("<title>Cases &lt;1&gt; · Windforma</title>", page)
        for expected in ('id="workspace-main"', "data-command-palette", "data-theme-toggle", "data-engine-status"):
            self.assertIn(expected, page)
        self.assertNotIn("aria-current", page)
        self.assertEqual(section_key("/example/frame-analysis"), section_key("/frame-analysis"))
        marked = mark_current(page, "/example/frame-analysis")
        self.assertEqual(marked.count('aria-current="page"'), 1)
        self.assertRegex(marked, r'data-nav="frame"[^>]*aria-current="page"|aria-current="page"[^>]*data-nav="frame"')
        self.assertRegex(mark_current(page, "/case"), r'data-nav="cases"[^>]*aria-current="page"')

    def test_report_sheet_names_the_software_the_record_and_who_signs(self):
        sheet = report_sheet("Analysis <1>", ("OpenSees 3.8.0", "OpenFOAM build <b>"), "record <2>.json", "ab" * 32)
        self.assertIn("<dt>Analysis</dt><dd>Analysis &lt;1&gt;</dd>", sheet)
        self.assertRegex(sheet, r"<dt>Software</dt><dd>Windforma[^<·]*· OpenSees 3\.8\.0 · OpenFOAM build &lt;b&gt;</dd>")
        self.assertIn(f'record &lt;2&gt;.json · SHA-256 <code>{"ab" * 32}</code>', sheet)
        self.assertIn("<dt>Printed</dt><dd data-printed></dd>", sheet)
        for signer in ("Prepared by", "Checked by", "Date"):
            self.assertIn(f"<dt>{signer}</dt><dd></dd>", sheet)
        self.assertNotIn(' style="', sheet)

    def test_every_registered_asset_is_packaged(self):
        for name in STATIC_TYPES:
            self.assertTrue(static_asset(name)[0], name)


class ServerTests(unittest.TestCase):
    def test_pages_obey_the_content_security_policy_and_expose_engine_state(self):
        paths = ["/", "/system", "/new", "/new-stl", "/example", "/example/frame-analysis", "/example/building-response",
                 "/example/structural-import", "/wind-design", "/validation", "/pressure-benchmark", "/wind-record", "/studies",
                 "/time-history", "/example/time-history", "/example/time-history-suite", "/example/response-spectrum",
                 "/example/gust-history"]
        with TemporaryDirectory() as root, patch("windforma.workspace.describe", return_value=SYSTEM), Workspace(root) as workspace:
            for path in paths:
                with self.subTest(path=path):
                    status, headers, body = workspace.get(path)
                    page = body.decode()
                    self.assertEqual(status, 200)
                    self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
                    self.assertNotIn(' style="', page)
                    self.assertIsNone(INLINE_SCRIPT.search(page))
                    self.assertIn('class="app-sidebar"', page)
            status, _, body = workspace.get("/missing-page")
            self.assertEqual(status, 404)
            self.assertIn('class="app-sidebar"', body.decode())
            status, _, body = workspace.get("/system.json")
            self.assertEqual(json.loads(body), {"openfoam": {"available": False, "summary": "OpenFOAM not found"},
                                                "opensees": {"available": True, "summary": "OpenSeesPy 3.8.0.0"}})
            (Path(root) / "box").mkdir()
            (Path(root) / "box" / "inputs.json").write_text("{}")
            status, _, body = workspace.get("/cases.json")
            self.assertEqual(json.loads(body), [{"label": "box", "url": "/case?name=box", "group": "Case"}])

    def test_live_status_routes_answer_when_nothing_runs(self):
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            status, headers, body = workspace.get("/activity.json")
            self.assertEqual((status, headers["Content-Type"], json.loads(body)), (200, "application/json; charset=utf-8", {}))
            for path in ("/analysis-progress", f"/analysis-progress?id={'a' * 32}", "/analysis-progress?id=a&id=b",
                         "/analysis-progress?id=../../etc"):
                with self.subTest(path=path):
                    status, _, body = workspace.get(path)
                    self.assertEqual((status, json.loads(body)), (200, {"state": "idle"}))
            self.assertEqual(workspace.get("/analysis-progress?a=1&b=2&c=3&d=4&e=5")[0], 400)
            for path in ("/solve-status?name=missing&since=later", "/solve-status?name=missing&since=1&since=2",
                         "/solve-status?name=missing&since=-1", f"/solve-status?name=missing&since={'9' * 13}"):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], 400)
            self.assertEqual(workspace.get("/solve-status?name=missing&since=12")[0], 404)
            page = workspace.get("/")[2].decode()
            self.assertIn('data-activity="/activity.json" hidden', page)
            setup = workspace.get("/time-history")[2].decode()
            for expected in ('data-analysis-progress="/analysis-progress"', '<input type="hidden" name="progress">',
                             "data-analysis-sheet", "data-run-manual", 'role="progressbar"', "<span data-run-phase>Live</span> · OpenSees"):
                self.assertIn(expected, setup)
            self.assertNotIn("charts.js", setup[setup.index("data-analysis-sheet"):])

    def test_example_serves_its_surface_and_frame_analysis(self):
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            status, _, body = workspace.get("/surface?name=tower&example=1")
            scene = json.loads(body)
            self.assertEqual(status, 200)
            self.assertEqual([part["id"] for part in scene["parts"]], ["building", "context", "context-samples"])
            status, _, body = workspace.get("/example/frame-analysis?data=1")
            self.assertEqual((status, body), (200, FRAME_RECORD.read_bytes()))
            status, headers, body = workspace.get("/example/frame-analysis?file=frame-history.csv")
            self.assertEqual(status, 200)
            self.assertIn("frame-history.csv", headers["Content-Disposition"])
            self.assertEqual(len(body.decode().splitlines()), 1 + len(RECORD["time_s"]) * len(RECORD["levels"]))
            self.assertEqual(workspace.get("/example/frame-analysis?file=frame-model.json")[2], FRAME_MODEL.read_bytes())
            status, headers, body = workspace.get("/example/frame-analysis?file=load-combinations.csv")
            self.assertEqual((status, body.decode()), (200, wind_combinations.combination_csv(RECORD)))
            self.assertIn("load-combinations.csv", headers["Content-Disposition"])
            status, headers, body = workspace.get("/example/frame-analysis?file=beam-design.csv")
            self.assertEqual((status, body.decode()),
                             (200, rc_beams.design_csv(RECORD["members"]["beams"], RECORD[rc_beams.KEY])))
            self.assertIn("beam-design.csv", headers["Content-Disposition"])
            status, headers, body = workspace.get("/example/frame-analysis?file=column-design.csv")
            self.assertEqual((status, body.decode()),
                             (200, rc_columns.design_csv(RECORD["members"]["columns"], RECORD[rc_columns.KEY])))
            self.assertIn("column-design.csv", headers["Content-Disposition"])
            status, headers, body = workspace.get("/example/frame-analysis?file=joint-design.csv")
            self.assertEqual((status, body.decode()),
                             (200, rc_joints.design_csv(RECORD["members"]["columns"], RECORD[rc_joints.KEY])))
            self.assertIn("joint-design.csv", headers["Content-Disposition"])
            for filename, kind, key, table in (("beam-bars.csv", "beams", rc_beams.KEY, rc_bars.beam_csv),
                                               ("column-bars.csv", "columns", rc_columns.KEY, rc_bars.column_csv)):
                status, headers, body = workspace.get(f"/example/frame-analysis?file={filename}")
                self.assertEqual((status, body.decode()), (200, table(RECORD["members"][kind], RECORD[key], RECORD[rc_bars.KEY])))
                self.assertIn(filename, headers["Content-Disposition"])
            page = workspace.get("/example/frame-analysis")[2].decode()
            for expected in ('aria-labelledby="combinations-heading"', "Member forces with gravity loads",
                             'href="/example/frame-analysis?file=load-combinations.csv"',
                             "Member forces under every load combination", "Gravity loads · passed",
                             'aria-labelledby="beams-heading"', 'href="/example/frame-analysis?file=beam-design.csv"',
                             "Required reinforcement of every beam", "Beam design strength · passed",
                             'aria-labelledby="columns-heading"', 'href="/example/frame-analysis?file=column-design.csv"',
                             "Required reinforcement of every column", "Column design strength · passed",
                             'aria-labelledby="joints-heading"', 'href="/example/frame-analysis?file=joint-design.csv"',
                             "Check of every beam-column joint", "Joint design strength · passed"):
                self.assertIn(expected, page)
            self.assertLess(page.index('id="combinations-heading"'), page.index('id="beams-heading"'))
            self.assertLess(page.index('id="beams-heading"'), page.index('id="checks-heading"'))
            self.assertEqual(workspace.get("/example/frame-analysis?file=inputs.json")[0], 400)
            self.assertEqual(workspace.get("/frame-analysis?name=tower&result=" + "0" * 64)[0], 404)


    def test_result_pages_print_the_fingerprint_of_the_record_they_offer(self):
        history = workspace_time_history
        pages = (("/example/time-history", history.RECORD, "OpenSees earthquake time history", "OpenSees"),
                 ("/example/gust-history", history.RECORD, "OpenSees gust time history", "OpenFOAM build"),
                 ("/example/time-history-suite", history.SUITE_RECORD, "OpenSees earthquake record suite", "OpenSees"),
                 ("/example/response-spectrum", workspace_spectrum.RECORD, "OpenSees response spectrum analysis", "OpenSees"),
                 ("/example/frame-analysis", workspace_frame.RECORD, "OpenSees frame analysis", "OpenFOAM build"))
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            for path, record, analysis, solver in pages:
                with self.subTest(path=path):
                    page = workspace.get(path)[2].decode()
                    digest = sha256(workspace.get(f"{path}?file={record}")[2]).hexdigest()
                    self.assertIn(f"{record} · SHA-256 <code>{digest}</code>", page)
                    self.assertIn(f"<dt>Analysis</dt><dd>{analysis}</dd>", page)
                    self.assertRegex(page, rf"<dt>Software</dt><dd>Windforma[^<]*{solver} [^<]+</dd>")
                    self.assertEqual(page.count(" data-print>"), 1)
                    self.assertEqual(page.count('class="report-sheet"'), 1)
            history_page = workspace.get("/example/time-history")[2].decode()
            self.assertIn('<p class="stage-caption" data-frame-caption></p>', history_page)
            self.assertIn('<p class="screen-only">Click any history', history_page)
            self.assertIn('<section class="diagnostics screen-only" aria-labelledby="next-heading">', history_page)

    def test_examples_serve_their_time_histories(self):
        history = workspace_time_history
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            status, _, body = workspace.get("/example/time-history")
            page = body.decode()
            self.assertEqual(status, 200)
            for expected in ('data-frame="/example/time-history?data=1"', "What the result says", "Peak ground acceleration",
                             "All verification checks passed", "it is not a design motion", 'data-chart="spectrum"'):
                self.assertIn(expected, page)
            self.assertEqual(workspace.get("/example/time-history?data=1")[2], SEISMIC_RECORD.read_bytes())
            status, headers, body = workspace.get(f"/example/time-history?file={history.HISTORY}")
            record = json.loads(SEISMIC_RECORD.read_bytes())
            self.assertIn(history.HISTORY, headers["Content-Disposition"])
            self.assertEqual(len(body.decode().splitlines()), 1 + len(record["time_s"]) * len(record["levels"]))
            self.assertEqual(workspace.get(f"/example/time-history?file={history.MODEL}")[2], SEISMIC_MODEL.read_bytes())
            status, headers, body = workspace.get(f"/example/time-history?file={MEMBER_FILE}")
            self.assertEqual((status, body.decode()), (200, history_member_csv(json.loads(SEISMIC_RECORD.read_bytes()))))
            self.assertIn(MEMBER_FILE, headers["Content-Disposition"])
            self.assertEqual(workspace.get(f"/example/gust-history?file={MEMBER_FILE}")[0], 400)
            for axis, source in SEISMIC_RECORDS.items():
                self.assertEqual(workspace.get(f"/example/time-history?file={history.GROUND[axis]}")[2], source.read_bytes())
            gust = workspace.get("/example/gust-history")[2].decode()
            self.assertIn("Peak gust load", gust)
            self.assertNotIn('data-chart="spectrum"', gust)
            self.assertEqual(workspace.get("/example/gust-history?data=1")[2], GUST_HISTORY.read_bytes())
            self.assertEqual(workspace.get(f"/example/gust-history?file={history.WIND}")[2], GUST_RECORD.read_bytes())
            for path, expected in ((f"/example/time-history?file={history.WIND}", 400), ("/example/time-history?file=inputs.json", 400),
                                   ("/example/gust-history?data=2", 400), ("/time-history?result=" + "0" * 64, 404),
                                   ("/time-history?result=..", 400), ("/time-history?other=1", 400),
                                   (f"/gust-history?name=tower&result={'0' * 64}&gust={'0' * 64}", 404)):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], expected)
            setup = workspace.get("/time-history")[2].decode()
            for expected in ("1 · Building", "2 · Frame", "3 · Weight of the floors", "4 · Ground motion", "5 · Damping, gravity and check", 'name="gravity"', "Weight of the building (P-Δ)", 'enctype="multipart/form-data"'):
                self.assertIn(expected, setup)
            status, _, body = workspace.post("/time-history", {**HISTORY_VALUES, "stories": "0", "token": workspace.token("/time-history")})
            self.assertEqual(status, 422)
            self.assertIn("whole number from 1 to 80", body.decode())
            self.assertIn('name="story_height" type="number" step="any" required value="3.5"', body.decode())
            self.assertEqual(workspace.post("/time-history", {**HISTORY_VALUES, "token": "wrong"})[0], 403)
            status, _, _ = workspace.post("/gust-history", {"name": "missing", "result": "0" * 64, "source": "sample", "drift_limit": "",
                                                            "token": workspace.token("/time-history")})
            self.assertEqual(status, 404)

    def test_bundled_record_suite_serves_its_summary_and_files(self):
        history = workspace_time_history
        summary = json.loads(SUITE_RECORD.read_bytes())
        base = "/example/time-history-suite"
        with TemporaryDirectory() as root, patch("windforma.workspace.describe", return_value=SYSTEM), Workspace(root) as workspace:
            status, _, body = workspace.get(base)
            page = body.decode()
            self.assertEqual(status, 200)
            for expected in ("<title>Record suite · Windforma</title>", "Ten-story frame in seven synthetic earthquakes",
                             f'data-suite="{base}?data=1"', "Try your own records", "/suite-view.js?v="):
                self.assertIn(expected, page)
            self.assertNotIn("/time-history?suite=", page)
            self.assertEqual(workspace.get(f"{base}?data=1")[2], SUITE_RECORD.read_bytes())
            self.assertEqual(workspace.get(f"{base}?file={history.SUITE_RECORD}")[2], SUITE_RECORD.read_bytes())
            self.assertEqual(workspace.get(f"{base}?file={history.MODEL}")[2], SEISMIC_MODEL.read_bytes())
            status, headers, body = workspace.get(f"{base}?file={history.SUITE_STORIES}")
            self.assertIn(history.SUITE_STORIES, headers["Content-Disposition"])
            self.assertTrue(headers["Content-Type"].startswith("text/csv"))
            self.assertEqual(len(body.decode().splitlines()), 1 + 8 * len(summary["levels"]))
            status, headers, body = workspace.get(f"{base}?file=design-values.csv")
            self.assertIn("design-values.csv", headers["Content-Disposition"])
            self.assertEqual(body.decode(), design_csv(summary))
            self.assertIn(f'href="{base}?file=design-values.csv"', page)
            for filename, content in ((MEMBER_FILE, suite_member_csv(summary, summary[DESIGN_KEY])),
                                      (workspace_spectrum.COMBINATION_FILE, combination_csv(summary, summary[DESIGN_KEY])),
                                      (workspace_beam_design.FILE, beam_csv(summary)), (workspace_column_design.FILE, column_csv(summary)),
                                      (workspace_joint_design.FILE, joint_csv(summary))):
                status, headers, body = workspace.get(f"{base}?file={filename}")
                self.assertEqual(status, 200)
                self.assertIn(filename, headers["Content-Disposition"])
                self.assertTrue(headers["Content-Type"].startswith("text/csv"))
                self.assertEqual(body.decode(), content)
                self.assertIn(f'href="{base}?file={filename}"', page)
            for path, expected in ((f"{base}?file=inputs.json", 400), (f"{base}?data=2", 400), (f"{base}?record=1", 400),
                                   (f"{base}?file={history.MODEL}&data=1", 400), ("/time-history?suite=" + "0" * 64, 404),
                                   ("/time-history?suite=..", 400), (f"/time-history?suite={'0' * 64}&record=1", 404)):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], expected)
            setup = workspace.get("/time-history")[2].decode()
            for expected in ('href="/example/time-history-suite"', 'name="suite_scaling"', 'name="record_x" multiple'):
                self.assertIn(expected, setup)
            self.assertNotIn("Saved record suites", setup)

    def test_bundled_response_spectrum_serves_its_record_and_files(self):
        spectrum = workspace_spectrum
        record = json.loads(SPECTRUM_RECORD.read_bytes())
        base = "/example/response-spectrum"
        with TemporaryDirectory() as root, patch("windforma.workspace.describe", return_value=SYSTEM), Workspace(root) as workspace:
            status, _, body = workspace.get(base)
            page = body.decode()
            self.assertEqual(status, 200)
            for expected in ("<title>Response spectrum analysis · Windforma</title>", "Ten-story frame under a design spectrum",
                             f'data-spectrum="{base}?data=1"', f'data-frame="{base}?data=1"', "Try your own building",
                             "/spectrum-view.js?v=", "/frame-view.js?v=", 'data-nav="history" aria-current="page"'):
                self.assertIn(expected, page)
            self.assertNotIn("/response-spectrum?result=", page)
            self.assertEqual(workspace.get(f"{base}?data=1")[2], SPECTRUM_RECORD.read_bytes())
            self.assertEqual(workspace.get(f"{base}?file={spectrum.RECORD}")[2], SPECTRUM_RECORD.read_bytes())
            self.assertEqual(workspace.get(f"{base}?file={spectrum.MODEL}")[2], SEISMIC_MODEL.read_bytes())
            for filename, content in ((spectrum.STORIES, story_csv(record)), (spectrum.MODES, modes_csv(record)),
                                      (spectrum.DESIGN_FILE, design_csv(record)),
                                      (MEMBER_FILE, member_csv(record, record[DESIGN_KEY])),
                                      (workspace_spectrum.COMBINATION_FILE, combination_csv(record, record[DESIGN_KEY])),
                                      (workspace_beam_design.FILE, beam_csv(record)), (workspace_column_design.FILE, column_csv(record)),
                                      (workspace_joint_design.FILE, joint_csv(record))):
                status, headers, body = workspace.get(f"{base}?file={filename}")
                self.assertEqual(status, 200)
                self.assertIn(filename, headers["Content-Disposition"])
                self.assertTrue(headers["Content-Type"].startswith("text/csv"))
                self.assertEqual(body.decode(), content)
                self.assertIn(f'href="{base}?file={filename}"', page)
            for path, expected in ((f"{base}?file=inputs.json", 400), (f"{base}?data=2", 400), (f"{base}?record=1", 400),
                                   (f"{base}?file={spectrum.MODEL}&data=1", 400), (f"{base}?file=ground-motion-x.csv", 400),
                                   ("/response-spectrum?result=" + "0" * 64, 404), ("/response-spectrum?result=..", 400),
                                   ("/response-spectrum", 400), ("/response-spectrum?other=1", 400)):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], expected)
            setup = workspace.get("/time-history")[2].decode()
            for expected in ('href="/example/response-spectrum"', '<option value="spectrum">No record: design spectrum only</option>',
                             'data-source="sample"', "/time-history-form.js?v=", ">Run analysis</button>"):
                self.assertIn(expected, setup)
            self.assertNotIn("Saved response spectrum analyses", setup)

    @unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
    def test_design_spectrum_alone_runs_stores_and_replays_a_response_spectrum_analysis(self):
        spectrum = workspace_spectrum
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            fields = {**HISTORY_VALUES, "motion": "spectrum", "scale_y": "1", "token": workspace.token("/time-history"),
                      "progress": "e" * 32}
            del fields["damping"]
            status, _, body = workspace.post("/time-history", fields)
            self.assertEqual(status, 422)
            page = body.decode()
            for expected in ("choose the seismic zone and the site class, or enter SDS, SD1 and TL, under Design spectrum of the "
                             "analysis", 'data-source="spectrum"',
                             "<details open data-design-spectrum>",
                             '<option value="spectrum" selected>No record: design spectrum only</option>'):
                self.assertIn(expected, page)
            fields.update(design_sds="0.5", design_sd1="0.3", design_long_period="5")
            for changes, message in (({"scale_x": "", "scale_y": ""}, "Choose at least one direction"),
                                     ({"design_sd1": "0"}, "SD1 must be greater than 0"),
                                     ({"design_long_period": "0.2"}, "TL must be at least SD1/SDS"),
                                     ({"design_system": "rc_special_moment_frame"}, "Choose the seismic class"),
                                     ({"drift_limit": "-1"}, "drift limit"),
                                     ({"live_load": "2.5"}, "Load combinations need the design member forces"),
                                     ({"roof_live_load": "1"}, "Enter the live load of the floors"),
                                     ({"live_load": "-1", "design_system": "rc_special_moment_frame", "seismic_class": "i"},
                                      "live load must be zero or more"),
                                     ({"live_load": "a lot", "design_system": "rc_special_moment_frame", "seismic_class": "i"},
                                      "live load must be a number"),
                                     (BEAM_FORM, "Choose the structural system and the seismic class and enter the live load"),
                                     ({**BEAM_FORM, "design_system": "rc_intermediate_moment_frame", "seismic_class": "i"},
                                      "Choose the structural system and the seismic class and enter the live load"),
                                     ({**BEAM_FORM, "live_load": "2.5", "design_system": "rc_special_moment_frame",
                                       "seismic_class": "i"}, "give the number of main bars along each column face as well"),
                                     ({**BEAM_FORM, "live_load": "2.5", "design_system": "steel_special_moment_frame",
                                       "seismic_class": "i"}, "needs a reinforced concrete moment frame"),
                                     ({**BEAM_FORM, "bar_centre": "", "live_load": "2.5", "seismic_class": "i",
                                       "design_system": "rc_intermediate_moment_frame"}, "Enter all four, or clear all four"),
                                     ({**BEAM_FORM, "rebar_yield": "high", "live_load": "2.5", "seismic_class": "i",
                                       "design_system": "rc_intermediate_moment_frame"},
                                      "Enter a number for: yield strength of the main bars")):
                with self.subTest(message):
                    status, _, body = workspace.post("/time-history", {**fields, **changes})
                    self.assertEqual(status, 422)
                    self.assertIn(message, body.decode())
            status, headers, _ = workspace.post("/time-history", fields)
            self.assertEqual(status, 303)
            location = headers["Location"]
            self.assertTrue(location.startswith("/response-spectrum?result="))
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'e' * 32}")[2])["state"], "finished")
            key = location.rsplit("=", 1)[1]
            self.assertEqual(workspace.post("/time-history", fields)[1]["Location"], location)
            raw = workspace.get(location + "&data=1")[2]
            self.assertEqual(sha256(raw).hexdigest(), key)
            record = json.loads(raw)
            self.assertTrue(record["verified"], record["checks"])
            self.assertEqual(record["kind"], "opensees_frame_response_spectrum")
            self.assertEqual({axis: direction["spectrum_scale"] for axis, direction in record["directions"].items()},
                             {"x": 1.2, "y": 1.0})
            self.assertEqual((record["model"]["damping_ratio"], record["combination"]["rule"]), (0.05, "cqc"))
            self.assertEqual(record["drift_check"]["limit_pct"], 2)
            self.assertEqual(record["p_delta"]["gravity_load_factor"], 1.0)
            self.assertNotIn(DESIGN_KEY, record)
            page = workspace.get(location)[2].decode()
            for expected in ("<h1>Response spectrum analysis</h1>", "3 stories", "Every story is within the limit",
                             f"{spectrum.RECORD} · SHA-256 <code>{key}</code>", "Modal response · passed", "All of the mass · passed",
                             "Gravity (P-Δ) · passed", "X × 1.2 · Y × 1", "Choose Design values to KDS 41 17 00"):
                self.assertIn(expected, page)
            self.assertNotIn("design-values.csv", page)
            self.assertEqual(workspace.get(f"{location}&file={spectrum.RECORD}")[2], raw)
            self.assertEqual(workspace.get(f"{location}&file={spectrum.STORIES}")[2].decode(), story_csv(record))
            self.assertEqual(workspace.get(f"{location}&file={spectrum.MODES}")[2].decode(), modes_csv(record))
            self.assertEqual(workspace.get(f"{location}&file={spectrum.DESIGN_FILE}")[0], 400)
            model = workspace.get(f"{location}&file={spectrum.MODEL}")[2]
            self.assertEqual(sha256(model).hexdigest(), record["sha256"]["model"])
            setup = workspace.get("/time-history")[2].decode()
            self.assertIn("Saved response spectrum analyses", setup)
            self.assertIn(f'href="/response-spectrum?result={key}"', setup)
            self.assertIn("3 stories · SDS 0.5 g · SD1 0.3 g · P-Δ · roof ", setup)
            code = {**fields, "scale_x": "1", "gravity": "omit", "drift_limit": "", "youngs_modulus": "", "design_system": "steel_special_moment_frame",
                    "seismic_class": "ii", "live_load": "6", "roof_live_load": "1.5", "parking_or_assembly": "yes"}
            status, headers, _ = workspace.post("/time-history", code)
            self.assertEqual(status, 303)
            designed = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            block = designed[DESIGN_KEY]
            self.assertEqual((block["method"], block["combination"], block["system"]["key"], block["seismic_class"]["key"]),
                             ("response_spectrum", "cqc", "steel_special_moment_frame", "ii"))
            self.assertNotIn("p_delta", designed)
            self.assertNotIn("drift_check", designed)
            self.assertEqual(designed[GRAVITY_KEY]["inputs"], {"live_load_kn_m2": 6.0, "roof_live_load_kn_m2": 1.5,
                                                               "parking_or_assembly": True})
            self.assertEqual((designed[GRAVITY_KEY]["live_load_factor"], designed["checks"]["gravity_equilibrium"]), (1.0, True))
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Design values to KDS 41 17 00:2022", "Conditions KDS attaches to a response spectrum analysis",
                             "Not included · first-order analysis", "design-values.csv", "Member forces with gravity loads",
                             "The live load keeps its full factor of 1.0", "1.2D + 1.0E + 1.0L", "Gravity loads · passed",
                             spectrum.COMBINATION_FILE):
                self.assertIn(expected, page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={spectrum.DESIGN_FILE}")[2].decode(), design_csv(designed))
            self.assertEqual(workspace.get(headers["Location"] + f"&file={spectrum.COMBINATION_FILE}")[2].decode(),
                             combination_csv(designed, designed[DESIGN_KEY]))
            self.assertEqual(workspace.get(f"{location}&file={spectrum.COMBINATION_FILE}")[0], 400)
            self.assertNotIn(rc_beams.KEY, designed)
            self.assertNotIn("Beam reinforcement", page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_beam_design.FILE}")[0], 400)
            status, headers, _ = workspace.post("/time-history", {**code, "design_system": "rc_intermediate_moment_frame", **BEAM_FORM,
                                                                  "column_bars": "4", "beam_bar": "D22", "tie_bar": "D13"})
            self.assertEqual(status, 303)
            sized = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            block = sized[rc_beams.KEY]
            self.assertTrue(sized["verified"], sized["checks"])
            self.assertEqual((list(sized["checks"])[-2:], list(sized)[-2:]),
                             ([rc_bars.CHECK, rc_cutoffs.CHECK], [rc_joints.KEY, rc_bars.KEY]))
            self.assertIn(rc_columns.CHECK, sized["checks"])
            self.assertEqual(sized[rc_columns.KEY]["inputs"], {**block["inputs"], "bars_per_face": 4})
            self.assertEqual(sized[rc_bars.KEY]["inputs"], {"beam_bar": "D22", "column_bar": None, "tie_bar": "D13"})
            for filename, table in (("beam-bars.csv", beam_bar_csv), ("column-bars.csv", column_bar_csv)):
                self.assertEqual(workspace.get(headers["Location"] + f"&file={filename}")[2].decode(), table(sized))
            self.assertEqual(block["inputs"], {"concrete_strength_mpa": 40.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0,
                                               "bar_centre_mm": 60.0})
            self.assertEqual((block[rc_beams.RULES_KEY]["system"], block["section"]["effective_depth_mm"], block["counts"]["beams"]),
                             (rc_beams.INTERMEDIATE, 440.0, len(sized[MEMBERS_KEY]["beams"])))
            weak = sum(not row["adequate"] for row in block["beams"])
            self.assertGreater(weak, 0)
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ('<h2 id="beams-heading">Beam reinforcement</h2>', "Beam design strength · passed",
                             f'<span class="status exceeded">{weak} of {block["counts"]["beams"]} beams need a larger section</span>',
                             '<th scope="col">Beams to review</th>', "<strong>Intermediate moment frame.</strong>",
                             "1.2D + 2.0E + 1.0L", "<dt>Beam design</dt><dd>f<sub>ck</sub> 40 MPa · f<sub>y</sub> 500 MPa",
                             f'{headers["Location"].replace("&", "&amp;")}&amp;file={workspace_beam_design.FILE}'):
                self.assertIn(expected, page)
            self.assertLess(page.index('id="combinations-heading"'), page.index('id="beams-heading"'))
            status, received, body = workspace.get(headers["Location"] + f"&file={workspace_beam_design.FILE}")
            self.assertIn(workspace_beam_design.FILE, received["Content-Disposition"])
            self.assertEqual(body.decode(), beam_csv(sized))
            self.assertEqual(workspace.get(f"{location}&file={workspace_beam_design.FILE}")[0], 400)
            self.assertIn('<h2 id="columns-heading">Column reinforcement</h2>', page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_column_design.FILE}")[2].decode(), column_csv(sized))
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_joint_design.FILE}")[2].decode(), joint_csv(sized))
            self.assertIn('<h2 id="joints-heading">Beam-column joints</h2>', page)
            self.assertEqual(workspace.get(f"{location}&file={workspace_column_design.FILE}")[0], 400)
            self.assertEqual(workspace.get(f"{location}&file={workspace_joint_design.FILE}")[0], 400)
            folder = workspace_time_history.saved_folder(Path(root), spectrum.STORE, key)
            (folder / spectrum.MODEL).write_bytes(b"{}")
            self.assertEqual(workspace.get(f"{location}&file={spectrum.MODEL}")[0], 400)
            (folder / spectrum.RECORD).write_bytes(b"{}")
            self.assertEqual(workspace.get(location)[0], 400)

    def test_site_route_works_the_design_spectrum_out_for_the_form(self):
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            status, headers, body = workspace.get("/design-spectrum.json?site_zone=1&site_class=s4&site_map=")
            self.assertEqual((status, headers["Content-Type"]), (200, "application/json; charset=utf-8"))
            self.assertEqual(json.loads(body), site_spectrum({"seismic_zone": "1", "site_class": "s4"}))
            body = workspace.get("/design-spectrum.json?site_zone=2&site_class=s4-stiff&site_map=0.13")[2]
            self.assertEqual(json.loads(body), site_spectrum({"seismic_zone": "2", "site_class": "s4", "stiff_deep_soil": True,
                                                              "map_acceleration_g": 0.13}))
            refused = {"site_zone=1&site_class=": "Choose the site class of the ground",
                       "site_zone=&site_class=s4": "Choose the seismic zone.",
                       "site_zone=1&site_class=s4&site_map=0.35": "end at an effective ground acceleration of 0.3 g",
                       "site_zone=1&site_class=s4&site_map=much": "must be a number"}
            for query, message in refused.items():
                with self.subTest(query=query):
                    status, _, body = workspace.get(f"/design-spectrum.json?{query}")
                    self.assertEqual((status, list(json.loads(body))), (200, ["error"]))
                    self.assertIn(message, json.loads(body)["error"])
            for query in ("", "site_zone=1", "site_zone=1&site_class=s4&soil=sand", "site_zone=1&site_zone=2&site_class=s4",
                          "site_zone=1&site_class=s4&site_map=0.2&site_map=0.1", "site_zone"):
                with self.subTest(query=query):
                    self.assertEqual(workspace.get(f"/design-spectrum.json?{query}")[0], 400)

    @unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
    def test_seismic_zone_and_site_class_stand_in_for_the_design_spectrum(self):
        worked = site_spectrum({"seismic_zone": "1", "site_class": "s4"})
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            fields = {**HISTORY_VALUES, "motion": "spectrum", "scale_y": "1", "token": workspace.token("/time-history"),
                      "site_zone": "1", "site_class": "", "site_map": "", "design_sds": "", "design_sd1": "", "design_long_period": ""}
            status, _, body = workspace.post("/time-history", fields)
            self.assertEqual(status, 422)
            page = body.decode()
            for expected in ("Choose the site class of the ground, or enter SDS, SD1 and TL yourself.",
                             '<option value="1" selected>Seismic zone I', "<details open data-design-spectrum>"):
                self.assertIn(expected, page)
            fields.update(site_class="s4", design_sds="0.9", design_sd1="0.9", design_long_period="9")
            status, headers, _ = workspace.post("/time-history", fields)
            self.assertEqual(status, 303)
            location = headers["Location"]
            self.assertTrue(location.startswith("/response-spectrum?result="))
            record = json.loads(workspace.get(location + "&data=1")[2])
            self.assertTrue(record["verified"], record["checks"])
            self.assertEqual(record["spectrum"][SITE_KEY], worked)
            self.assertEqual((record["spectrum"]["sds_g"], record["spectrum"]["sd1_g"], record["spectrum"]["long_period_s"]),
                             (0.498667, 0.287467, 5.0))
            page = workspace.get(location)[2].decode()
            for expected in ('<h3 id="site-heading">Where the design spectrum comes from</h3>',
                             "design spectrum of seismic zone I · site class S4, SDS 0.4987 g, SD1 0.2875 g along X and Y",
                             "Zone I · zone factor Z = 0.11 g", "S = Z × I = 0.11 × 2.0 = 0.22 g", "S4 · deep, stiff soil",
                             "F<sub>a</sub> = 1.36 at S = 0.22 g", "F<sub>v</sub> = 1.96 at S = 0.22 g",
                             "0.22 × 2.5 × 1.36 × 2/3 = 0.4987 g", "0.22 × 1.96 × 2/3 = 0.2875 g",
                             "KDS 41 17 00:2022 Eq. (4.2-4)", "KDS 17 10 00:2024 Table 4.2-4",
                             "T<sub>0</sub> = 0.2 S<sub>D1</sub> / S<sub>DS</sub> = 0.115 s"):
                self.assertIn(expected, page)
            setup = workspace.get("/time-history")[2].decode()
            self.assertIn("3 stories · SDS 0.4987 g · SD1 0.2875 g · P-Δ · roof ", setup)
            scaled = {**fields, "motion": "sample", "site_zone": "2", "site_class": "s5-unclear", "site_map": "0.13",
                      "scaling_lower": "0.2", "scaling_upper": "1.5", "scaling_level": "100"}
            status, headers, _ = workspace.post("/time-history", scaled)
            self.assertEqual(status, 303)
            report = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            target = report["spectrum_scaling"]["target"]
            self.assertEqual(target[SITE_KEY], site_spectrum({"seismic_zone": "2", "site_class": "s5", "bedrock_depth_unclear": True,
                                                              "map_acceleration_g": 0.13}))
            self.assertTrue(report["verified"], report["checks"])
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Where the design spectrum comes from", "S = 0.13 g from the national seismic hazard map",
                             "not below 80 % of Z × I = 0.07 × 2.0 = 0.14 g, which is 0.112 g",
                             "F<sub>a</sub> = 1.65 at S = 0.13 g · × 1.1 for an unclear bedrock depth = 1.815",
                             "F<sub>v</sub> = 2.91 at S = 0.13 g · × 1.1 for an unclear bedrock depth = 3.201",
                             "KDS 41 17 00:2022 Table 4.2-1 · §4.2.2(3)"):
                self.assertIn(expected, page)

    @unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
    def test_record_suite_form_runs_every_record_and_replays_each_report(self):
        history = workspace_time_history
        records = [pulse(0.02, 120, 0.4), pulse(0.02, 120, 0.7, 0.3)]
        files = [("record_x", "고베-far.csv", records[1]), ("record_x", "A near.csv", records[0])]
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            fields = {**HISTORY_VALUES, "motion": "upload", "scale_x": "1", "token": workspace.token("/time-history"),
                      "progress": "e" * 32}
            status, headers, _ = workspace.post("/time-history", fields, files)
            self.assertEqual(status, 303)
            location = headers["Location"]
            key = location.rsplit("=", 1)[1]
            self.assertEqual(location, history.suite_url(key))
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'e' * 32}")[2])["state"], "finished")
            self.assertEqual(workspace.post("/time-history", fields, files)[1]["Location"], location)
            raw = workspace.get(location + "&data=1")[2]
            self.assertEqual(sha256(raw).hexdigest(), key)
            summary = json.loads(raw)
            self.assertTrue(summary["verified"], summary["checks"])
            self.assertEqual((summary["statistic"]["rule"], [row["name"] for row in summary["records"]]), ("largest", ["A near", "고베-far"]))
            self.assertEqual([row["sha256"]["record_x"] for row in summary["records"]], [sha256(raw).hexdigest() for raw in records])
            self.assertEqual(summary["drift_check"]["limit_pct"], 2)
            self.assertIn("p_delta", summary)
            page = workspace.get(location)[2].decode()
            self.assertIn(f"{history.SUITE_RECORD} · SHA-256 <code>{key}</code>", page)
            for expected in ("Earthquake record suite", "This suite holds 2 records", "largest of its 2 peaks",
                             f'<a href="/time-history?suite={key}&amp;record=2">고베-far</a>', "Record spectra",
                             f'data-suite="/time-history?suite={key}&amp;data=1"', "Gravity and sway stability (P-Δ)",
                             "The floors do not drift along Y"):
                self.assertIn(expected, page)
            self.assertNotIn('data-chart="suite-drift-y"', page)
            self.assertEqual(workspace.get(f"{location}&file={history.SUITE_RECORD}")[2], raw)
            self.assertEqual(workspace.get(f"{location}&file=design-values.csv")[0], 400)
            self.assertNotIn("design-values.csv", page)
            model = workspace.get(f"{location}&file={history.MODEL}")[2]
            self.assertEqual(sha256(model).hexdigest(), summary["sha256"]["model"])
            stories = workspace.get(f"{location}&file={history.SUITE_STORIES}")[2].decode().splitlines()
            self.assertEqual((stories[0].split(",")[-2:], len(stories)), (["A near", "고베-far"], 1 + 8 * 3))
            second = f"{location}&record=2"
            page = workspace.get(second)[2].decode()
            for expected in ("고베-far · record 2 of 2", f'href="/time-history?suite={key}"', "← Record suite", "3 stories"):
                self.assertIn(expected, page)
            report = workspace.get(second + "&data=1")[2]
            self.assertEqual(sha256(report).hexdigest(), summary["records"][1]["report_sha256"])
            self.assertIn(f'{history.RECORD} · SHA-256 <code>{summary["records"][1]["report_sha256"]}</code>', page)
            self.assertEqual(workspace.get(f"{second}&file={history.RECORD}")[2], report)
            self.assertEqual(json.loads(report)["sha256"]["record_x"], sha256(records[1]).hexdigest())
            self.assertEqual(workspace.get(f"{second}&file={history.GROUND['x']}")[2], records[1])
            self.assertEqual(workspace.get(f"{location}&record=1&file={history.GROUND['x']}")[2], records[0])
            self.assertEqual(workspace.get(f"{second}&file={history.MODEL}")[2], model)
            self.assertIn(history.HISTORY, workspace.get(f"{second}&file={history.HISTORY}")[1]["Content-Disposition"])
            for path, expected in ((f"{location}&record=3", 404), (f"{location}&record=0", 404), (f"{location}&record=two", 404),
                                   (f"{second}&file={history.GROUND['y']}", 400), (f"{location}&file={history.GROUND['x']}", 400),
                                   (f"/time-history?result={key}", 404)):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], expected)
            setup = workspace.get("/time-history")[2].decode()
            self.assertIn("Saved record suites", setup)
            self.assertIn(f'href="/time-history?suite={key}"', setup)
            self.assertIn("2 records · largest peak · 3 stories · P-Δ · roof ", setup)
            self.assertNotIn("Saved earthquake time histories", setup)
            design = {**fields, "design_sds": "0.5", "design_sd1": "0.3", "design_long_period": "5", "scaling_lower": "0.2",
                      "scaling_upper": "1.5", "scaling_level": "90", "gravity": "omit", "gravity_factor": ""}
            status, _, body = workspace.post("/time-history", {**design, "suite_scaling": "median"}, files)
            self.assertEqual(status, 422)
            self.assertIn("by their average or each on its own", body.decode())
            status, headers, _ = workspace.post("/time-history", {**design, "suite_scaling": "each_record"}, files)
            self.assertEqual(status, 303)
            each = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            self.assertEqual((each["spectrum_scaling"]["mode"], each["checks"]), ("each_record", {"records_verified": True, "accidental_torsion": True, "member_equilibrium": True}))
            status, headers, _ = workspace.post("/time-history", design, files)
            self.assertEqual(status, 303)
            together = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            scaling = together["spectrum_scaling"]
            self.assertTrue(together["verified"], together["checks"])
            self.assertEqual((scaling["mode"], scaling["target"]["required_ratio"]), ("suite_mean", 0.9))
            self.assertTrue(together["checks"]["suite_scaling"])
            self.assertNotIn("p_delta", together)
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Design spectrum scaling", "Suite scaling · passed", "90 % of the design spectrum"):
                self.assertIn(expected, page)
            record_page = workspace.get(headers["Location"] + "&record=1")[2].decode()
            self.assertIn(f'{scaling["factors"][0]:.3f}', record_page)
            self.assertIn("This record is one of a suite", record_page)
            status, _, body = workspace.post("/time-history", {**fields, "scale_y": "1"},
                                             [*files, ("record_y", "a near.csv", records[0])])
            self.assertEqual(status, 422)
            self.assertIn("same number of record files along X and Y", body.decode())
            three = [*files, ("record_x", "c mid.csv", pulse(0.02, 120, 0.55, 0.25))]
            code = {**design, "design_system": "steel_ordinary_moment_frame", "seismic_class": "ii", "youngs_modulus": ""}
            cases = {
                "need a suite of at least 3 records": (code, files),
                "need the design spectrum": ({**fields, "design_system": code["design_system"], "seismic_class": "ii"}, three),
                "Choose the seismic class of the building": ({**code, "seismic_class": ""}, three),
                "or clear the seismic class": ({**code, "design_system": ""}, three),
                "structural system for the design values from the list": ({**code, "design_system": "timber_frame"}, three),
            }
            for message, (values, uploads) in cases.items():
                with self.subTest(message):
                    status, _, body = workspace.post("/time-history", values, uploads)
                    self.assertEqual(status, 422)
                    self.assertIn(message, body.decode())
                    self.assertIn("<details open><summary>Design values to KDS 41 17 00 (optional)</summary>", body.decode())
            status, headers, _ = workspace.post("/time-history", code, three)
            self.assertEqual(status, 303)
            designed = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            block = designed[DESIGN_KEY]
            self.assertTrue(designed["verified"], designed["checks"])
            self.assertEqual((block["system"]["key"], block["seismic_class"]["key"], block["statistic"], list(block["directions"])),
                             ("steel_ordinary_moment_frame", "ii", "largest", ["x"]))
            self.assertEqual({row["key"]: row["met"] for row in block["conditions"]},
                             {"scaling_level": True, "scaling_range": True, "long_period": True, "damping": True, "accidental_torsion": True,
                              "second_order": False, "both_directions": False, "system_height": True, "solid_sections": False,
                              "panel_zones": False})
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Design values to KDS 41 17 00:2022", "steel ordinary moment frame", "90 % for one direction, §7.3.4.1(3)",
                             "Sway stability · open", "P-Δ was left out", "4 of them are open", "Both directions · open", "Joints of the steel frame · open",
                             "Sections of the steel frame · open",
                             "3 records: the largest peak has to be used", "design-values.csv"):
                self.assertIn(expected, page)
            self.assertNotIn("Along Y", page)
            self.assertEqual(workspace.get(headers["Location"] + "&file=design-values.csv")[2].decode(), design_csv(designed))
            for expected in ('id="members-heading"', "Seismic member forces", "largest of the 3 peaks", "The records act along X only",
                             f'{headers["Location"].replace("&", "&amp;")}&amp;file={MEMBER_FILE}', "Member forces · passed"):
                self.assertIn(expected, page)
            self.assertNotIn("Member forces with gravity loads", page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={MEMBER_FILE}")[2].decode(),
                             suite_member_csv(designed, designed[DESIGN_KEY]))
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_spectrum.COMBINATION_FILE}")[0], 400)
            self.assertEqual(workspace.get(f"{location}&file={MEMBER_FILE}")[0], 400)
            single = workspace.get(f"{location}&record=1")[2].decode()
            self.assertIn("Largest member forces", single)
            self.assertIn("Member force peaks", single)
            loaded = {**code, "live_load": "2.5", "roof_live_load": "1", "progress": "f" * 32}
            with patch.object(history, "suite_stages", wraps=history.suite_stages) as staged:
                status, headers, _ = workspace.post("/time-history", loaded, three)
            self.assertEqual(status, 303)
            self.assertEqual(staged.call_args.args[1], True)
            combined = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            self.assertTrue(combined["verified"], combined["checks"])
            self.assertEqual((combined[GRAVITY_KEY]["inputs"], combined["checks"]["gravity_equilibrium"],
                              combined[DESIGN_KEY][COMBINATIONS_KEY]["live_load_factor"]),
                             ({"live_load_kn_m2": 2.5, "roof_live_load_kn_m2": 1.0, "parking_or_assembly": False}, True, 0.5))
            self.assertEqual(combined[DESIGN_KEY][MEMBERS_KEY], designed[DESIGN_KEY][MEMBERS_KEY])
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'f' * 32}")[2])["state"], "finished")
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Member forces with gravity loads", "KDS 41 12 00", "Gravity loads · passed",
                             f"&amp;file={workspace_spectrum.COMBINATION_FILE}"):
                self.assertIn(expected, page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_spectrum.COMBINATION_FILE}")[2].decode(),
                             combination_csv(combined, combined[DESIGN_KEY]))
            self.assertNotIn(rc_beams.KEY, combined)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_beam_design.FILE}")[0], 400)
            status, headers, _ = workspace.post("/time-history", {**loaded, "design_system": "rc_ordinary_moment_frame", **BEAM_FORM,
                                                                  "column_bars": "3", "progress": "9" * 32}, three)
            self.assertEqual(status, 303)
            sized = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            self.assertTrue(sized["verified"], sized["checks"])
            self.assertEqual((list(sized["checks"])[-2:], list(sized)[-2:]),
                             ([rc_bars.CHECK, rc_cutoffs.CHECK], [rc_joints.KEY, rc_bars.KEY]))
            self.assertIn(rc_columns.CHECK, sized["checks"])
            self.assertNotIn(rc_beams.RULES_KEY, sized[rc_beams.KEY])
            self.assertNotIn("frame_rules", sized[rc_columns.KEY]["ties"])
            self.assertEqual(sized[rc_columns.KEY]["section"]["bars"], 8)
            self.assertEqual(sized[rc_beams.KEY]["counts"]["beams"], len(sized[MEMBERS_KEY]["beams"]))
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ('<h2 id="beams-heading">Beam reinforcement</h2>', "Beam design strength · passed",
                             "KDS 14 20 80 has no beam rules for an ordinary moment frame", "1.2D + 1.0E + 0.5L",
                             f"&amp;file={workspace_beam_design.FILE}"):
                self.assertIn(expected, page)
            for missing in ("Intermediate moment frame", "2.0E"):
                self.assertNotIn(missing, page)
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_beam_design.FILE}")[2].decode(), beam_csv(sized))
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_column_design.FILE}")[2].decode(), column_csv(sized))
            self.assertEqual(workspace.get(headers["Location"] + f"&file={workspace_joint_design.FILE}")[2].decode(), joint_csv(sized))
            self.assertIn('<h2 id="joints-heading">Beam-column joints</h2>', page)
            for message, values in (("Load combinations need the design member forces", {**design, "live_load": "2.5"}),
                                    ("Enter the live load of the floors", {**code, "roof_live_load": "1"}),
                                    ("needs a reinforced concrete moment frame", {**loaded, **BEAM_FORM}),
                                    ("Choose the structural system and the seismic class and enter the live load",
                                     {**code, **BEAM_FORM}),
                                    ("A column design uses the strengths and the bar distance of the beam design", {**code, "column_bars": "4"}),
                                    ("The live load must be zero or more", {**code, "live_load": "-1"})):
                with self.subTest(message):
                    status, _, body = workspace.post("/time-history", values, three)
                    self.assertEqual(status, 422)
                    self.assertIn(message, body.decode())
            self.assertIn("3 records · largest peak · 3 stories · KDS design values · roof ", workspace.get("/time-history")[2].decode())
            folder = history.saved_folder(Path(root), history.SUITE_STORE, key)
            (folder / history.suite_report(1)).write_bytes(b"{}")
            self.assertEqual(workspace.get(second)[0], 400)
            self.assertEqual(workspace.get(f"{location}&record=1")[0], 200)
            (folder / history.MODEL).write_bytes(b"{}")
            self.assertEqual(workspace.get(f"{location}&file={history.MODEL}")[0], 400)

    @unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
    def test_record_suite_runs_every_record_a_second_time_with_its_directions_exchanged(self):
        history = workspace_time_history
        along_x = [pulse(0.02, 120, 0.4), pulse(0.02, 120, 0.7, 0.3)]
        along_y = [pulse(0.02, 120, 0.5, 0.1), pulse(0.02, 120, 0.9, 0.15)]
        files = [("record_x", "a-x.csv", along_x[0]), ("record_x", "b-x.csv", along_x[1]),
                 ("record_y", "a-y.csv", along_y[0]), ("record_y", "b-y.csv", along_y[1])]
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            fields = {**HISTORY_VALUES, "motion": "upload", "scale_x": "1", "scale_y": "1", "orientation": "both",
                      "token": workspace.token("/time-history"), "progress": "d" * 32}
            status, headers, _ = workspace.post("/time-history", fields, files)
            self.assertEqual(status, 303)
            location = headers["Location"]
            key = location.rsplit("=", 1)[1]
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'d' * 32}")[2])["state"], "finished")
            summary = json.loads(workspace.get(location + "&data=1")[2])
            statistic = summary["statistic"]
            self.assertTrue(summary["verified"], summary["checks"])
            self.assertEqual((statistic["record_count"], statistic["analysis_count"], statistic["components_exchanged"]), (2, 4, True))
            page = workspace.get(location)[2].decode()
            for expected in ("each also with X and Y exchanged", "larger of its two peaks", "4 analyses in all",
                             "Both runs of all 2 records pass", "the link beside it opens the run with the two directions exchanged",
                             f'<a class="second-run" href="/time-history?suite={key}&amp;record=2&amp;exchanged=1" '
                             'aria-label="b-x, X and Y exchanged">exchanged</a>',
                             "the larger peak story drift of the two runs of one record", "either run of each record",
                             "Windforma takes the larger of the two for each record"):
                self.assertIn(expected, page)
            turned = f"{location}&record=2&exchanged=1"
            page = workspace.get(turned)[2].decode()
            for expected in ("b-x · record 2 of 2 · X and Y exchanged", "← Record suite",
                             f'data-frame="/time-history?suite={key}&amp;record=2&amp;exchanged=1&amp;data=1"'):
                self.assertIn(expected, page)
            report = workspace.get(turned + "&data=1")[2]
            row = summary["records"][1]
            self.assertEqual(sha256(report).hexdigest(), row["exchanged"]["report_sha256"])
            self.assertNotEqual(row["exchanged"]["report_sha256"], row["report_sha256"])
            self.assertEqual(json.loads(report)["sha256"]["record_x"], sha256(along_y[1]).hexdigest())
            self.assertEqual(workspace.get(f"{turned}&file={history.GROUND['x']}")[2], along_y[1])
            self.assertEqual(workspace.get(f"{turned}&file={history.GROUND['y']}")[2], along_x[1])
            self.assertEqual(workspace.get(f"{location}&record=2&file={history.GROUND['x']}")[2], along_x[1])
            self.assertIn("2 records · X and Y exchanged · largest peak", workspace.get("/time-history")[2].decode())
            for path in (f"{location}&record=2&exchanged=2", f"{location}&record=3&exchanged=1"):
                with self.subTest(path=path):
                    self.assertEqual(workspace.get(path)[0], 404)
            folder = history.saved_folder(Path(root), history.SUITE_STORE, key)
            (folder / history.suite_report(1, True)).write_bytes(b"{}")
            self.assertEqual(workspace.get(turned)[0], 400)
            status, headers, _ = workspace.post("/time-history", {**fields, "orientation": "supplied"}, files)
            self.assertEqual(status, 303)
            self.assertEqual(workspace.get(headers["Location"] + "&record=1&exchanged=1")[0], 404)
            cases = {
                "give them the same scale factor": ({**fields, "scale_y": "0.5"}, files),
                "shake both directions": ({**fields, "scale_y": ""}, files[:2]),
                "applies to several records": (fields, [files[0], files[2]]),
                "as supplied, or also with X and Y exchanged": ({**fields, "orientation": "twice"}, files),
            }
            for message, (values, uploads) in cases.items():
                with self.subTest(message):
                    status, _, body = workspace.post("/time-history", values, uploads)
                    self.assertEqual(status, 422)
                    self.assertIn(message, body.decode())

    @unittest.skipUnless(HAS_OPENSEES, "requires numpy and OpenSeesPy")
    def test_earthquake_form_runs_stores_and_replays_an_analysis(self):
        history = workspace_time_history
        with TemporaryDirectory() as root, Workspace(root) as workspace:
            fields = {**HISTORY_VALUES, "token": workspace.token("/time-history"), "progress": "f" * 32}
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'f' * 32}")[2]), {"state": "idle"})
            status, headers, _ = workspace.post("/time-history", fields)
            self.assertEqual(status, 303)
            self.assertEqual(json.loads(workspace.get(f"/analysis-progress?id={'f' * 32}")[2])["state"], "finished")
            self.assertEqual(workspace.post("/time-history", {**fields, "progress": "p" * 65})[0], 422)
            location = headers["Location"]
            key = location.rsplit("=", 1)[1]
            self.assertEqual(workspace.post("/time-history", fields)[1]["Location"], location)
            raw = workspace.get(location + "&data=1")[2]
            self.assertEqual(sha256(raw).hexdigest(), key)
            record = json.loads(raw)
            self.assertTrue(record["verified"], record["checks"])
            self.assertEqual(set(record["excitation"]["components"]), {"x"})
            self.assertEqual(record["excitation"]["components"]["x"]["scale"], 1.2)
            self.assertEqual(record["drift_check"]["limit_pct"], 2)
            self.assertEqual([level["height_m"] for level in record["levels"]], [4.5, 3.5, 3.5])
            self.assertTrue(record["checks"]["p_delta_stiffness"])
            self.assertEqual(record["p_delta"]["gravity_load_factor"], 1.0)
            page = workspace.get(location)[2].decode()
            self.assertIn("3 stories", page)
            self.assertIn("Every story is within the limit", page)
            self.assertIn(f"{history.RECORD} · SHA-256 <code>{key}</code>", page)
            self.assertEqual(workspace.get(f"{location}&file={history.RECORD}")[2], raw)
            for expected in ("Gravity and sway stability (P-Δ)", "Gravity (P-Δ) · passed", "P-Δ included", "θ is at most 0.10",
                             'aria-label="Story stability values"'):
                self.assertIn(expected, page)
            self.assertIn(" · P-Δ · roof ", workspace.get("/time-history")[2].decode())
            self.assertEqual(workspace.get(f"{location}&file={history.GROUND['x']}")[2], SEISMIC_RECORDS["x"].read_bytes())
            self.assertEqual(workspace.get(f"{location}&file={history.GROUND['y']}")[0], 400)
            model = workspace.get(f"{location}&file={history.MODEL}")[2]
            self.assertEqual(sha256(model).hexdigest(), record["sha256"]["model"])
            self.assertIn(key, workspace.get("/time-history")[2].decode())
            upload = {**fields, "motion": "upload", "scale_x": "", "scale_y": "0.8", "gravity": "omit", "gravity_factor": ""}
            status, _, body = workspace.post("/time-history", upload)
            self.assertEqual(status, 422)
            self.assertIn("Choose a record file along Y", body.decode())
            self.assertIn('<option value="omit" selected>Leave out</option>', body.decode())
            status, headers, _ = workspace.post("/time-history", upload, [("record_y", "motion.csv", SEISMIC_RECORDS["y"].read_bytes())])
            self.assertEqual(status, 303)
            other = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            self.assertEqual(set(other["excitation"]["components"]), {"y"})
            self.assertTrue(other["verified"], other["checks"])
            self.assertNotIn("p_delta", other)
            first_order = workspace.get(headers["Location"])[2].decode()
            self.assertIn("Not included · first-order analysis", first_order)
            self.assertIn("were left out of this run", first_order)
            self.assertNotIn("Gravity and sway stability", first_order)
            self.assertNotIn("Gravity (P-Δ) ·", first_order)
            status, _, body = workspace.post("/time-history", {**fields, "gravity": ""})
            self.assertEqual(status, 422)
            self.assertIn("Choose whether to include the weight of the building", body.decode())
            design = {**fields, "scale_x": "1", "scale_y": "1", "design_sds": "0.5", "design_sd1": "0.3", "design_long_period": "5",
                      "scaling_lower": "0.2", "scaling_upper": "1.5", "scaling_level": "90"}
            status, _, body = workspace.post("/time-history", {**design, "design_long_period": ""})
            self.assertEqual(status, 422)
            self.assertIn("enter SDS, SD1 and TL", body.decode())
            self.assertIn("<details open data-design-spectrum>", body.decode())
            status, headers, _ = workspace.post("/time-history", design)
            self.assertEqual(status, 303)
            scaled = json.loads(workspace.get(headers["Location"] + "&data=1")[2])
            scaling = scaled["spectrum_scaling"]
            self.assertTrue(scaled["verified"], scaled["checks"])
            self.assertTrue(scaled["checks"]["spectrum_scaling"])
            self.assertEqual((scaling["combination"], scaling["target"]["required_ratio"]), ("srss", 0.9))
            self.assertEqual(scaled["excitation"]["components"]["x"]["scale"], scaling["factor"])
            page = workspace.get(headers["Location"])[2].decode()
            for expected in ("Design spectrum scaling", 'data-chart="scaling"', "Spectrum scaling · passed",
                             f'scaled × {scaling["factor"]:.3f}', "90 % of the design spectrum"):
                self.assertIn(expected, page)
            folder = history.saved_folder(Path(root), history.STORE, key)
            (folder / history.MODEL).write_bytes(b"{}")
            self.assertEqual(workspace.get(f"{location}&file={history.MODEL}")[0], 400)


class ResponseSpectrumPageTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(SPECTRUM_RECORD.read_bytes())

    def render(self, report, extra=""):
        return workspace_spectrum.render_spectrum(report, heading="Heading <1>", back=("Back", "/time-history"),
                                                  base="/example/response-spectrum", digest="d" * 64, extra=extra)

    def test_bundled_record_renders_every_section(self):
        report = self.report
        page = self.render(report, "<p>extra</p>")
        self.assertIn("Heading &lt;1&gt;", page)
        self.assertNotIn(' style="', page)
        self.assertIsNone(INLINE_SCRIPT.search(page))
        x, y = report["directions"]["x"], report["directions"]["y"]
        for expected in ("All verification checks passed", "What the result says", "Design spectrum and the modes",
                         'data-spectrum="/example/response-spectrum?data=1"', 'data-mark-share="0.01"',
                         'data-frame="/example/response-spectrum?data=1"', 'data-chart="spectrum-modes"',
                         'data-chart="spectrum-drift"', 'data-chart="spectrum-shear"', 'aria-label="Modes along X"',
                         'aria-label="Modes along Y"', 'aria-label="Combined story response values"',
                         "Every story is within the limit", "Within the KDS allowable drift", "Design values to KDS 41 17 00:2022",
                         "Conditions KDS attaches to a response spectrum analysis", "Gravity and sway stability (P-Δ)",
                         "including the P-Δ shear of the weight above", "Modal response · passed", "All of the mass · passed",
                         "Gravity (P-Δ) · passed", "CQC · 30 modes · correlation for 5 % damping", "X × 1 · Y × 1",
                         "SDS 0.5 g · SD1 0.3 g · TL 5 s · plateau from 0.120 s to 0.600 s · 5 % damping",
                         "KDS 41 17 00:2022 Eq. (4.2-1) to (4.2-3)", "complete quadratic combination (CQC)",
                         f'<strong>{x["base_shear_n"] / 1000:,.0f} kN</strong> along X',
                         f'<strong>{y["base_shear_n"] / 1000:,.0f} kN</strong> along Y',
                         "2 modes along X and 2 modes along Y would already reach that", "(§7.3.3.5(1))",
                         "/example/response-spectrum?file=modal-response.csv", "/example/response-spectrum?file=design-values.csv",
                         "2 × 2 bays · 10 stories · design spectrum SDS 0.5 g, SD1 0.3 g along X and Y", "<p>extra</p>"):
            self.assertIn(expected, page)
        self.assertEqual((page.count('data-state="passed"'), page.count('data-state="review"')), (11 + 17, 0))
        shown = sum(row["effective_mass_ratio"] >= workspace_spectrum.SHOWN_MASS_SHARE for row in x["modes"] + y["modes"])
        modes, stories, torsion, design, members, combinations, beams, columns, joints, bars, checks = (page.index(f'id="{name}-heading"') for name in (
            "modes", "stories", "torsion", "design", "members", "combinations", "beams", "columns", "joints",
            "bars", "gravity"))
        self.assertEqual(page.count('<tr><th scope="row">', modes, stories), shown)
        self.assertEqual(page.count('<tr><th scope="row">', stories, torsion), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', torsion, design), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', members, combinations), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', combinations, beams), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', beams, columns), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', columns, joints), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">', joints, bars), len(report["levels"]))
        self.assertEqual(page.count('<tr><th scope="row">L', bars, checks), 3 * len(report["levels"]))
        for expected in ("Seismic member forces in two directions", "KDS 41 17 00:2022 §8.1.3.3",
                         "Member forces · passed", "/example/response-spectrum?file=member-forces.csv",
                         "only the design member forces above combine the two directions",
                         "Member forces with gravity loads", "Gravity loads · passed",
                         "/example/response-spectrum?file=load-combinations.csv", "1.2D + 1.6L + 0.5Lr",
                         "Eq. 1.7-7</span> 0.9D + 1.0E", "KDS 41 12 00 1.7.1 (2) lets its factor in Eq. (1.7-3) and (1.7-5) drop to 0.5",
                         "D floor weight · L 2.5 kN/m² · L<sub>r</sub> 1 kN/m² · factor on L 0.5",
                         'They are combined with the gravity loads in <a href="#combinations-heading">',
                         "The member forces are combined with gravity loads above", "No column goes into tension"):
            self.assertIn(expected, page)
        self.assertLess(members, combinations)
        self.assertIn("so the table leaves column tension out", page)
        self.assertNotIn("Column tension (kN)", page)
        self.assertLess(design, members)
        animated = sum(row["mode"] <= len(report["modes"]) and row["effective_mass_ratio"] >= workspace_spectrum.SHOWN_MASS_SHARE
                       for row in x["modes"] + y["modes"])
        self.assertEqual(page.count("data-show-mode="), animated)
        self.assertGreater(animated, 2)
        self.assertNotIn("were combined by SRSS", page)
        self.assertNotIn("entered for the frame is not used", page)
        self.assertEqual(workspace_spectrum.summary_label(report),
                         f'10 stories · SDS 0.5 g · SD1 0.3 g · P-Δ · KDS design values · roof '
                         f'{y["roof_displacement_m"] * 1000:.1f} mm Y · verified')

    def test_page_reads_one_direction_without_gravity_limit_or_design_values(self):
        report = self.report
        del report["directions"]["x"], report["p_delta"], report["drift_check"], report[DESIGN_KEY]
        del report["checks"]["p_delta_stiffness"], report["accidental_torsion"]["directions"]["x"]
        del report[MEMBERS_KEY]["directions"]["x"], report[GRAVITY_KEY], report["checks"]["gravity_equilibrium"]
        for level in report["levels"]:
            for key in ("displacement_m", "drift_ratio", "story_shear_n"):
                del level[key]["x"]
        del report["cracked_sections"], report["checks"]["cracked_frame"]
        report["model"]["damping_ratio"] = 0.02
        page = self.render(report)
        for expected in ("design spectrum SDS 0.5 g, SD1 0.3 g along Y", "Not included · first-order analysis", "Y × 1 · each direction",
                         "Choose Design values to KDS 41 17 00 when you set up a run",
                         "The damping of 2 % entered for the frame is not used.", '<th scope="col">Shear Y (kN)</th>'):
            self.assertIn(expected, page)
        for missing in ("Modes along X", "Of drift limit", "drift-summary", "Design values to KDS 41 17 00:2022",
                        "Gravity and sway stability", "Gravity (P-Δ) ·", "including the P-Δ shear", "design-values.csv",
                        "Displacement X (mm)"):
            self.assertNotIn(missing, page)
        self.assertEqual(page.count('data-state="passed"'), 9)
        self.assertEqual(workspace_spectrum.summary_label(report),
                         f'10 stories · SDS 0.5 g · SD1 0.3 g · roof {report["directions"]["y"]["roof_displacement_m"] * 1000:.1f} mm Y · '
                         'verified')

    def test_page_reports_failed_checks_exceeded_drift_and_misjudged_close_modes(self):
        report = self.report
        report["verified"] = False
        report["checks"]["modal_static_response"] = False
        report["combination"].update(rule="srss", close_modes=True)
        check = report["drift_check"]
        row = check["intervals"][check["governing_index"]]
        row.update(status="exceeds", utilization_pct=120.0)
        check["exceeded_count"] = 1
        block = report[DESIGN_KEY]
        block["combination"] = "srss"
        for condition in block["conditions"]:
            if condition["key"] == "combination":
                condition.update(met=False, rule="srss", close_modes=True)
        page = self.render(report)
        for expected in ("Review verification checks", "Modal response · review", "1 story direction above the limit",
                         "were combined by SRSS", "run the analysis again with CQC", "square root of the sum of squares (SRSS)",
                         "KDS asks for CQC in that case (§7.3.3.5(1))", "SRSS · 30 modes</dd>"):
            self.assertIn(expected, page)
        self.assertNotIn("correlation for 5 % damping", page)
        self.assertTrue(workspace_spectrum.summary_label(report).endswith("review checks"))
        report["combination"]["close_modes"] = False
        self.assertNotIn("were combined by SRSS", self.render(report))

    def test_modes_with_a_negligible_share_are_counted_but_not_listed(self):
        report = self.report
        modes = report["directions"]["x"]["modes"]
        hidden = sum(row["effective_mass_ratio"] < workspace_spectrum.SHOWN_MASS_SHARE for row in modes)
        page = self.render(report)
        if hidden:
            self.assertIn(f"{hidden} more mode{'s' if hidden != 1 else ''} along X each carry less than 0.05 % of the mass", page)
        modes[-1]["effective_mass_ratio"] = 1e-5
        modes[-2]["effective_mass_ratio"] = 2e-5
        again = self.render(report)
        self.assertIn(f"{hidden + 2} more modes along X each carry less than 0.05 % of the mass", again)
        self.assertEqual(again.count('<tr><th scope="row">'), page.count('<tr><th scope="row">') - 2)


    def twisted(self, report, design):
        twist = report[TORSION_KEY]
        twist["irregular"] = twist["directions"]["y"]["irregular"] = True
        twist["directions"]["y"]["largest_ratio"]["value"] = 1.5
        for k, story in enumerate(twist["directions"]["y"]["stories"]):
            plain = report["levels"][k]["drift_ratio"]["y"]
            story.update(displacement_ratio=1.5, amplification_factor=1.5625,
                         amplified_torsional_moment_nm=1.5625 * story["torsional_moment_nm"],
                         amplified_drift_ratio={**plain, "value": plain["combined_modes"] + 1.5625 * plain["accidental_torsion"],
                                                "accidental_torsion": 1.5625 * plain["accidental_torsion"]})
        del report[DESIGN_KEY]
        if design:
            report[DESIGN_KEY] = spectrum_design_values(report, design)
        return report

    def test_accidental_torsion_shows_the_moved_force_and_every_story(self):
        report = self.report
        page = self.render(report)
        start, end = page.index('id="torsion-heading"'), page.index('id="design-heading"')
        section = page[start:end]
        for expected in ('<figure class="panel torsion-plan">', 'role="img" aria-label="Floor plan of 12 by 13 m with the columns and '
                         'the centre of mass. The seismic force is assumed to act 0.65 m to either side of the centre for the force '
                         'along X and 0.6 m for the force along Y."', "Force along X", "± 0.65 m", "Force along Y · ± 0.6 m",
                         "moves the seismic force by <strong>5 %</strong> of the plan dimension",
                         "Along X the force is moved by <strong>0.65 m</strong>, 5 % of the 13 m across it.",
                         "Along Y the force is moved by <strong>0.6 m</strong>, 5 % of the 12 m across it.",
                         "<strong>not torsionally irregular</strong> (Table 5.3-1, type H-1)",
                         "the design story shear × the eccentricity, acting in either sense",
                         "A<sub>x</sub> is listed for reference and not applied: no floor is above the limit of 1.2.",
                         '<th scope="col">Design moment X (kN·m)</th>',
                         '<th scope="col"><span class="symbol">δ<sub>max</sub> / δ<sub>avg</sub></span> Y</th>',
                         '<th scope="col"><span class="symbol">A<sub>x</sub></span> X</th>',
                         "static floor torques on the same frame with its P-Δ stiffness", "KDS 41 17 00:2022 §7.2.6.4"):
            self.assertIn(expected, section)
        self.assertEqual((section.count('class="plan-column"'), section.count('class="force-line force-x"'),
                          section.count('class="force-line force-y"'), section.count('class="force-head'), section.count('<tr><th scope="row">')),
                         (9, 2, 2, 4, len(report["levels"])))
        block = report[DESIGN_KEY]
        worst = block[TORSION_KEY]["largest_ratio"]
        first = report["levels"][0]["id"]
        moment = block["levels"][0]["design_torsional_moment_nm"]
        ratio = report[TORSION_KEY]["directions"]
        self.assertIn(f'<tr><th scope="row">{first}</th><td>{moment["x"] / 1000:,.0f}</td><td>{moment["y"] / 1000:,.0f}</td>'
                      f'<td>{ratio["x"]["stories"][0]["displacement_ratio"]:.3f}</td>'
                      f'<td>{ratio["y"]["stories"][0]["displacement_ratio"]:.3f}</td><td>1.000</td><td>1.000</td></tr>', section)
        self.assertIn(f'up to <strong>{worst["value"]:.3f}</strong> times the mean of its two ends, in {worst["story"]} along X', section)
        for expected in ("Accidental torsion · passed", "Accidental torsion · met",
                         f'moves up to {worst["value"]:.3f} times the mean of its two ends, not above 1.2: no torsional irregularity',
                         "<dt>Seismic design category</dt><dd>D · S<sub>DS</sub> gives D by Table 5.2-1 and S<sub>D1</sub> gives D by "
                         "Table 5.2-2; the higher one applies (§5.2)</dd>", "accidental torsion included, against 1.5 % allowed",
                         'drift is at the plan edge and contains the accidental torsion',
                         'and it contains the <a href="#torsion-heading">accidental torsion</a> below',
                         "L03 · Y direction · elastic · with accidental torsion",
                         "and vertical motion and soil–structure interaction are not included",
                         "the\n      other irregularities of Tables 5.3-1 and 5.3-2", "This frame model has none of them", "are under <a href=\"#members-heading\">Seismic member forces in two directions</a>"):
            self.assertIn(expected, page)

    def test_accidental_torsion_states_an_irregular_plan_and_its_amplification(self):
        report = self.twisted(self.report, SUITE_DESIGN)
        page = self.render(report)
        for expected in ("up to <strong>1.500</strong> times the mean of its two ends, in L01 along Y. That is above 1.2: the "
                         "building has the <strong>torsional irregularity H-1</strong> of Table 5.3-1.",
                         "In seismic design category D the torsional moment of every story is multiplied by A<sub>x</sub>, up to "
                         "<strong>1.562</strong> here (§7.2.6.5).",
                         "the design story shear × the eccentricity × A<sub>x</sub>, acting in either sense",
                         "A<sub>x</sub> is applied.", "<td>1.500</td><td>1.000</td><td>1.562</td></tr>",
                         "above 1.2: torsional irregularity H-1 (Table 5.3-1). In seismic design category D the torsional moments "
                         "carry A<sub>x</sub>, up to 1.562 (§7.2.6.5), and drift is taken at the plan edge (§7.2.8.1). A response "
                         "spectrum analysis is a dynamic analysis, which §7.1 accepts for an irregular building in every seismic "
                         "design category.", "Accidental torsion · met"):
            self.assertIn(expected, page)
        moment = report[DESIGN_KEY]["levels"][0]["design_torsional_moment_nm"]["y"]
        self.assertAlmostEqual(moment, report[DESIGN_KEY]["levels"][0]["design_story_shear_n"]["y"] * 0.6 * 1.5625, places=6)
        self.assertIn(f"<td>{moment / 1000:,.0f}</td><td>1.074</td>", page)

    def test_accidental_torsion_is_not_amplified_in_a_low_category_or_without_design_values(self):
        report = self.report
        report["spectrum"].update(sds_g=0.3, sd1_g=0.12)
        calm = self.render(self.twisted(report, {**SUITE_DESIGN, "seismic_class": "ii"}))
        for expected in ("The amplification A<sub>x</sub> of §7.2.6.5 belongs to seismic design categories C and D; this building "
                         "is in category B, so the moments are used as they are.",
                         "A<sub>x</sub> is listed for reference and not applied: it belongs to seismic design categories C and D.",
                         "A<sub>x</sub> of §7.2.6.5 belongs to seismic design categories C and D; this building is in category B.",
                         "<dd>B · S<sub>DS</sub> gives B by Table 5.2-1 and S<sub>D1</sub> gives B by Table 5.2-2"):
            self.assertIn(expected, calm)
        self.assertNotIn("A<sub>x</sub> is applied.", calm)
        plain = self.render(self.twisted(self.report, None))
        for expected in ("In seismic design category C or D the torsional moments then have to be multiplied by A<sub>x</sub> "
                         "(§7.2.6.5). Choose Design values to KDS 41 17 00 to have the category worked out and the factor applied.",
                         "The moment is elastic: the combined story shear × the eccentricity, acting in either sense.",
                         "between 1 and 3, is listed for reference; whether it applies depends on the seismic design category.",
                         '<th scope="col">Moment X (kN·m)</th>'):
            self.assertIn(expected, plain)
        elastic = self.report[TORSION_KEY]["directions"]["x"]["stories"][0]["torsional_moment_nm"]
        self.assertIn(f'<tr><th scope="row">L01</th><td>{elastic / 1000:,.0f}</td>', plain)
        self.assertNotIn("Design moment", plain)

    def test_one_direction_draws_one_pair_of_lines(self):
        report = self.report
        del report["directions"]["x"], report[DESIGN_KEY], report[TORSION_KEY]["directions"]["x"]
        for level in report["levels"]:
            for key in ("displacement_m", "drift_ratio", "story_shear_n"):
                del level[key]["x"]
        page = self.render(report)
        self.assertEqual((page.count('class="force-line force-x"'), page.count('class="force-line force-y"')), (0, 2))
        self.assertNotIn("Force along X", page)
        self.assertIn("The seismic force is assumed to act 0.6 m for the force along Y.", page)
        self.assertNotIn("Moment X", page)

    def test_column_tension_is_listed_and_read_when_a_column_pulls_up(self):
        report = self.report
        story = report[DESIGN_KEY][COMBINATIONS_KEY]["stories"][0]
        story["columns"]["tension_n"] = {**story["columns"]["compression_n"], "value": 125000.0, "sense": "largest",
                                         "combination": "1.7-7"}
        page = self.render(report)
        for expected in ('<th scope="col">Column tension (kN)</th>', "<td>125<small>0.9D + 1.0E</small></td>",
                         "Under 0.9D + 1.0E a column pulls up: <strong>125 kN</strong> of tension in story L01"):
            self.assertIn(expected, page)
        self.assertNotIn("No column goes into tension", page)

    def test_record_from_before_the_gravity_loads_still_opens_with_three_beam_forces(self):
        report = self.report
        del report[GRAVITY_KEY], report["checks"]["gravity_equilibrium"], report["errors"]["gravity_equilibrium_relative"]
        del report[DESIGN_KEY][COMBINATIONS_KEY]
        block = report[MEMBERS_KEY]
        block["beam_forces"] = block["beam_forces"][:3]
        for direction in block["directions"].values():
            for part in (direction, *(value for value in direction.values() if isinstance(value, dict))):
                part["beams"] = [row[:3] for row in part["beams"]]
        page = self.render(report)
        for missing in ('id="combinations-heading"', "Gravity loads · ", "load-combinations.csv", "combined with gravity loads above"):
            self.assertNotIn(missing, page)
        for expected in ('id="members-heading"', "enter a live load under the design values to add them",
                         "The response has to be combined with gravity loads."):
            self.assertIn(expected, page)
        rows = list(DictReader(StringIO(member_csv(report, report[DESIGN_KEY]))))
        self.assertEqual({row["force"] for row in rows if row["member"].startswith("beam")},
                         {"shear_n", "moment_start_nm", "moment_end_nm"})

    def test_record_from_before_the_accidental_torsion_still_opens(self):
        report = self.report
        del report[TORSION_KEY], report["checks"][TORSION_KEY], report["errors"]["accidental_torsion_relative"]
        del report[MEMBERS_KEY], report["checks"]["member_equilibrium"], report["errors"]["member_equilibrium_relative"]
        del report[GRAVITY_KEY], report["checks"]["gravity_equilibrium"], report["errors"]["gravity_equilibrium_relative"]
        block = report[DESIGN_KEY]
        del block[TORSION_KEY], block["seismic_design_category"], block[MEMBERS_KEY], block[COMBINATIONS_KEY]
        block["conditions"] = [row for row in block["conditions"] if row["key"] != TORSION_KEY]
        for level in report["levels"]:
            for axis in ("x", "y"):
                level["drift_ratio"][axis] = {key: level["drift_ratio"][axis][key] for key in ("value", "edge_m")}
        for level in block["levels"]:
            del level["design_torsional_moment_nm"]
        page = self.render(report)
        for missing in ('id="torsion-heading"', "torsion-plan", "Seismic design category", "Accidental torsion · ",
                        'id="members-heading"', "Member forces · ", "member-forces.csv", "design member forces above",
                        "with accidental torsion", "accidental torsion included"):
            self.assertNotIn(missing, page)
        for expected in ("vertical motion, accidental torsion and soil–structure interaction are not included",
                         "Not included: accidental torsion, the combination of the two directions for member design, the"):
            self.assertIn(expected, page)
        self.assertEqual((page.count('data-state="passed"'), page.count('data-state="review"')), (9 + 10, 0))
        self.assertNotIn("design_accidental_torsional_moment_nm", design_csv(report))


class RecordSuitePageTests(unittest.TestCase):
    def render(self, summary, link=lambda index, turned=False: None, sample=True):
        return workspace_suite.render_suite(summary, heading="Heading <1>", back=("Back", "/time-history"),
                                            base="/example/time-history-suite", link=link, sample=sample, digest="d" * 64)

    def test_bundled_suite_renders_every_section_from_the_summary(self):
        summary = json.loads(SUITE_RECORD.read_bytes())
        page = self.render(summary)
        self.assertIn("Heading &lt;1&gt;", page)
        self.assertNotIn(' style="', page)
        for expected in ("All verification checks passed", "mean of its 7 peaks", "Design spectrum scaling", "lifted together",
                         "Every story is within the limit", "Every record · passed", "Suite scaling · passed",
                         'aria-label="Record response values"', 'aria-label="Design story response values"',
                         "Gravity and sway stability (P-Δ)", "synthetic and only demonstrate the workflow",
                         "Run the built-in suite from the set-up page", 'data-suite="/example/time-history-suite?data=1"',
                         'data-chart="suite-drift-x"', 'data-chart="suite-drift-y"', 'data-chart="suite-spectra"',
                         "/example/time-history-suite?file=story-response.csv", "KDS 41 17 00:2022 §7.3.4.1",
                         '<th scope="col">Scale factor</th>', "2 × 2 bays · 10 stories · 7 records along X and Y"):
            self.assertIn(expected, page)
        self.assertEqual(page.count('<span class="status passed">Passed</span>'), 7)
        self.assertEqual(page.count('<th scope="row">Synthetic '), 7)
        self.assertEqual((page.count('data-state="passed"'), page.count('data-state="review"')), (22, 2))
        self.assertEqual(page.count('<th scope="row">L'), 12 * len(summary["levels"]))
        self.assertNotIn("This suite holds", page)
        self.assertNotIn("<a href=\"/time-history?suite", page)
        linked = self.render(summary, lambda index: f"/time-history?suite=key&record={index + 1}", False)
        self.assertIn('<a href="/time-history?suite=key&amp;record=7">Synthetic 7</a>', linked)
        self.assertIn("Open a record to see its histories", linked)
        self.assertNotIn("synthetic and only demonstrate", linked)
        self.assertEqual(workspace_time_history.suite_label(summary),
                         f'7 records · mean of the peaks · 10 stories · P-Δ · KDS design values · roof '
                         f'{summary["levels"][-1]["peak_displacement_m"]["x"]["design"] * 1000:.1f} mm X · verified')

    def test_suite_page_states_the_design_member_forces_and_their_gravity_combinations(self):
        summary = json.loads(SUITE_RECORD.read_bytes())
        members = summary[DESIGN_KEY][MEMBERS_KEY]
        axial = max(row["columns"]["axial_n"]["simultaneous"]["value"] for row in members["stories"])
        page = self.render(summary)
        for expected in ('id="members-heading"', "Seismic member forces", "<strong>mean of the 7 peaks</strong>", "§7.3.4.2",
                         "no 100 % + 30 % rule is added", "C<sub>m</sub> is 1.121 along X and 1.414 along Y",
                         f'the whole factor is {members["force_factor"]:.4g}', f"<strong>{axial / 1000:,.0f} kN</strong>",
                         "does not split a member force by the component that causes it", "KDS does not say how the accidental",
                         'id="combinations-heading"', "Member forces with gravity loads", "Member forces · passed",
                         "Gravity loads · passed", f"/example/time-history-suite?file={MEMBER_FILE}",
                         f"/example/time-history-suite?file={workspace_spectrum.COMBINATION_FILE}"):
            self.assertIn(expected, page)
        self.assertNotIn(' style="', page)
        older = json.loads(SUITE_RECORD.read_bytes())
        del older[MEMBERS_KEY], older[GRAVITY_KEY], older[DESIGN_KEY][MEMBERS_KEY], older[DESIGN_KEY][COMBINATIONS_KEY]
        del older["checks"]["member_equilibrium"], older["checks"]["gravity_equilibrium"]
        page = self.render(older)
        for missing in ('id="members-heading"', 'id="combinations-heading"', MEMBER_FILE, workspace_spectrum.COMBINATION_FILE,
                        "Member forces · ", "Gravity loads · "):
            self.assertNotIn(missing, page)
        self.assertEqual((page.count('data-state="passed"'), page.count('data-state="review"')), (15, 2))
        self.assertIn("Design values to KDS 41 17 00:2022", page)

    def test_suite_page_states_design_values_and_the_conditions_of_the_code(self):
        summary = json.loads(SUITE_RECORD.read_bytes())
        block = summary[DESIGN_KEY]
        page = self.render(summary)
        x, governing = block["directions"]["x"], block["drift"]["governing"]
        for expected in (
                'aria-labelledby="design-heading"', "Design values to KDS 41 17 00:2022", "reinforced concrete intermediate moment frame",
                "Table 6.2-1 row 3-i", "seismic class I</strong>", '<span class="status review">Not a design check yet: 2 conditions of KDS open</span>',
                "That is within the allowable drift.",
                f'{governing["design_drift_ratio"] * 100:.3f} % in L03 X', "is raised by C<sub>m</sub> = 1.121",
                f'<tr class="is-result"><th scope="row">Design base shear (kN)</th><td>{x["design_base_shear_n"] / 1000:,.0f}</td>',
                "0.0533 · Eq. (7.2-3)", 'aria-label="Design base shear, step by step"', 'aria-label="Design values of every story"',
                "Number of records · met", "Scaling level · open", "at least 117 % for amplitude-scaled recorded motions",
                "Scaling range · met", "Long-period transition · met", "Both orientations · open", "Sway stability · met",
                "2 of them are open", "at most 0.111 by Eq. (7.2-15) with β = 1", "Every value above is <strong>elastic</strong>",
                "the design base shear becomes <strong>959 kN along X and 939 kN along Y</strong>",
                "KDS judges it after multiplying by C<sub>d</sub> / R.", "X direction · elastic · "):
            self.assertIn(expected, page)
        self.assertNotIn("Compare it with the drift limit of your design code", page)
        x.update(correction_factor=1.0, design_base_shear_n=x["reduced_base_shear_n"], period_limited=True)
        governing["design_drift_ratio"] = 0.0162
        block["drift"]["within"] = False
        block["stability"]["within"] = False
        for row in block["conditions"]:
            row["met"] = True
        block["conditions"].sort(key=lambda row: row["key"] == "second_order")
        page = self.render(summary)
        for expected in ("so the forces are used as they are", "limited to C<sub>u</sub> T<sub>a</sub>",
                         '<span class="status exceeded">Above the KDS allowable drift</span>', "stiffen the frame before relying",
                         "Scaling level · met", "Both orientations · met", "Every record was analysed a second time",
                         "Sway stability · open", "θ is above its limit", "1 of them is open"):
            self.assertIn(expected, page)
        del block["stability"], block["directions"]["y"], summary[TORSION_KEY]["directions"]["y"]
        block["conditions"] = [row for row in block["conditions"] if row["key"] != "components_exchanged"]
        block["conditions"][-1]["met"] = False
        block["conditions"][1]["met"] = False
        for level in block["levels"]:
            for quantity in ("design_story_shear_n", "design_displacement_m", "design_drift_ratio", "drift_utilization",
                             "design_torsional_moment_nm"):
                del level[quantity]["y"]
        page = self.render(summary)
        for expected in ("P-Δ was left out", "90 % for one direction, §7.3.4.1(3)", "; KDS asks for 0.2 to 1.5 times", "2 of them are open"):
            self.assertIn(expected, page)
        for missing in ("Along Y", "Both orientations", "Stability coefficient θ"):
            self.assertNotIn(missing, page)

    def test_suite_page_reads_few_records_failed_checks_and_other_scaling(self):
        summary = json.loads(SUITE_RECORD.read_bytes())
        del summary[DESIGN_KEY]
        summary["statistic"].update(rule="largest", record_count=2)
        summary["records"][2].update(verified=False, name="<Record 3>")
        summary["checks"]["records_verified"] = False
        summary["verified"] = False
        summary["drift_check"]["exceeded_count"] = 2
        summary["spectrum_scaling"]["mode"] = "each_record"
        del summary["checks"]["suite_scaling"]
        page = self.render(summary)
        for expected in ("Review verification checks", "This suite holds 2 records", "at least 3", "largest of its 2 peaks",
                         "Open these records and review their checks: &lt;Record 3&gt;.", "Every record · review",
                         "2 story directions above the limit", "Every record was scaled on its own",
                         "Spectrum of every record at or above", '<span class="status review">Review</span>',
                         "The design value is the largest peak."):
            self.assertIn(expected, page)
        self.assertNotIn("<Record 3>", page)
        self.assertNotIn("Suite scaling ·", page)
        self.assertEqual(page.count('data-state="review"'), 1)
        self.assertIn("Choose Design values to KDS 41 17 00 when you set up a run", page)
        for missing in ("design-heading", "KDS allowable drift", "design-values.csv"):
            self.assertNotIn(missing, page)
        self.assertIn("review checks", workspace_time_history.suite_label(summary))
        scaling = summary.pop("spectrum_scaling")
        summary["response_spectra"] = {"damping_ratio": 0.05, "period_s": scaling["period_s"],
                                       "record_pseudo_acceleration_m_s2": scaling["record_pseudo_acceleration_m_s2"],
                                       "mean_pseudo_acceleration_m_s2": scaling["mean_pseudo_acceleration_m_s2"]}
        del summary["drift_check"], summary["p_delta"]
        plain = self.render(summary)
        for expected in ("Record spectra", "No design spectrum was entered", "Not included · first-order analysis",
                         "Scale the suite to a design spectrum and choose Design values to KDS 41 17 00"):
            self.assertIn(expected, plain)
        for missing in ("Scale factor", "Design spectrum scaling", "drift-summary", "Share of drift limit", "Gravity and sway stability",
                        "so that direction is not drawn"):
            self.assertNotIn(missing, plain)
        for level in summary["levels"]:
            level["peak_drift_ratio"]["y"].update(largest=2e-19, mean=1e-19, design=2e-19)
        one_way = self.render(summary)
        self.assertIn("The floors do not drift along Y, so that direction is not drawn.", one_way)
        self.assertIn('data-chart="suite-drift-x"', one_way)
        self.assertNotIn('data-chart="suite-drift-y"', one_way)

    def test_suite_page_names_both_runs_of_every_record_when_the_directions_were_exchanged(self):
        summary = json.loads(SUITE_RECORD.read_bytes())
        del summary[DESIGN_KEY]
        plain = self.render(summary)
        self.assertIn("choose that under Directions of each record", plain)
        for missing in ("second-run", "larger of its two peaks", "X and Y exchanged"):
            self.assertNotIn(missing, plain)
        summary["statistic"].update(components_exchanged=True, analysis_count=14)
        for row in summary["records"]:
            row["exchanged"] = {key: row[key] for key in ("verified", "checks", "errors", "report_sha256", "components")}
        summary["records"][4]["exchanged"] = {**summary["records"][4]["exchanged"], "verified": False}
        page = self.render(summary)
        for expected in ("7 records along X and Y, each also with X and Y exchanged", "each run twice, X and Y exchanged",
                         "14 analyses in all", "larger of its two peaks",
                         "Open these records and review their checks: Synthetic 5, X and Y exchanged.",
                         "each run a second time with X and Y exchanged", "which is never below their average",
                         "the larger peak story drift of the two runs of one record", "either run of each record"):
            self.assertIn(expected, page)
        self.assertEqual(page.count('<span class="status review">Review</span>'), 1)
        self.assertNotIn("choose that under Directions of each record", page)
        linked = workspace_suite.render_suite(
            summary, heading="Suite", back=("Back", "/time-history"), base="/time-history?suite=k", sample=False, digest="d" * 64,
            link=lambda index, turned=False: f"/time-history?suite=k&record={index + 1}" + ("&exchanged=1" if turned else ""))
        self.assertIn('<a class="second-run" href="/time-history?suite=k&amp;record=5&amp;exchanged=1" '
                      'aria-label="Synthetic 5, X and Y exchanged">exchanged</a>', linked)
        self.assertNotIn("second-run", page)
        self.assertIn("7 records · X and Y exchanged · mean of the peaks", workspace_time_history.suite_label(summary))
        hashes = workspace_time_history.suite_hashes(summary)
        self.assertEqual(hashes["reports/record-05-exchanged.json"], summary["records"][4]["report_sha256"])
        self.assertEqual(len(hashes), 1 + 7 * 4)


class TimeHistoryFormTests(unittest.TestCase):
    def test_form_builds_a_centred_frame_and_applies_workspace_limits(self):
        history = workspace_time_history
        model = read_building(history.model_bytes(HISTORY_VALUES, {"x": 1.2}))
        self.assertEqual(model["story_heights_m"], [4.5, 3.5, 3.5])
        self.assertEqual(model["story_mass_kg"], [150000.0, 150000.0, 150000.0])
        self.assertEqual((model["column_lines_x_m"], model["column_lines_y_m"]), ([-6.0, 0.0, 6.0], [-3.5, 3.5]))
        self.assertEqual((model["damping_ratio"], model["modes"], model["record_scale"]), (0.05, 9, {"x": 1.2}))
        self.assertEqual(model["p_delta_gravity_factor"], 1.0)
        self.assertEqual(history.gravity_factor({"gravity": "include", "gravity_factor": " 1.2 "}), {"p_delta_gravity_factor": 1.2})
        self.assertEqual(history.gravity_factor({"gravity": "omit", "gravity_factor": "nonsense"}), {})
        self.assertNotIn("p_delta_gravity_factor", read_building(history.model_bytes({**HISTORY_VALUES, "gravity": "omit"}, {"x": 1.0})))
        roof = read_building(history.model_bytes({**HISTORY_VALUES, "roof_mass": "90", "stories": "40", "first_story_height": ""}, {"y": -1}))
        self.assertEqual((roof["story_mass_kg"][-1], roof["story_heights_m"][0], roof["modes"]), (90000.0, 3.5, 12))
        cases = {"whole number from 1 to 80": {"stories": "81"}, "bays along Y": {"bays_y": "1.5"}, "story height": {"story_height": "0"},
                 "below 100 %": {"damping": "100"}, "percent of critical": {"damping": "five"}, "floor mass must be a number": {"floor_mass": "heavy"},
                 "workspace runs up to": {"stories": "80", "bays_x": "6", "bays_y": "6"},
                 "Enter the gravity load factor": {"gravity_factor": ""}, "gravity load factor must be greater than 0": {"gravity_factor": "0"},
                 "whether to include the weight": {"gravity": "sometimes"}}
        for message, changes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                history.model_bytes({**HISTORY_VALUES, **changes}, {"x": 1.0})
        self.assertEqual(history.drift_limit({"drift_limit": " 1.5 "}), "1.5")
        self.assertIsNone(history.drift_limit({"drift_limit": ""}))
        for text in ("0", "-1", "nan", "tight"):
            with self.subTest(text), self.assertRaises(ValueError):
                history.drift_limit({"drift_limit": text})

    def test_design_spectrum_fields_become_command_options(self):
        history = workspace_time_history
        self.assertEqual(history.design_options(HISTORY_VALUES), [])
        self.assertEqual(history.design_options({"scaling_lower": "0.2", "scaling_upper": "1.5", "scaling_level": "100"}), [])
        automatic = {"design_sds": "0.5", "design_sd1": "0.3", "design_long_period": "5", "scaling_lower": "0.2", "scaling_upper": "1.5"}
        for level, share, expected in (("", 1.17, "1.17"), (" ", 0.9, "0.9"), ("", 1.0, "1.0"), ("110", 1.17, "1.1")):
            self.assertEqual(history.design_options({**automatic, "scaling_level": level}, share)[-2:], ["--scaling-ratio", expected])
        entered = {"design_sds": " 0.5 ", "design_sd1": "0.3", "design_long_period": "5", "scaling_lower": "0.2",
                   "scaling_upper": "2", "scaling_level": "90"}
        self.assertEqual(history.design_options(entered), [
            "--design-sds", "0.5", "--design-sd1", "0.3", "--design-long-period", "5", "--scaling-range", "0.2", "2.0",
            "--scaling-ratio", "0.9"])
        cases = {"enter SDS, SD1 and TL": {"design_sd1": ""}, "SDS must be a number": {"design_sds": "half"},
                 "TL must be greater than 0": {"design_long_period": "0"}, "Enter the start of the scaling range": {"scaling_lower": ""},
                 "required level in percent must be greater": {"scaling_level": "-5"}}
        for message, changes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                history.design_options({**entered, **changes})
        form = history.setup_form("token")
        for expected in ("For a reinforced concrete frame Windforma can also size the steel of every beam",
                         "For\n        the intermediate moment frame it adds the beam rules of KDS 14 20 80, 4.3.",
                         "For the special moment frame it", "Not for a steel frame.", "Leave all four empty to skip.",
                         'name="concrete_strength" type="number" step="any" value=""', 'name="rebar_yield"',
                         'name="stirrup_yield"', 'name="bar_centre" type="number" step="any" value=""'):
            self.assertIn(expected, form)
        self.assertLess(form.index('name="parking_or_assembly"'), form.index('name="concrete_strength"'))
        self.assertLess(form.index('name="bar_centre"'), form.index("5 · Damping, gravity and check"))
        self.assertTrue(set(workspace_beam_design.NAMES) <= set(history.FIELD_NAMES))
        kept = history.setup_form("token", {"design_system": "rc_intermediate_moment_frame", "seismic_class": "i", **BEAM_FORM})
        for name, value in BEAM_FORM.items():
            self.assertIn(f'name="{name}" type="number" step="any" value="{value}"', kept)
        self.assertIn("<details data-design-spectrum><summary><span data-for-records>Scale to a design spectrum (optional)</span>", form)
        self.assertIn("<details open data-design-spectrum>", history.setup_form("token", {"design_sd1": "0.3"}))
        self.assertTrue(all(f'name="{key}"' in form for key, *_ in history.DESIGN))

    def test_site_fields_become_command_options(self):
        history = workspace_time_history
        scaling = {"scaling_lower": "0.2", "scaling_upper": "1.5", "scaling_level": "100"}
        site = {"site_zone": "1", "site_class": "s4", **scaling}
        self.assertIsNone(history.chosen_site({"site_zone": "", "site_class": "s4", "site_map": "0.2"}))
        self.assertEqual(history.chosen_site(site), {"seismic_zone": "1", "site_class": "s4"})
        self.assertEqual(history.design_options(site), ["--seismic-zone", "1", "--site-class", "s4", "--scaling-range", "0.2", "1.5",
                                                        "--scaling-ratio", "1.0"])
        self.assertEqual(history.design_options({**site, "design_sds": "9", "design_sd1": "", "design_long_period": "x"})[:4],
                         ["--seismic-zone", "1", "--site-class", "s4"])
        self.assertEqual(history.spectrum_options({"site_zone": "2", "site_class": "s4-stiff", "site_map": " 0.13 "}, "missing"),
                         ["--seismic-zone", "2", "--site-class", "s4", "--map-acceleration", "0.13", "--stiff-deep-soil"])
        self.assertEqual(history.spectrum_options({"site_zone": "1", "site_class": "s5-unclear"}, None),
                         ["--seismic-zone", "1", "--site-class", "s5", "--bedrock-depth-unclear"])
        cases = {"Choose the seismic zone from the list": {"site_zone": "3"},
                 "Choose the site class of the ground, or enter SDS, SD1 and TL yourself": {"site_class": ""},
                 "Choose the site class of the ground": {"site_class": "s6"},
                 "effective ground acceleration of the hazard map must be a number": {"site_map": "high"},
                 "end at an effective ground acceleration of 0.3 g": {"site_map": "0.35"}}
        for message, changes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                history.design_options({**site, **changes})
        with self.assertRaisesRegex(ValueError, "choose the seismic zone"):
            history.spectrum_options({}, "To run, choose the seismic zone or enter the values.")
        form = history.setup_form("token")
        for expected in ('data-site="/design-spectrum.json"', '<select id="site-zone" name="site_zone">',
                         '<select id="site-class" name="site_class">', 'name="site_map"', "data-site-result",
                         '<option value="s4-stiff">S4 · deep soil, 360 m/s or more</option>',
                         '<option value="s5-unclear">S5 · bedrock depth unclear</option>'):
            self.assertIn(expected, form)
        chosen = history.setup_form("token", {"site_zone": "2", "site_class": "s5-unclear"})
        for expected in ("<details open data-design-spectrum>", '<option value="2" selected>Seismic zone II',
                         '<option value="s5-unclear" selected>'):
            self.assertIn(expected, chosen)

    def test_record_choice_follows_the_scale_factors(self):
        history = workspace_time_history
        suite, scales = history.chosen_suite({"motion": "sample", "scale_x": "1", "scale_y": "-0.5"}, {})
        self.assertEqual(scales, {"x": 1.0, "y": -0.5})
        self.assertEqual(suite, [("Built-in sample", {axis: source.read_bytes() for axis, source in SEISMIC_RECORDS.items()})])
        suite, scales = history.chosen_suite({"motion": "upload", "scale_x": "", "scale_y": "2"},
                                             {"x": [("", b"")], "y": [("motion.at2", b"data")]})
        self.assertEqual((suite, scales), ([("motion", {"y": b"data"})], {"y": 2.0}))
        cases = (("must not be zero", {"motion": "sample", "scale_x": "0"}, {}),
                 ("at least one", {"motion": "sample", "scale_x": "", "scale_y": ""}, {}),
                 ("at least one ground motion", {"motion": "upload", "scale_x": "", "scale_y": ""}, {}),
                 ("record file along X", {"motion": "upload", "scale_x": "1"}, {}),
                 ("scale factor along Y for", {"motion": "upload", "scale_x": "1"}, {"x": [("a", b"a")], "y": [("b", b"b")]}),
                 ("the built-in suite, your own records or the design spectrum only", {"motion": "other", "scale_x": "1"}, {}),
                 ("exceeds 8 MiB", {"motion": "upload", "scale_x": "1"}, {"x": [("a", bytes(history.UPLOAD_LIMIT + 1))]}),
                 ("same number of record files along X and Y", {"motion": "upload", "scale_x": "1", "scale_y": "1"},
                  {"x": [("a", b"a"), ("b", b"b")], "y": [("a", b"a")]}),
                 ("up to 14 records", {"motion": "upload", "scale_x": "1"}, {"x": [(f"r{index}", b"a") for index in range(15)]}))
        for message, values, uploads in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                history.chosen_suite(values, uploads)

    def test_several_records_form_a_named_suite_paired_by_file_name(self):
        history = workspace_time_history
        suite, scales = history.chosen_suite({"motion": "suite", "scale_x": "1", "scale_y": ""}, {})
        self.assertEqual(scales, {"x": 1.0})
        self.assertEqual(suite, [(name, {"x": paths["x"].read_bytes()}) for name, paths in SUITE_RECORDS])
        uploads = {"x": [("Kobe_090.AT2", b"k-x"), ("C:\\records\\chi-chi.x.csv", b"c-x"), ("", b""), ("Kobe_090.AT2", b"k2-x")],
                   "y": [("kobe_000.at2", b"k-y"), ("kobe_000b.at2", b"k2-y"), ("chi-chi.y.csv", b"c-y")]}
        suite, _ = history.chosen_suite({"motion": "upload", "scale_x": "1", "scale_y": "1"}, uploads)
        self.assertEqual(suite, [("chi-chi.x", {"x": b"c-x", "y": b"c-y"}), ("Kobe_090", {"x": b"k-x", "y": b"k-y"}),
                                 ("Kobe_090 (2)", {"x": b"k2-x", "y": b"k2-y"})])
        self.assertEqual(history.record_name("--\x00 .csv", 3), "Record 3")
        self.assertEqual(history.record_name("-x" + "n" * 100 + ".at2", 1), "x" + "n" * 71)
        self.assertEqual(history.distinct(["a", "b", "a", "a"]), ["a", "b", "a (2)", "a (3)"])
        self.assertEqual(history.distinct(["a", "a (2)", "a"]), ["a", "a (2)", "a (3)"])
        self.assertEqual((history.refined({}), history.refined({"time_step_refinements": 1})),
                         ("", " · halved 1 time to meet the time step check"))
        self.assertIn("halved 2 times", history.refined({"time_step_refinements": 2}))
        self.assertEqual(history.suite_scaling({}), "suite_mean")
        self.assertEqual(history.suite_scaling({"suite_scaling": "each_record"}), "each_record")
        with self.assertRaisesRegex(ValueError, "by their average or each on its own"):
            history.suite_scaling({"suite_scaling": "median"})
        form = history.setup_form("token", {"motion": "suite", "suite_scaling": "each_record", "orientation": "both"})
        for expected in ('<option value="suite" selected>Built-in suite of seven records</option>', 'name="record_x" multiple',
                         'name="record_y" multiple', '<option value="each_record" selected>Each record on its own</option>',
                         '<label for="record-orientation">Directions of each record</label>',
                         '<option value="both" selected>Also with X and Y exchanged</option>'):
            self.assertIn(expected, form)
        self.assertIn('<option value="supplied" selected>As supplied</option>', history.setup_form("token"))
        pair, both = [("A", {}), ("B", {})], {"x": 1.0, "y": 1.0}
        self.assertEqual((history.exchange_choice({}, pair, both), history.exchange_choice({"orientation": "supplied"}, pair[:1], {"x": 1.0}),
                          history.exchange_choice({"orientation": "both"}, pair, both)), (False, False, True))
        for message, arguments in (("as supplied, or also with X and Y exchanged", ({"orientation": "twice"}, pair, both)),
                                   ("applies to several records", ({"orientation": "both"}, pair[:1], both)),
                                   ("shake both directions", ({"orientation": "both"}, pair, {"x": 1.0})),
                                   ("the same scale factor", ({"orientation": "both"}, pair, {"x": 1.0, "y": 1.5}))):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                history.exchange_choice(*arguments)
        with patch.object(history, "watched", side_effect=lambda progress, stages, run, parts=(): stages):
            stages = history.run_suite(Path("unused"), b"{}", [("A", {"x": b"", "y": b""}), ("B", {"x": b"", "y": b""})], None, [],
                                       "suite_mean", True, ())
        self.assertEqual([label for _, label in stages[:4]],
                         ["Record 1 of 4 · A", "Record 2 of 4 · A · X and Y exchanged", "Record 3 of 4 · B",
                          "Record 4 of 4 · B · X and Y exchanged"])
        self.assertEqual(history.gust_wind({"source": "sample"}, b""), GUST_RECORD.read_bytes())
        self.assertEqual(history.gust_wind({"source": "upload"}, b"rows"), b"rows")
        with self.assertRaisesRegex(ValueError, "upload a wind speed CSV"):
            history.gust_wind({"source": "upload"}, b"")

    def test_bundled_histories_render_every_section_from_the_record(self):
        history = workspace_time_history
        for source, expected in ((SEISMIC_RECORD, ("0.250", "relative to the ground", "Ground motion X", "times the peak ground acceleration",
                                                   "Gravity and sway stability (P-Δ)", "θ = 0.023", "with P-Δ · 1.365 s without",
                                                   "at 50.1 × this gravity load", "including the P-Δ shear of the weight above",
                                                   "linearised story P-Δ effect")),
                                 (GUST_HISTORY, ("milli-g", "Wind speed record", "all floors gusting together", "Pressure integration"))):
            report = json.loads(source.read_bytes())
            page = history.render_history(report, heading="Heading <1>", context=history.history_context(report),
                                          back=("Back", "/time-history"), base="/example/time-history", digest="d" * 64)
            with self.subTest(source=source.parent.name):
                self.assertIn("Heading &lt;1&gt;", page)
                self.assertNotIn(' style="', page)
                self.assertTrue(history.uses_sample(report))
                self.assertEqual(page.count('data-state="passed"'), len(report["checks"]) + len(report.get("pressure_transfer_checks", {})))
                self.assertEqual(page.count('<th scope="row">L'), len(report["levels"]) * (3 if "p_delta" in report else 1))
                for text in expected:
                    self.assertIn(text, page)
                self.assertNotIn('data-chart="scaling"', page)
            report["checks"]["time_step_accuracy"] = False
            report["verified"] = False
            failed = history.render_history(report, heading="h", context="c", back=("Back", "/"), base="/x", digest="d" * 64)
            self.assertIn("too coarse for this record", failed)
            self.assertIn("Review verification checks", failed)

    def test_record_page_states_the_largest_member_forces_and_older_records_leave_them_out(self):
        history = workspace_time_history
        report = json.loads(SEISMIC_RECORD.read_bytes())
        axial = max(max(row[0] for row in report[MEMBERS_KEY]["peak"]["columns"]), 0.0)

        def render(record):
            return history.render_history(record, heading="h", context="c", back=("Back", "/"), base="/x", digest="d" * 64)

        page = render(report)
        for expected in ('id="members-heading"', "Largest member forces", f"<strong>{axial / 1000:,.0f} kN</strong>",
                         'aria-label="Largest member forces of every story during the record"', "Member forces", "Member force peaks",
                         f'href="/x?file={MEMBER_FILE}"', "run a suite of\n      at least three records"):
            self.assertIn(expected, page)
        del report[MEMBERS_KEY], report["checks"]["member_equilibrium"], report["checks"]["member_envelope"]
        page = render(report)
        for missing in ('id="members-heading"', MEMBER_FILE, "Member force peaks"):
            self.assertNotIn(missing, page)
        self.assertEqual((page.count('data-state="passed"'), page.count('data-state="review"')), (len(report["checks"]), 0))
        gust = render(json.loads(GUST_HISTORY.read_bytes()))
        self.assertNotIn('id="members-heading"', gust)
        self.assertNotIn(MEMBER_FILE, gust)

    def test_gravity_section_reads_the_stability_coefficient_against_code_levels(self):
        history = workspace_time_history
        report = json.loads(SEISMIC_RECORD.read_bytes())
        section = history.gravity_section(report)
        for expected in ('<span class="status within">θ is at most 0.10</span>', "21,182 kN · 1 × floor weight", "+0.92 %",
                         "θ = 0.023 · L02 · Y direction", "<td>21,182</td><td>0.0138</td><td>0.0143</td>"):
            self.assertIn(expected, section)
        self.assertEqual(section.count("<tr><th scope=\"row\">"), len(report["levels"]))
        report["p_delta"]["largest_stability_coefficient"]["value"] = 0.18
        self.assertIn('<span class="status review">θ is above 0.10</span>', history.gravity_section(report))
        self.assertIn("never more than 0.25", history.gravity_section(report))
        report["p_delta"]["largest_stability_coefficient"].update(value=0.31, story="<L05>")
        flexible = history.gravity_section(report)
        self.assertIn('<span class="status exceeded">θ is above 0.25</span>', flexible)
        self.assertIn("Stiffen it before relying on the result", flexible)
        self.assertIn("&lt;L05&gt;", flexible)
        self.assertNotIn("<L05>", flexible)
        del report["p_delta"]
        self.assertEqual(history.gravity_section(report), "")

    def test_scaled_history_explains_the_factor_and_its_check(self):
        history = workspace_time_history
        report = json.loads(SEISMIC_RECORD.read_bytes())
        report["checks"]["spectrum_scaling"] = True
        report["spectrum_scaling"] = {
            "target": {"sds_g": 0.5, "sd1_g": 0.3, "long_period_s": 5.0, "lower_period_factor": 0.2, "upper_period_factor": 1.5,
                       "required_ratio": 1.0, "damping_ratio": 0.05},
            "fundamental_period_s": {"x": 1.3371, "y": 1.3652}, "period_range_s": [0.26742, 2.0478], "periods_checked": 90,
            "combination": "srss", "factor": 1.07891, "controlling_period_s": 0.748639, "independent_ratio": 0.9998,
            "independent_tolerance": 0.01, "period_s": [0.05, 6.0], "target_pseudo_acceleration_m_s2": [3.0, 0.5],
            "record_pseudo_acceleration_m_s2": [4.0, 0.6]}

        def render():
            return history.render_history(report, heading="h", context="c", back=("Back", "/"), base="/x", digest="d" * 64)

        page = render()
        for expected in ("multiplied by <strong>1.079</strong>", "at or above the design spectrum from 0.27 s to 2.05 s",
                         "scaled × 1.079", "SDS 0.5 g · SD1 0.3 g · TL 5 s · 5 % damping", "X 1.337 s · Y 1.365 s",
                         "0.2 to 1.5 × building period · 90 periods checked", "square root of the sum of their squares",
                         "Spectrum scaling · passed", "Ratio 0.9998 at 0.749 s (tolerance 1 %)", "scaled on its own",
                         'data-chart="scaling"'):
            with self.subTest(expected):
                self.assertIn(expected, page)
        self.assertEqual(page.count('data-state="passed"'), len(report["checks"]))
        report["spectrum_scaling"]["target"]["required_ratio"] = 0.9
        report["spectrum_scaling"]["combination"] = "single_component"
        report["checks"]["spectrum_scaling"] = False
        page = render()
        self.assertIn("at or above 90 % of the design spectrum", page)
        self.assertIn("single direction", page)
        self.assertIn("Spectrum scaling · review", page)


class SurfaceTests(unittest.TestCase):
    def test_bundled_tower_pairs_each_openfoam_face_with_its_pressure(self):
        scene = surface_scene(TOWER)
        target, context, samples = scene["parts"]
        self.assertTrue(scene["has_pressure"])
        self.assertEqual((target["source"], context["source"], samples["source"]), ("openfoam", "stl", "samples"))
        self.assertEqual((context["role"], samples["role"]), ("context", "context"))
        self.assertNotIn("cp", context)
        for part, filename in ((target, "building_pressure.csv"), (samples, "context_pressure.csv")):
            with (TOWER / filename).open(newline="") as stream:
                rows = list(DictReader(stream))
            self.assertEqual(part["pressure_file"], filename)
            self.assertEqual(part["face_count"], len(rows))
            self.assertEqual(part["cp"], [float(row["cp"]) for row in rows])
            self.assertEqual(part["pressure_pa"], [float(row["pressure_pa"]) for row in rows])
            self.assertEqual(part["face_centres"], [float(row[key]) for row in rows for key in ("x_m", "y_m", "z_m")])
            self.assertNotIn("csv_rows", part)
        self.assertEqual(len(samples["points"]), 12 * samples["face_count"])
        self.assertEqual(samples["sizes"], 4)
        self.assertEqual(scene["wind"]["from_deg"], 45)
        self.assertEqual(len(scene["wind"]["towards_xy"]), 2)
        self.assertEqual(scene["building"]["height_m"], 40)
        _, (low, high), _ = background_mesh(Job.read_case(TOWER))
        self.assertEqual((scene["domain"]["low"], scene["domain"]["high"]), (list(low), list(high)))
        self.assertEqual(scene["domain"]["patches"], {"x_low": "outlet", "x_high": "inlet", "y_low": "outlet", "y_high": "inlet"})

    def test_prepared_rectangular_case_shows_its_box_without_pressure(self):
        with TemporaryDirectory() as directory:
            case = Path(directory)
            job = Job.from_mapping({"building": {"width_m": 20, "depth_m": 15, "height_m": 40},
                                    "wind": {"from_deg": 250, "reference_speed_m_s": 20, "reference_height_m": 40,
                                             "roughness_length_m": 0.1}})
            (case / "inputs.json").write_text(json.dumps(asdict(job)))
            scene = surface_scene(case)
            self.assertFalse(scene["has_pressure"])
            self.assertEqual({part["source"] for part in scene["parts"]}, {"inputs"})
            self.assertEqual(sorted(part["id"] for part in scene["parts"]), ["east", "north", "roof", "south", "west"])
            heights = [z for part in scene["parts"] for z in part["points"][2::3]]
            self.assertEqual((min(heights), max(heights)), (0, 40))
            self.assertFalse(any("cp" in part for part in scene["parts"]))
            vertices = block_mesh(job)[0].split("vertices", 1)[1].split(");", 1)[0]
            corners = [tuple(map(float, corner.split())) for corner in re.findall(r"\(([^()]+)\)", vertices)]
            self.assertEqual(scene["domain"]["low"], [min(corner[axis] for corner in corners) for axis in range(3)])
            self.assertEqual(scene["domain"]["high"], [max(corner[axis] for corner in corners) for axis in range(3)])
            self.assertEqual(scene["domain"]["patches"], {"x_low": "inlet", "x_high": "outlet", "y_low": "inlet", "y_high": "outlet"})


class LauncherTests(unittest.TestCase):
    def test_automatic_choice_prefers_native_openfoam_then_docker(self):
        native = "windforma.system_check.native_openfoam"
        docker = "windforma.system_check.docker_program"
        with patch(native, return_value={"available": True}), patch(docker, return_value="/usr/bin/docker"):
            self.assertIsNone(system_check.resolve_launcher(None))
            self.assertIsNone(system_check.resolve_launcher("auto"))
        with patch(native, return_value={"available": False}), patch(docker, return_value="/usr/bin/docker"):
            self.assertEqual(system_check.resolve_launcher(""), "docker")
            self.assertIsNone(system_check.resolve_launcher("native"))
            self.assertEqual(system_check.resolve_launcher("scripts/openfoam-docker"), "scripts/openfoam-docker")
        with patch(native, return_value={"available": False}), patch(docker, return_value=None):
            self.assertIsNone(system_check.resolve_launcher(None))

    def test_docker_launcher_runs_the_pinned_image_offline_as_the_calling_user(self):
        case = Path("/work/case")
        self.assertEqual(foam_command(case, ["blockMesh"], "docker"),
                         [sys.executable, "-m", "windforma.foam_docker", str(case), "blockMesh"])
        self.assertEqual(foam_command(case, ["blockMesh"], None), ["blockMesh"])
        with patch("windforma.foam_docker.os.getuid", return_value=1000, create=True), \
                patch("windforma.foam_docker.os.getgid", return_value=1001, create=True):
            arguments = foam_docker.run_arguments("docker", case, ["simpleFoam", "-parallel"])
        self.assertEqual(arguments[arguments.index("--user") + 1], "1000:1001")
        self.assertEqual(arguments[arguments.index("--network") + 1], "none")
        self.assertIn(f"type=bind,source={case},target=/case", arguments)
        self.assertEqual(arguments[-2:], ["simpleFoam", "-parallel"])
        self.assertEqual(arguments[arguments.index(foam_docker.IMAGE) - 2:arguments.index(foam_docker.IMAGE)], ["--workdir", "/case"])
        self.assertNotIn("OMPI_ALLOW_RUN_AS_ROOT=1", arguments)
        with patch("windforma.foam_docker.os.getuid", return_value=0, create=True):
            arguments = foam_docker.run_arguments("docker", case, ["simpleFoam"])
        self.assertNotIn("--user", arguments)
        self.assertIn("OMPI_ALLOW_RUN_AS_ROOT=1", arguments)
        with redirect_stderr(StringIO()) as messages:
            with patch("windforma.foam_docker.docker_program", return_value=None):
                self.assertEqual(foam_docker.main([str(Path(__file__).parent), "blockMesh"]), 127)
            self.assertEqual(foam_docker.main(["only-a-case"]), 2)
        self.assertIn("Docker was not found", messages.getvalue())


class FrameFormTests(unittest.TestCase):
    def test_form_converts_units_and_enforces_workspace_limits(self):
        model = json.loads(workspace_frame.model_bytes(VALUES, STORIES))
        self.assertEqual(model["column_lines_x_m"], [-9, -3, 3])
        self.assertEqual(model["column_lines_y_m"], [-6.5, 0, 6.5])
        self.assertEqual(model["youngs_modulus_pa"], 30e9)
        self.assertEqual(model["first_mode_damping_ratio"], 0.02)
        self.assertEqual(model["mass_kg_by_story"]["L10"], 216000)
        self.assertEqual(workspace_frame.positions("0; 4.5\t9"), [0, 4.5, 9])
        self.assertIsNone(workspace_frame.drift_limit(VALUES))
        self.assertEqual(workspace_frame.drift_limit({"drift_limit": " 0.25 "}), "0.25")
        many = ", ".join(str(i) for i in range(MAX_LINES + 1))
        for field, value, message in (("lines_x", "3", "column line positions"), ("lines_x", many, "column line positions"),
                                      ("lines_y", "0, east", "Enter a number"), ("young", "", "Enter a number"),
                                      ("steps", "12.5", "Enter a number"), ("steps", "4001", "workspace runs frames"),
                                      ("mass_3", "-1", "")):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, message):
                workspace_frame.model_bytes({**VALUES, field: value}, STORIES)
        incomplete = {key: value for key, value in VALUES.items() if key != "mass_9"}
        with self.assertRaisesRegex(ValueError, "Complete every frame input"):
            workspace_frame.model_bytes(incomplete, STORIES)
        for value in ("0", "-1", "101", "tight"):
            with self.subTest(limit=value), self.assertRaises(ValueError):
                workspace_frame.drift_limit({"drift_limit": value})
        self.assertEqual(workspace_frame.combination_options(VALUES), [])
        self.assertEqual(workspace_frame.combination_options({**VALUES, "live_load": " 2.5 ", "wind_multiplier": "2"}),
                         ["--live-load", "2.5", "--wind-load-multiplier", "2.0"])
        self.assertEqual(workspace_frame.combination_options(
            {"live_load": "6", "roof_live_load": "1", "wind_multiplier": "1.8", "parking_or_assembly": "yes"}),
            ["--live-load", "6.0", "--roof-live-load", "1.0", "--wind-load-multiplier", "1.8", "--parking-or-assembly"])
        for values, message in (({"roof_live_load": "1"}, "or clear the roof live load and the boxes beside it"),
                                ({"parking_or_assembly": "yes"}, "or clear the roof live load and the boxes beside it"),
                                ({"live_load": "2.5"}, "need both the live load of the floors and the multiplier"),
                                ({"wind_multiplier": "2"}, "need both the live load of the floors and the multiplier"),
                                ({"live_load": "plenty", "wind_multiplier": "2"}, "live load must be a number"),
                                ({"live_load": "-1", "wind_multiplier": "2"}, "live load must be zero or more"),
                                ({"live_load": "2.5", "roof_live_load": "nan", "wind_multiplier": "2"}, "roof live load must be"),
                                ({"live_load": "2.5", "wind_multiplier": "strong"}, "multiplier of the wind loads must be a number"),
                                ({"live_load": "2.5", "wind_multiplier": "0"}, "multiplier of the wind loads must be above zero"),
                                ({"live_load": "2.5", "wind_multiplier": "inf"}, "multiplier of the wind loads must be above zero")):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                workspace_frame.combination_options(values)
        combined = {"live_load": "2.5", "wind_multiplier": "2"}
        beams = {"concrete_strength": "40", "rebar_yield": " 400 ", "stirrup_yield": "500", "bar_centre": "65"}
        self.assertEqual(workspace_frame.analysis_options(VALUES), [])
        self.assertEqual(workspace_frame.analysis_options({**VALUES, **combined, **dict.fromkeys(beams, " ")}),
                         ["--live-load", "2.5", "--wind-load-multiplier", "2.0"])
        self.assertEqual(workspace_frame.analysis_options({**VALUES, **combined, **beams}),
                         ["--live-load", "2.5", "--wind-load-multiplier", "2.0", "--concrete-strength", "40.0",
                          "--rebar-yield", "400.0", "--stirrup-yield", "500.0", "--bar-centre", "65.0"])
        self.assertEqual(workspace_beam_design.NAMES, tuple(beams))
        self.assertEqual(workspace_frame.analysis_options({**VALUES, **combined, **beams, "column_bars": " 4 "})[-2:], ["--column-bars", "4"])
        for values, message in (({**combined, "concrete_strength": "40"}, "needs all four entries"),
                                ({**combined, **beams, "bar_centre": " "}, "Enter all four, or clear all four"),
                                (beams, "Enter the live load of the floors and the multiplier of the wind loads as well"),
                                ({**beams, "live_load": "2.5"}, "need both the live load of the floors and the multiplier"),
                                ({**combined, **beams, "concrete_strength": "strong"}, "Enter a number for: concrete strength f_ck"),
                                ({**combined, **beams, "rebar_yield": "4e"}, "Enter a number for: yield strength of the main bars"),
                                ({**combined, **beams, "stirrup_yield": "x"}, "Enter a number for: yield strength of the stirrups"),
                                ({**combined, **beams, "bar_centre": "-"}, "Enter a number for: concrete face to centre"),
                                ({**combined, "column_bars": "4"}, "uses the strengths and the bar distance of the beam design"),
                                *(({**combined, **beams, "column_bars": bars}, "must be a whole number from 2 to 12")
                                  for bars in ("1", "13", "4.5", "four", "-4"))):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, message):
                workspace_frame.analysis_options(values)
        form = workspace_frame.setup_form("tower <a>", "k", "t", STORIES, {**VALUES, "lines_x": '"><b>'}, "Check <this>")
        for expected in ("Load combinations with gravity (optional)", 'name="live_load" type="number" step="any" min="0" value=""',
                         'name="roof_live_load"', 'name="wind_multiplier"', "Design wind load ÷ CFD load",
                         '<input type="checkbox" name="parking_or_assembly" value="yes">',
                         "<legend>Beam and column reinforcement (optional)</legend>", "Leave all four empty to skip.",
                         'name="concrete_strength" type="number" step="any" min="0" value=""', 'name="rebar_yield"',
                         'name="stirrup_yield"', 'name="bar_centre" type="number" step="any" min="0" value=""',
                         "Concrete face to centre of the main bars (mm)", 'name="column_bars" type="number" step="1" min="2" max="12" value=""'):
            self.assertIn(expected, form)
        self.assertLess(form.index("Load combinations with gravity (optional)"), form.index("Beam and column reinforcement (optional)"))
        kept = workspace_frame.setup_form("tower", "k", "t", STORIES, {**VALUES, "live_load": "2.5", "wind_multiplier": "2",
                                                                      "parking_or_assembly": "yes", **beams, "rebar_yield": "400"})
        for expected in ('name="live_load" type="number" step="any" min="0" value="2.5"',
                         'name="parking_or_assembly" value="yes" checked',
                         'name="concrete_strength" type="number" step="any" min="0" value="40"',
                         'name="rebar_yield" type="number" step="any" min="0" value="400"',
                         'name="stirrup_yield" type="number" step="any" min="0" value="500"',
                         'name="bar_centre" type="number" step="any" min="0" value="65"'):
            self.assertIn(expected, kept)
        self.assertIn('value="tower &lt;a&gt;"', form)
        self.assertIn("Check &lt;this&gt;", form)
        self.assertNotIn('"><b>', form)
        self.assertEqual(form.count('name="mass_'), len(STORIES))

    def test_bundled_analysis_renders_every_section_from_the_record(self):
        page = workspace_frame.render_frame(
            RECORD, heading="Tower <frame>", context="context", back=("Back", "/example"), data_url="/data?a=1&b=2",
            downloads=[("Record", "/file?x=1&y=2", "JSON")], source_changed=True, digest="d" * 64)
        self.assertIn("Tower &lt;frame&gt;", page)
        self.assertIn('data-frame="/data?a=1&amp;b=2"', page)
        self.assertIn("All verification checks passed", page)
        self.assertIn("The pressure case has changed", page)
        self.assertEqual(page.count("data-show-mode="), len(RECORD["modes"]))
        self.assertEqual(page.count('<th scope="row">L'), 9 * len(RECORD["levels"]))
        self.assertNotIn(' style="', page)
        for expected in (
                'aria-labelledby="combinations-heading"', "The largest column compression is <strong>7,127 kN</strong>",
                "The dead load is analysed twice: placed on the finished frame in one step, and placed floor by floor",
                "Every combination takes, for each force, the worse of the two.",
                "Under each gravity load (Dead load D 21,182 kN · Live load L 3,510 kN · Roof live load Lr 156 kN), and under "
                "the dead load placed floor by floor, and under the live loads in each of 4 arrangements, the columns of every story",
                "in story L01 at the column at x -3 m, y 0 m, under 1.2D + 1.6L + 0.5Lr (KDS 41 12 00 Eq. 1.7-2)",
                "The combinations with the wind govern somewhere for: column moment, column shear, beam end moment.",
                "No column goes into tension, not even under the lightest gravity with the wind, 0.9D + 1.0W.",
                "lets its factor in Eq. (1.7-3) and (1.7-4) drop to 0.5",
                "wind from 45°, multiplied by <strong>2</strong>, the multiplier entered for this analysis",
                "<li><span>Eq. 1.7-3</span> 1.2D + 1.6Lr + 0.5W</li>", "<li><span>Eq. 1.7-4</span> 1.2D + 1.0W + 0.5L + 0.5Lr</li>",
                "<li><span>Eq. 1.7-6</span> 0.9D + 1.0W</li>", "the wind acts in its one direction or not at all",
                "so the multiplier is yours to", "Only this wind direction is combined",
                "Gravity loads · passed", "Gravity load enters only the load combinations above;",
                "<dt>Gravity loads</dt><dd>D floor weight · L 2.5 kN/m² · L<sub>r</sub> 1 kN/m² · factor on L 0.5</dd>"):
            self.assertIn(expected, page)
        self.assertNotIn("Eq. 1.7-3W", page)
        plain = {key: value for key, value in RECORD.items()
                 if key not in ("gravity_member_forces", "load_combinations", rc_beams.KEY)}
        plain["checks"] = {key: value for key, value in RECORD["checks"].items()
                           if key not in ("gravity_equilibrium", rc_beams.CHECK)}
        without = workspace_frame.render_frame(plain, heading="h", context="c", back=("Back", "/"), data_url="/d", downloads=[],
                                               digest="d" * 64)
        self.assertEqual(without.count('<th scope="row">L'), 2 * len(RECORD["levels"]))
        for missing in ("combinations-heading", "Gravity loads", "load combinations above", "beams-heading", "Beam design"):
            self.assertNotIn(missing, without)
        self.assertIn("Gravity load,\n      second-order (P-Δ) effects", without)
        lifted = json.loads(json.dumps(RECORD))
        lifted["load_combinations"] = wind_combinations.design_block(RECORD["members"], RECORD["gravity_member_forces"], 60.0)
        pulled = workspace_frame.render_frame(lifted, heading="h", context="c", back=("Back", "/"), data_url="/d", downloads=[],
                                              digest="d" * 64)
        for expected in ("Under 0.9D + 1.0W a column pulls up: <strong>", "so its foundation and splices have to hold it down",
                         '<th scope="col">Column tension (kN)</th>', "multiplied by <strong>60</strong>"):
            self.assertIn(expected, pulled)
        review = workspace_frame.render_frame(
            {**RECORD, "verified": False, "checks": {**RECORD["checks"], "modal_frequencies": False}}, heading="h", context="c",
            back=("Back", "/"), data_url="/d", downloads=[], digest="d" * 64)
        self.assertIn("Review verification checks", review)
        self.assertIn("Modal frequencies · review", review)

    def test_bundled_analysis_renders_the_beam_reinforcement_of_the_record(self):
        def render(record):
            return workspace_frame.render_frame(record, heading="h", context="c", back=("Back", "/"), data_url="/d", downloads=[],
                                                digest="d" * 64)

        def section(page):
            start = page.index('<section class="diagnostics load-combinations beam-design"')
            return page[start:page.index("</section>", start)]

        block = RECORD[rc_beams.KEY]
        page = render(RECORD)
        beams = section(page)
        top = max(block["stories"], key=lambda row: row["top_steel_mm2"]["value"])
        for expected in (
                '<h2 id="beams-heading">Beam reinforcement</h2>',
                '<span class="status within">Every beam works as a 400 × 700 mm section</span>',
                f'Every one of the {len(block["beams"])} beams carries its bending and its shear with tension steel and stirrups alone.',
                f'The most top steel is <strong>{top["top_steel_mm2"]["value"]:,.0f} mm²</strong> (0.81 % of b·d), in story '
                f'{top["id"]} at the Y beam from (-3, -6.5) to (-3, 0) m, at its start, under 1.2D + 1.6L + 0.5Lr.',
                "The most bottom steel is <strong>924 mm²</strong> (0.36 % of b·d), in story L06",
                "a dead load that is the worse of two elastic analyses, with no creep or shrinkage of the columns.",
                "at midspan, under 1.2D + 1.6L + 0.5Lr.",
                "No beam needs more stirrups than the minimum of <strong>395 mm²/m</strong>",
                'aria-label="Largest required beam reinforcement of every story"',
                '<th scope="col">Top steel (mm²)</th>', '<th scope="col">Stirrups (mm²/m)</th>',
                '<tr><th scope="row">L10</th><td>1,470<small>1.4D</small></td>',
                "<dt>Section</dt><dd>400 × 700 mm · effective depth d 635 mm</dd>",
                "<dt>Concrete</dt><dd>f<sub>ck</sub> 40 MPa · ε<sub>cu</sub> 0.0033 · η 1 · β<sub>1</sub> 0.8</dd>",
                "<dd>f<sub>yt</sub> 400 MPa · minimum 395 mm²/m · spacing up to 317.5 mm</dd>",
                "<dd>M<sub>cr</sub> 130.2 kN·m · minimum design moment 1.2 M<sub>cr</sub> = 156.2 kN·m</dd>",
                "<dd>1,273 kN·m · with 7,808 mm² at ε<sub>t</sub> 0.0040</dd>",
                "<dd>V<sub>c</sub> 267.7 kN · φV<sub>c</sub> 200.8 kN</dd>", "<dd>V<sub>s</sub> 1,707 kN</dd>",
                "KDS 14 20 20 for bending and KDS 14 20 22 for shear", "compression\n      steel, which could help, is not designed",
                "M<sub>cr</sub> is that of the\n      rectangle alone", "the seismic detailing of KDS 14 20 80"):
            self.assertIn(expected, beams)
        self.assertNotIn("Beams to review", beams)
        self.assertEqual(beams.count('<th scope="row">L'), len(RECORD["levels"]))
        for expected in ("Beam design strength · passed", "Largest relative difference 3.4e-15.",
                         "<dt>Beam design</dt><dd>f<sub>ck</sub> 40 MPa · f<sub>y</sub> 400 MPa · f<sub>yt</sub> 400 MPa · bar centre "
                         "65 mm · E<sub>c</sub> of KDS 14 20 10 Eq. (4.3-2) for this concrete 30.0 GPa</dd>"):
            self.assertIn(expected, page)
        combined = {key: value for key, value in RECORD.items() if key != rc_beams.KEY}
        combined["checks"] = {key: value for key, value in RECORD["checks"].items() if key != rc_beams.CHECK}
        without = render(combined)
        self.assertEqual(without.count('<th scope="row">L'), 3 * len(RECORD["levels"]))
        for missing in ("beams-heading", "Beam design"):
            self.assertNotIn(missing, without)
        self.assertIn('aria-labelledby="combinations-heading"', without)
        earlier = json.loads(json.dumps(RECORD))
        del earlier["gravity_member_forces"]["construction"]
        del earlier["gravity_member_forces"]["cases"]["dead_staged"]
        del earlier["gravity_member_forces"]["live_arrangements"]
        for name in [name for name in earlier["gravity_member_forces"]["cases"] if "@" in name]:
            del earlier["gravity_member_forces"]["cases"][name]
        saved = render(earlier)
        self.assertEqual(saved.count("This result was saved before Windforma also placed the dead load floor by floor: analyse "
                                     "again to allow for it."), 2)
        self.assertIn("a dead load placed on the finished frame in one step, which can leave too little top steel at the inner "
                      "columns of the upper stories.", section(saved))
        self.assertIn("Roof live load Lr 156 kN), the columns of every story", saved)
        for missing in ("analysed twice", "the worse of two elastic analyses", "under the dead load placed floor by floor"):
            self.assertNotIn(missing, saved)

        weak = json.loads(json.dumps(RECORD))
        rows = weak[rc_beams.KEY]["beams"]
        rows[0]["flexure"]["start"]["top"].update(adequate=False, steel_mm2=None, steel_ratio=None, net_tensile_strain=None,
                                                  reduction_factor=None)
        rows[0]["adequate"] = False
        rows[1]["shear"]["end"]["adequate"] = False
        rows[1]["adequate"] = False
        rows[2]["deep"] = True
        weak[rc_beams.KEY]["adequate"] = False
        weak[rc_beams.KEY]["counts"] = {"beams": len(rows), "flexure_inadequate": 1, "shear_inadequate": 1, "deep": 1}
        weak[rc_beams.KEY]["stories"] = rc_beams.story_rows(RECORD["members"]["beams"], rows)
        failing = section(render(weak))
        for expected in (
                f'<span class="status exceeded">2 of {len(rows)} beams need a larger section</span>',
                '<span class="status review">1 deep beam outside this check</span>',
                f"<strong>2 of {len(rows)} beams cannot carry their forces with this section</strong>: 1 in bending, where tension "
                "steel alone cannot reach the moment within the strain limit of KDS 14 20 20, 4.1.2 (5); 1 in shear, where the "
                "stirrups would have to carry more than KDS 14 20 22, 4.3.4 (9) allows. Make the beams deeper or wider, or raise "
                "the concrete strength, and run again.",
                "1 beam has a clear span of no more than four times the depth. KDS 14 20 20, 4.2.4 calls that a deep beam",
                '<th scope="col">Beams to review</th>', "<td>2 too small, 1 deep</td>", "<td>None</td></tr>"):
            self.assertIn(expected, failing)
        self.assertNotIn("Every beam works", failing)
        weak[rc_beams.KEY]["counts"]["deep"] = 3
        self.assertIn("3 deep beams outside this check", section(render(weak)))
        self.assertIn("3 beams have a clear span", section(render(weak)))

        heavy = json.loads(json.dumps(RECORD))
        entry = heavy[rc_beams.KEY]["beams"][5]["shear"]["end"]
        entry.update(stirrups_mm2_per_m=912.4, governed_by="strength", combination="1.7-4")
        heavy[rc_beams.KEY]["stories"] = rc_beams.story_rows(RECORD["members"]["beams"], heavy[rc_beams.KEY]["beams"])
        self.assertIn("The most stirrup steel is <strong>912 mm²/m</strong>, in story L01 at the X beam from (-3, 6.5) to (3, 6.5) m, "
                      "at its end, under 1.2D + 1.0W + 0.5L + 0.5Lr; the minimum is 395 mm²/m.", section(render(heavy)))
        idle = json.loads(json.dumps(RECORD))
        for row in idle[rc_beams.KEY]["beams"]:
            for faces in row["flexure"].values():
                for found in faces.values():
                    found.update(moment_nm=0.0, sway_raise_nm=0.0, combination=None, design_moment_nm=0.0, governed_by="none", steel_mm2=0.0,
                                 steel_ratio=0.0, net_tensile_strain=None, reduction_factor=None)
            for found in row["shear"].values():
                found.update(stirrups_mm2_per_m=0.0, governed_by="none", spacing_limit_mm=None, steel_n=0.0)
        idle[rc_beams.KEY]["stories"] = rc_beams.story_rows(RECORD["members"]["beams"], idle[rc_beams.KEY]["beams"])
        quiet = section(render(idle))
        for expected in ("No beam needs top steel.", "No beam needs bottom steel.",
                         "No beam needs stirrups for strength or as a minimum.",
                         '<tr><th scope="row">L10</th><td>None</td><td>None</td><td>None</td></tr>'):
            self.assertIn(expected, quiet)

    @unittest.skipUnless(find_spec("openseespy") and find_spec("numpy"), "requires structural extra")
    def test_saved_analysis_replays_from_fingerprinted_inputs(self):
        with TemporaryDirectory() as directory:
            case = Path(directory)
            for filename in ("inputs.json", "stl-summary.json", "building.vtp", "building_pressure.csv"):
                (case / filename).write_bytes((TOWER / filename).read_bytes())
            source = sha256((case / "stl-summary.json").read_bytes()).hexdigest()
            loads, schedule, model = FRAME_LOADS.read_bytes(), FRAME_SCHEDULE.read_bytes(), FRAME_MODEL.read_bytes()
            with self.assertRaisesRegex(ValueError, "pressure case has changed"):
                workspace_frame.run_frame_analysis(case, loads, schedule, model, "outdated")
            self.assertEqual(workspace_frame.saved_frames(case), [])
            key = workspace_frame.run_frame_analysis(case, loads, schedule, model, source, "0.05")
            self.assertEqual(workspace_frame.run_frame_analysis(case, loads, schedule, model, source, "0.05"), key)
            folder = workspace_frame.saved_folder(case, key)
            record = json.loads(workspace_frame.read_saved_file(folder / workspace_frame.RECORD, key))
            self.assertTrue(record["verified"])
            self.assertEqual(record["drift_check"]["limit_pct"], 0.05)
            self.assertEqual(record["base_shear_n"], RECORD["base_shear_n"])
            for filename, raw in ((workspace_frame.MODEL, model), (workspace_frame.LOADS, loads), (workspace_frame.SCHEDULE, schedule)):
                digest = record["sha256"][workspace_frame.INPUT_HASHES[filename]]
                self.assertEqual(workspace_frame.read_saved_file(folder / filename, digest), raw)
            combined = workspace_frame.run_frame_analysis(
                case, loads, schedule, model, source, None, workspace_frame.combination_options(
                    {"live_load": "2.5", "roof_live_load": "1", "wind_multiplier": "2"}))
            kept = json.loads(workspace_frame.read_saved_file(
                workspace_frame.saved_folder(case, combined) / workspace_frame.RECORD, combined))
            self.assertTrue(kept["verified"] and kept["checks"]["gravity_equilibrium"])
            self.assertEqual(kept["gravity_member_forces"]["inputs"], RECORD["gravity_member_forces"]["inputs"])
            self.assertEqual(kept["load_combinations"]["combinations"], RECORD["load_combinations"]["combinations"])
            self.assertEqual(kept["load_combinations"]["wind_load_multiplier"], 2.0)
            self.assertEqual(kept["members"], record["members"])
            self.assertNotIn("load_combinations", record)
            designed = workspace_frame.run_frame_analysis(
                case, loads, schedule, model, source, None, workspace_frame.analysis_options(
                    {"live_load": "2.5", "roof_live_load": "1", "wind_multiplier": "2", "concrete_strength": "40",
                     "rebar_yield": "400", "stirrup_yield": "400", "bar_centre": "65"}))
            sized = json.loads(workspace_frame.read_saved_file(
                workspace_frame.saved_folder(case, designed) / workspace_frame.RECORD, designed))
            self.assertTrue(sized["verified"] and sized["checks"][rc_beams.CHECK])
            self.assertEqual(sized[rc_beams.KEY]["inputs"], RECORD[rc_beams.KEY]["inputs"])
            self.assertEqual(sized[rc_beams.KEY]["counts"], RECORD[rc_beams.KEY]["counts"])
            self.assertEqual(sized["load_combinations"], kept["load_combinations"])
            self.assertNotIn(rc_beams.KEY, kept)
            with self.assertRaisesRegex(ValueError, "between 18 and 90 MPa"):
                workspace_frame.run_frame_analysis(
                    case, loads, schedule, model, source, None, workspace_frame.analysis_options(
                        {"live_load": "2.5", "wind_multiplier": "2", "concrete_strength": "12", "rebar_yield": "400",
                         "stirrup_yield": "400", "bar_centre": "65"}))
            self.assertEqual({saved for saved, _ in workspace_frame.saved_frames(case)}, {key, combined, designed})
            self.assertIn(key[:10], workspace_frame.saved_links(case, "project"))
            (folder / workspace_frame.MODEL).write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                workspace_frame.read_saved_file(folder / workspace_frame.MODEL, record["sha256"]["model"])
            with self.assertRaises(ValueError):
                workspace_frame.saved_folder(case, "../" + key)


class Toolkit:
    def __init__(self):
        self.settings = {}
        self.windows = []
        self.page = None

    def create_window(self, title, url, **options):
        self.windows.append((title, url, options))

    def start(self):
        _, url, _ = self.windows[0]
        connection = HTTPConnection("127.0.0.1", int(url.rsplit(":", 1)[1]), timeout=30)
        connection.request("GET", "/")
        self.page = connection.getresponse().read().decode()
        connection.close()


class SeismicBeamPageTests(unittest.TestCase):
    PAGES = {
        "response spectrum": (SPECTRUM_RECORD, "/example/response-spectrum", (
            "The most top steel is <strong>3,009 mm²</strong> (1.18 % of b·d), in story L03 at the Y beam from (0, -6.5) to "
            "(0, 0) m, at its start, under 1.2D + 1.0E + 0.5L.",
            "The most bottom steel is <strong>1,281 mm²</strong> (0.50 % of b·d), in story L03 at the X beam from (-6, -6.5) to "
            "(0, -6.5) m, at its end, under 1.2D + 1.0E + 0.5L.",
            "The most stirrup steel is <strong>978 mm²/m</strong>, in story L03 at the Y beam from (0, -6.5) to (0, 0) m, at its "
            "start, under 1.2D + 2.0E + 0.5L; the minimum is 395 mm²/m.",
            "set the steel at 172 of the 720 checked faces: at 52 the bottom steel at a column is a third of the strength of the "
            "top steel there, and at 120 the steel is a fifth of the largest strength at either column.",
            '<tr><th scope="row">L10</th><td>1,520<small>1.2D + 1.0E + 0.5L</small></td><td>736<small>0.9D + 1.0E</small></td>'
            "<td>395<small>1.2D + 2.0E + 0.5L</small></td></tr>")),
        "record suite": (SUITE_RECORD, "/example/time-history-suite", (
            "The most top steel is <strong>3,165 mm²</strong> (1.25 % of b·d), in story L02 at the X beam from (-6, 0) to "
            "(0, 0) m, at its start, under 1.2D + 1.0E + 0.5L.",
            "The most bottom steel is <strong>1,619 mm²</strong> (0.64 % of b·d), in story L02 at the X beam from (-6, -6.5) to "
            "(0, -6.5) m, at its end, under 1.2D + 1.0E + 0.5L.",
            "The most stirrup steel is <strong>1,213 mm²/m</strong>, in story L02 at the X beam from (-6, 0) to (0, 0) m, at its "
            "start, under 1.2D + 2.0E + 0.5L; the minimum is 395 mm²/m.",
            "set the steel at 164 of the 720 checked faces: at 44 the bottom steel at a column is a third of the strength of the "
            "top steel there, and at 120 the steel is a fifth of the largest strength at either column.",
            '<tr><th scope="row">L02</th><td>3,165<small>1.2D + 1.0E + 0.5L</small></td><td>1,619<small>1.2D + 1.0E + 0.5L</small></td>'
            "<td>1,213<small>1.2D + 2.0E + 0.5L</small></td></tr>")),
    }

    def render(self, name, record):
        if name == "response spectrum":
            return workspace_spectrum.render_spectrum(record, heading="h", back=("Back", "/time-history"),
                                                      base=self.PAGES[name][1], digest="d" * 64)
        return workspace_suite.render_suite(record, heading="h", back=("Back", "/time-history"), base=self.PAGES[name][1],
                                            link=lambda index, turned=False: None, sample=True, digest="d" * 64)

    @staticmethod
    def section(page):
        start = page.index('<section class="diagnostics load-combinations beam-design"')
        return page[start:page.index("</section>", start)]

    def test_both_seismic_pages_render_the_beam_reinforcement_of_their_records(self):
        for name, (path, base, lines) in self.PAGES.items():
            record = json.loads(path.read_bytes())
            block = record[rc_beams.KEY]
            page = self.render(name, record)
            beams = self.section(page)
            with self.subTest(page=name):
                top = max(block["stories"], key=lambda row: row["top_steel_mm2"]["value"])["top_steel_mm2"]
                self.assertIn(f'The most top steel is <strong>{top["value"]:,.0f} mm²</strong>', beams)
                for expected in (
                        *lines, '<h2 id="beams-heading">Beam reinforcement</h2>',
                        '<span class="status within">Every beam works as a 400 × 700 mm section</span>',
                        f'Every one of the {len(block["beams"])} beams carries its bending and its shear',
                        "with the combination that gives it underneath, or the strength floor of the intermediate moment frame "
                        "that sets it.</p>",
                        "<dt>Stirrups</dt><dd>f<sub>yt</sub> 400 MPa · minimum 395 mm²/m · spacing up to 317.5 mm</dd>",
                        "<dt>Intermediate moment frame</dt><dd>KDS 14 20 80, 4.3 · shear with 2.0E · hoops no further apart than "
                        "158.75 mm over 1,400 mm from each column face</dd>",
                        "<strong>Intermediate moment frame.</strong> KDS 14 20 80, 4.3 asks three more things of the beams",
                        "earthquake load doubled (4.3.3 (3)), so the combination under a stirrup value shows\n      2.0E.",
                        "least a fifth of the largest strength at either column (4.3.4 (1)).",
                        "stirrups over the first 1,400 mm from each column face, twice the beam depth, the first\n      within "
                        "50 mm of the face and the rest no further apart than\n      158.75 mm (a quarter of d, at most 300 mm), 8"
                        "\n      diameters of the thinnest main bar or 24 hoop diameters, whichever is least\n      (4.3.4 (2));",
                        "stirrups no further apart than\n      317.5 mm, half of d (4.3.4 (3)).",
                        "where you place more top steel at a column than is required, take a third and a\n      fifth of its "
                        "strength again.",
                        "of KDS 14 20 80 the grade of the main bars (4.1.5) and the shear "
                        "from the flexural strength of the bars placed, which 4.3.3 (2) allows in place of the doubled earthquake "
                        "load.",
                        "Whether an intermediate moment frame may be used for this building is not checked: KDS 14 20 80, "
                        "4.1.1 (4) asks for a special moment frame where the seismic risk is high, and KDS 41 17 00 limits each "
                        "system by seismic design category and height.",
                        "a dead load that is the worse of two elastic analyses"):
                    self.assertIn(expected, beams)
                for missing in ("Beams to review", "one wind direction", "no beam rules for an ordinary moment frame", ' style="'):
                    self.assertNotIn(missing, beams)
                self.assertEqual(beams.count('<th scope="row">L'), len(record["levels"]))
                self.assertEqual(beams.count("<small>"), 3 * len(record["levels"]))
                for expected in ("Beam design strength · passed",
                                 f'Largest relative difference {record["errors"][rc_beams.ERROR]:.1e}.',
                                 "<dt>Beam design</dt><dd>f<sub>ck</sub> 40 MPa · f<sub>y</sub> 400 MPa · f<sub>yt</sub> 400 MPa · "
                                 "bar centre 65 mm · E<sub>c</sub> of KDS 14 20 10 Eq. (4.3-2) for this concrete 30.0 GPa</dd>",
                                 f'href="{base}?file={workspace_beam_design.FILE}"', workspace_beam_design.FILE_LABEL):
                    self.assertIn(expected, page)
                self.assertLess(page.index('id="combinations-heading"'), page.index('id="beams-heading"'))
                self.assertLess(page.index('id="beams-heading"'), page.index('id="gravity-heading"'))

    def test_a_strength_floor_is_named_where_it_sets_the_steel_of_a_story(self):
        for name, (path, _, _) in self.PAGES.items():
            record = json.loads(path.read_bytes())
            block = record[rc_beams.KEY]
            found = {}
            for index, row in enumerate(block["beams"]):
                for location, faces in row["flexure"].items():
                    for face, entry in faces.items():
                        found.setdefault((face, entry["governed_by"]), (index, location, entry))
            third = found[(rc_beams.BOTTOM, rc_beams.THIRD_OF_TOP)]
            fifth = found[(rc_beams.TOP, rc_beams.FIFTH_OF_LARGEST)]
            self.assertIsNone(fifth[2]["combination"])
            roof = block["stories"][-1]
            roof["bottom_steel_mm2"] = {"value": 9000.0, "member": third[0], "location": third[1],
                                        "combination": third[2]["combination"]}
            roof["top_steel_mm2"] = {"value": 9500.0, "member": fifth[0], "location": fifth[1], "combination": None}
            beams = self.section(self.render(name, record))
            with self.subTest(page=name):
                for expected in (f'<tr><th scope="row">{roof["id"]}</th><td>9,500<small>⅕ of the largest strength at a column'
                                 "</small></td><td>9,000<small>⅓ of the top strength here</small></td>",
                                 "set by ⅕ of the largest strength at a column.", "set by ⅓ of the top strength here."):
                    self.assertIn(expected, beams)

    def test_records_without_the_frame_rules_or_the_combinations_adapt(self):
        for name, (path, _, _) in self.PAGES.items():
            record = json.loads(path.read_bytes())
            plain = json.loads(json.dumps(record))
            block = plain[rc_beams.KEY]
            del block[rc_beams.RULES_KEY]
            for row in block["beams"]:
                for faces in row["flexure"].values():
                    for entry in faces.values():
                        if entry["governed_by"] in workspace_beam_design.FLOORS:
                            entry["governed_by"] = "strength"
            beams = self.section(self.render(name, plain))
            with self.subTest(page=name, case="ordinary"):
                for expected in ("with the combination that gives it underneath.</p>",
                                 "KDS 14 20 80 has no beam rules for an ordinary moment frame: 4.1.1 (2) sends it to the general "
                                 "concrete standards used above, with its own general clause 4.1.",
                                 "4.1.1 (3) and (4) ask for an intermediate or a special moment frame where the seismic risk is "
                                 "moderate or high", "1.2D + 1.0E + 0.5L"):
                    self.assertIn(expected, beams)
                for missing in ("Intermediate moment frame", "2.0E", "strength floor", "hoops"):
                    self.assertNotIn(missing, beams)
            for removed in ((DESIGN_KEY, COMBINATIONS_KEY), (GRAVITY_KEY,), (MEMBERS_KEY,)):
                earlier = json.loads(json.dumps(record))
                holder = earlier
                for key in removed[:-1]:
                    holder = holder[key]
                del holder[removed[-1]]
                with self.subTest(page=name, removed=removed):
                    self.assertFalse(workspace_beam_design.present(earlier))
                    self.assertEqual(workspace_beam_design.design_section(earlier), "")
                    self.assertIsNone(workspace_beam_design.facts_row(earlier))
                    self.assertIsNone(workspace_beam_design.check_item(earlier))
            bare = {key: value for key, value in record.items() if key != rc_beams.KEY}
            bare["checks"] = {key: value for key, value in record["checks"].items() if key != rc_beams.CHECK}
            page = self.render(name, bare)
            with self.subTest(page=name, case="no beam design"):
                for missing in ("beams-heading", "Beam design", workspace_beam_design.FILE):
                    self.assertNotIn(missing, page)

    def test_the_raised_column_moments_in_the_beams_are_explained(self):
        lines = {"wind": ("10.0 kN·m</strong> more, 3.8 % on top, in the X beam from (-9, -6.5) to (-3, -6.5) m, at its start, "
                          "under 1.2D + 1.0W + 0.5L + 0.5Lr."),
                 "response spectrum": ("23.3 kN·m</strong> more, 5.1 % on top, in the Y beam from (6, -6.5) to (6, 0) m, at its "
                                       "start, under 1.2D + 1.0E + 0.5L."),
                 "record suite": ("27.7 kN·m</strong> more, 5.3 % on top, in the X beam from (-6, 6.5) to (0, 6.5) m, at its "
                                  "start, under 1.2D + 1.0E + 0.5L.")}
        for name, path in (("wind", FRAME_RECORD), *((name, page[0]) for name, page in self.PAGES.items())):
            record = json.loads(path.read_bytes())
            joints = record[rc_beams.KEY][rc_beams.JOINTS_KEY]
            design = lambda: " ".join(workspace_beam_design.design_section(record).split())
            with self.subTest(record=name):
                for expected in ("Stories L02, L03, L04 and L05 sway enough for the weight to bend the leaning columns further", lines[name],
                                 "<strong>Beams at columns that sway.</strong>", "Where the stability index Q of a story passes 0.05, "
                                 "KDS 14 20 20, 4.4.7 (5) asks for beams that carry the raised end moments of the columns.",
                                 "largest Q with wind or earthquake 0.069 · raised up to × 1.07 in 4 stories"):
                    self.assertIn(expected, design())
                self.assertNotIn("sways too much", design())
                joints["beyond_limit"] = ["L02"]
                for expected in ('<span class="status exceeded">Story L02 sways too much</span>',
                                 "<strong>In story L02 the raise passes × 1.4</strong>", "make the columns stiffer first"):
                    self.assertIn(expected, design())
                joints["beyond_limit"] = []
                for row in joints["stories"]:
                    row["sway_factor"] = {"x": 1.0, "y": 1.0}
                self.assertIn("No story sways enough to raise the column moments that the beams have to carry.", design())
                self.assertIn(" · not raised</dd>", design())
                self.assertNotIn("The beams above carry the end moments raised for sway", workspace_column_design.design_section(record))
                del record[rc_beams.KEY][rc_beams.JOINTS_KEY]
                self.assertNotIn("Beams at columns that sway", design())
                self.assertNotIn("Column end moments", design())
                self.assertIn("up to × 1.09 here, and the beam reinforcement above does not include that.",
                              " ".join(workspace_column_design.design_section(record).split()))

    def test_form_entries_become_options_only_for_a_system_the_beam_design_covers(self):
        loads = ["--concrete-strength", "40.0", "--rebar-yield", "500.0", "--stirrup-yield", "400.0", "--bar-centre", "60.0"]
        options = workspace_beam_design.options
        for system in ("rc_ordinary_moment_frame", "rc_intermediate_moment_frame", "rc_special_moment_frame"):
            self.assertEqual(options(BEAM_FORM, True, system), loads)
        self.assertEqual(options({}, False, ""), [])
        self.assertEqual(options(dict.fromkeys(BEAM_FORM, "  "), True, "rc_special_moment_frame"), [])
        for arguments, message in (
                ((BEAM_FORM, False, ""), "Choose the structural system and the seismic class and enter the live load of the "
                                         "floors as well."),
                ((BEAM_FORM, False, "rc_intermediate_moment_frame"), "Choose the structural system and the seismic class"),
                ((BEAM_FORM, True, "steel_ordinary_moment_frame"),
                 r"needs a reinforced concrete moment frame\. Choose one, or leave the beam design out: clear its four entries\."),
                (({**BEAM_FORM, "stirrup_yield": ""}, True, "rc_intermediate_moment_frame"), "Enter all four, or clear all four"),
                (({**BEAM_FORM, "concrete_strength": "c40"}, True, "rc_intermediate_moment_frame"),
                 "Enter a number for: concrete strength f_ck")):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, message):
                options(*arguments)


class BarPageTests(unittest.TestCase):
    RECORDS = {name: json.loads(path.read_bytes()) for name, path in (("wind", FRAME_RECORD), ("spectrum", SPECTRUM_RECORD),
                                                                      ("suite", SUITE_RECORD))}

    def section(self, report):
        return " ".join(workspace_bar_layout.design_section(report).split())

    def changed(self, name="spectrum"):
        report = json.loads(json.dumps(self.RECORDS[name]))
        return report, report[rc_bars.KEY]

    def test_each_record_shows_its_bars(self):
        lines = {"wind": ("the thinnest that keeps every beam in one layer", "Lap the top bars near midspan", "2-D25 all the way", "+2-D25, 1,300", "12.9 t</strong> with these lengths, 12 % less",
                          "<td>1,300 · 1,950</td><td>None</td></tr>", "Seismic detailing is not included."),
                 "spectrum": ("Two layers of bars in 22 of 120 beams", "<small>in layers of 5 + 1</small>", "first 1,400 mm", "first 700 mm",
                              "now uses <strong>75 %</strong> of its strength instead of 61 %", "is <strong>1.35</strong> in story L10",
                              "allows no lap where a member may yield", "<td>D10 @ 125</td>",
                              "16.0 t</strong> with these lengths, 22 % less", "Beams with one-sided bottom bars", "3-D25 all the way"),
                 "suite": ("Two layers of bars in 40 of 120 beams", "now uses <strong>84 %</strong>", "<td>D10 @ 100</td>")}
        for name, report in self.RECORDS.items():
            section = self.section(report)
            with self.subTest(record=name):
                for expected in (*lines[name], "Every bar fits and every check passes with the bars as placed", "Beam bars are <strong>D25</strong>",
                                 "Columns have 12 main bars of <strong>D25</strong>", "<td>12-D25<small>1.24 % of the section</small></td>",
                                 "<td>1,260 mm</td><td>1,630 mm</td>", "<td>580 mm</td><td>760 mm</td><td>740 mm</td>", 'role="img"',
                                 "not a construction drawing", "43 mm · at least 30 mm"):
                    self.assertIn(expected, section)
                self.assertEqual(section.count('<th scope="row">L'), 3 * len(report["levels"]))
                part = report[rc_bars.KEY]["beams"]
                row = part["beams"][workspace_bar_layout.fullest(report[rc_bars.KEY])]["faces"]
                end = max(("start", "end"), key=lambda place: row[place]["top"]["bars"])
                self.assertEqual(section.count('class="layout-bar"'),
                                 sum(row[place][face]["bars"] for place in (end, "midspan") for face in ("top", "bottom")) + 12)
                for missing in (' style="', ">None mm", "to review", "What to change"):
                    self.assertNotIn(missing, section)
                self.assertIn(f'{report["errors"][rc_bars.ERROR]:.1e}', workspace_bar_layout.check_item(report)[2])
                plain = {key: value for key, value in report.items() if key != rc_bars.KEY}
                self.assertEqual((workspace_bar_layout.design_section(plain), workspace_bar_layout.facts_row(plain),
                                  workspace_bar_layout.check_item(plain), workspace_bar_layout.files(plain)), ("", None, None, ()))
                self.assertIn("anchorage and splices of the bars", workspace_beam_design.design_section(plain))
                self.assertNotIn("anchorage and splices of the bars", workspace_beam_design.design_section(report))

    def test_an_arrangement_that_does_not_work_says_what_to_change(self):
        report, block = self.changed()
        block["adequate"] = False
        block["beams"].update(cover_adequate=False, hook_fits=False, skin_bars_needed=True)
        block["beams"]["counts"].update(not_arranged=1, flexure_inadequate=3, do_not_fit=2, stirrups_too_close=1, shear_inadequate=2)
        block["columns"]["counts"].update(steel_short=4, ties_too_close=1, closer_ties=5, no_crosstie_bar=5, above_splice_ratio=9)
        block["joints"]["counts"].update(inadequate=1, no_beam_steel=2)
        block["beams"]["stories"][0].update(inadequate=2, top_at_midspan=None)
        block["columns"]["stories"][0].update(laps_fit=False, inadequate=3, utilization=None)
        section = self.section(report)
        for expected in ("This arrangement does not work yet", "<strong>What to change:</strong>", "enter a larger distance to the bar centre",
                         "the hook of a D25 beam bar does not fit", "1 beam has no bars", "3 beams cannot be given enough well-placed bars, 2 of them",
                         "2 beams are too small for the shear", "1 beam needs stirrups less than 100 mm apart", "4 columns have less steel",
                         "1 column needs ties less than 100 mm apart", "5 columns need a crosstie but have corner bars only",
                         "1 joint is overloaded", "2 joints are not checked", "Closer ties in 5 columns", "KDS 41 17 00, 9.5.1 (2)",
                         "9 columns are above that", "lap half of them at a time", "also need thin bars along their sides",
                         '<th scope="col">Beams to review</th>', '<th scope="col">Columns to review</th>', "<td>Not placed</td>", "<td>Not known</td>"):
            self.assertIn(expected, section)
        self.assertNotIn("Every bar fits", section)

    def test_the_ends_of_the_bars_are_drawn_and_explained(self):
        report, block = self.changed()
        self.assertEqual([name for name, _ in workspace_bar_layout.files(report)], ["beam-bars.csv", "column-bars.csv", "beam-cutoffs.csv",
                                                                                   "reinforcement.dxf"])
        self.assertIn("Moments along the beams", workspace_bar_layout.cutoff_item(report))
        cutoffs = block["beams"]["cutoffs"]
        cuts = block["beams"]["beams"][cutoffs["drawn"]["member"]]["cutoffs"]
        cuts["bottom"]["start"]["short_of_column"] = [{"bars": 1, "from_mm": 2650.0}]
        cutoffs["counts"].update(too_weak_between=1, bars_too_thick_at_inflection=2)
        block["adequate"] = False
        section = self.section(report)
        for expected in ("1 more bottom bars begin 2,650 mm from the start column", "+1-D25 from 2,650", "2-D25 all the way",
                         "1 beam is too weak somewhere between the columns", "the bottom bars of 2 beams are too thick"):
            self.assertIn(expected, section)
        block["beams"].pop("cutoffs")
        earlier = self.section(report)
        self.assertNotIn("Where the beam bars may end", earlier)
        self.assertIn("too narrow for two bars side by side", earlier)
        report["checks"].pop(rc_cutoffs.CHECK)
        self.assertIn("saved before Windforma worked out where bars may end", self.section(report))
        self.assertIsNone(workspace_bar_layout.cutoff_item(report))

    def test_a_result_without_columns_or_bars_still_renders(self):
        report, block = self.changed()
        block.pop("columns")
        section = self.section(report)
        self.assertNotIn("<h3>Columns</h3>", section)
        self.assertNotIn("Column bars, ", section)
        self.assertEqual([name for name, _ in workspace_bar_layout.files(report)], ["beam-bars.csv", "beam-cutoffs.csv", "reinforcement.dxf"])
        block["beams"]["cutoffs"]["drawn"] = None
        block["beams"]["beams"] = [None] * len(block["beams"]["beams"])
        del block["beams"]["marks"]
        self.assertNotIn("<svg", self.section(report))

    def test_ties_are_drawn_at_the_bars_they_hold(self):
        for bars, legs, expected in ((4, 4, [1, 2]), (4, 3, [2]), (5, 3, [2]), (6, 4, [2, 4]), (3, 2, []), (3, 3, [1]), (2, 3, [])):
            self.assertEqual(workspace_bar_layout.held(bars, legs), expected, (bars, legs))
        self.assertEqual(workspace_bar_layout.spread(3, 5), [0, 4, 1])

    def test_forms_offer_the_sizes_and_check_them(self):
        fields = workspace_bar_layout.fields({"beam_bar": "D22"})
        self.assertIn('<option value="D22" selected>D22</option>', fields)
        self.assertEqual(fields.count("Let Windforma choose"), 3)
        for form in (workspace_time_history.setup_form("token", {"tie_bar": "D13"}), workspace_bar_layout.fields({"tie_bar": "D13"})):
            self.assertIn('<option value="D13" selected>D13</option>', form)
        choices = {"beam_bar": "D22", "column_bar": "D29", "tie_bar": ""}
        self.assertEqual(workspace_bar_layout.options(choices, ["x"], ["y"]), ["--beam-bar", "D22", "--column-bar", "D29"])
        self.assertEqual(workspace_bar_layout.options({}, [], []), [])
        for beams, columns, values, message in ((["x"], ["y"], {"beam_bar": "D10"}, "choose one of"), ([], [], {"tie_bar": "D10"}, "four values"),
                                                (["x"], [], {"column_bar": "D25"}, "along each column face")):
            with self.assertRaisesRegex(ValueError, message):
                workspace_bar_layout.options(values, beams, columns)


class SpecialFramePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_rc_special import designed

        cls.report = json.loads(json.dumps(designed()[0]))

    def shown(self, module, report=None):
        return " ".join(module.design_section(report or self.report).split())

    def test_every_section_speaks_of_the_special_frame(self):
        for module, lines in (
                (workspace_beam_design, ("<strong>The stirrups above are only the first step</strong>", "half of the top strength there",
                                         "KDS 14 20 80, 4.4 · hoops", "seismic grade S of KS D 3504", "strength floors of the special moment frame")),
                (workspace_column_design, ("at most 6 % of steel", "enough of them to hold the concrete core together")),
                (workspace_joint_design, ("at least 1.2 times those of the beams", "may be at most a 20th of the column depth thick, here D35",
                                          "KDS 14 20 80, 4.6.4 (1)", "The close ties of the column ends run on through the joint",
                                          "written for special moment frames such as this one")),
                (workspace_bar_layout, ('<h3>Special moment frame</h3>', "<small>3 legs</small>", "<td>D16 @ 100<small>3 legs each way</small></td>",
                                        "<td>400 mm</td><td>at least 250 mm</td><td>4.4.1 (2)</td><td>Met</td>",
                                        "Lap the column bars in the middle half of their height as tension laps", "at most 2.5 %",
                                        "Stirrups have two legs, and more where bars between the corners must be held."))):
            section = self.shown(module)
            for expected in lines:
                self.assertIn(expected, section)
            self.assertNotIn("ntermediate moment frame", section)
            self.assertNotIn("shorter lap in compression", section)
        section = self.shown(workspace_bar_layout)
        self.assertEqual(section.count('<th scope="row">L'), 4 * len(self.report["levels"]))
        part = self.report[rc_bars.KEY]["beams"]
        roof = [row["stirrups"]["capacity"]["ends"]["shear_n"] for beam, row in zip(self.report[MEMBERS_KEY]["beams"], part["beams"], strict=True)
                if beam["level"] == "L10"]
        self.assertIn(f'<th scope="row">L10</th><td>{max(roof) / 1000:,.0f}</td>', section)

    def test_what_fails_is_named(self):
        report = json.loads(json.dumps(self.report))
        block = report[rc_bars.KEY]
        block["adequate"] = False
        block["beams"]["hook_fits"] = False
        block["joints"]["counts"].update(inadequate=4, weaker_columns=3)
        block["special_frame"]["limits"][3]["adequate"] = False
        report[rc_joints.KEY]["counts"].update(inadequate=4, weaker_columns=3)
        for expected in ("a D25 beam bar is too thick for the depth of the columns", "columns that are not strong enough against the beams (3)",
                         "the size limits of a special moment frame are not met: width of the beams", "<strong>Not met</strong>"):
            self.assertIn(expected, self.shown(workspace_bar_layout, report))
        for expected in ("Columns not strong enough against the beams at 3", "or have columns that are not strong enough before the beams",
                         "make the columns larger or give them more or thicker bars"):
            self.assertIn(expected, self.shown(workspace_joint_design, report))


class JointPageTests(unittest.TestCase):
    RECORDS = {name: json.loads(path.read_bytes()) for name, path in (("wind", FRAME_RECORD), ("spectrum", SPECTRUM_RECORD),
                                                                      ("suite", SUITE_RECORD))}

    def section(self, report):
        return " ".join(workspace_joint_design.design_section(report).split())

    def changed(self, name="spectrum"):
        report = json.loads(json.dumps(self.RECORDS[name]))
        return report, report[rc_joints.KEY]

    def test_each_record_shows_its_joints(self):
        lines = {
            "wind": ("in story L09, along Y: a shear of <strong>823 kN</strong> against a design strength of 2,324 kN",
                     "The bars pull on one side of the beam and its concrete pushes back on the other",
                     "with nothing taken off for the column", "<dd>f<sub>y</sub> = 400 MPa</dd>", "<dd>up to D35, both ways</dd>",
                     "KDS 14 20 22, 4.10 (1) asks that the column ties be designed for the shear from the moments passed on at a joint",
                     "no further apart than 16 main bar diameters, 48 tie diameters or 350 mm (that last limit need not go below 200 mm)",
                     "The seismic detailing of KDS 14 20 80 is not included."),
            "spectrum": ("The hardest-worked joint is on top of the column at (0, 0) m in story L02, along Y: a shear of <strong>1,423 "
                         "kN</strong> against a design strength of 2,324 kN, <strong>61 %</strong>.",
                         "room for at least <strong>1,801 mm²</strong> more beam steel", "less what the column above takes away",
                         "the lowest ratio of bending strengths is <strong>1.74</strong>", "Top bars 1,267 kN", "Bottom bars 405 kN",
                         "Column 249 kN", "<dd>1.25 f<sub>y</sub> = 500 MPa</dd>", "<dd>up to D25, both ways</dd>"),
            "suite": ("less what the column above takes away", "Columns stronger than the beams</span>")}
        for name, report in self.RECORDS.items():
            section = self.section(report)
            with self.subTest(record=name):
                for expected in (*lines[name], '<h2 id="joints-heading">Beam-column joints</h2>',
                                 '<span class="status within">Every joint carries the shear of the required beam steel</span>',
                                 "All 90 joints carry the shear that the required beam steel puts on them.",
                                 "<dd>700 × 700 mm, both ways</dd>", "<dd>692 mm²/m, both ways</dd>", 'role="img"',
                                 "often 5 to 10 times the least area shown here"):
                    self.assertIn(expected, section)
                self.assertEqual(section.count('<tr><th scope="row">L'), len(report["levels"]))
                for missing in ("Joints to review", ' style="', "None", "No earthquake was analysed"):
                    self.assertNotIn(missing, section)
                for seismic in ("Columns ÷ beams", "<strong>Columns stronger than beams.</strong>", "9.5.3", "no further apart than 8 main"):
                    self.assertEqual(seismic in section, name != "wind")
                self.assertEqual(workspace_joint_design.facts_row(report)[0], "Joint check")
                self.assertIn(f'{report["errors"][rc_joints.ERROR]:.1e}', workspace_joint_design.check_item(report)[2])
                plain = {key: value for key, value in report.items() if key != rc_joints.KEY}
                self.assertEqual((workspace_joint_design.design_section(plain), workspace_joint_design.facts_row(plain),
                                  workspace_joint_design.check_item(plain)), ("", None, None))

    def test_joints_that_fail_or_were_not_checked_are_explained(self):
        report, block = self.changed()
        block["counts"].update(inadequate=2, no_beam_steel=1, sways_too_far=3, weaker_columns=4, not_compared=5)
        block["stories"][0].update(inadequate=2, not_checked=1)
        block["stories"][1].update(utilization=None, spare_steel_mm2=None, strength_ratio=None, not_checked=3)
        block["stories"][9].update(weaker_columns=4)
        block["stories"][9]["strength_ratio"]["value"] = 0.87
        block["hooks"]["x"].update(largest_bar=None, length_mm=None)
        block["hooks"]["y"].update(roof_ties_mm=76.2)
        block["beam_wider_than_column"]["y"] = True
        section = self.section(report)
        for expected in ('<span class="status exceeded">2 of 90 joints need a larger column</span>',
                         '<span class="status exceeded">No hooked beam bar fits in the column</span>',
                         '<span class="status review">4 of 90 joints not checked</span>',
                         '<span class="status review">Columns not stronger than the beams at 4</span>',
                         "<strong>1 joint is not checked</strong>: a beam that meets there needs a larger section",
                         "<strong>3 joints are not checked</strong>: a story next to it sways beyond the limit",
                         "No beam bar can be anchored at the edge columns along X", "At <strong>4 joints</strong> the columns are not stronger",
                         "is <strong>0.87</strong>", "5 joints have no comparison", "<td>2 over the limit, 1 not checked</td>",
                         "<td>0.87<small>4 joints not above 1</small></td>", "<td>Not compared</td>",
                         "<td>Not checked</td><td>Not checked</td>", "none fits along X · up to D25 along Y",
                         "<strong>no bar</strong> in the 615 mm available along X", "76 mm along Y for the bar above",
                         "<strong>The beams along Y are wider than the column.</strong>",
                         "must have ties no further apart than <strong>350 mm</strong>"):
            self.assertIn(expected, section)
        self.assertNotIn("Every joint carries", section)
        for expected in ("The bar arrangement below compares them again with the bars as placed.", "Every checked joint has room",
                         '<span class="status review">Columns and beams not compared at 5 joints</span>',
                         "because the joint is not checked or the steel of a column there is not known",
                         "even a D10 hook is longer than the room for it inside the column"):
            self.assertIn(expected, section)

    def test_a_frame_without_column_bars_asks_for_them(self):
        report, block = self.changed()
        del report[rc_columns.KEY]
        for key in ("weaker_columns", "not_compared"):
            del block["counts"][key]
        for row in block["stories"]:
            del row["strength_ratio"], row["weaker_columns"]
        block["directions_shaken"] = ["x"]
        section = self.section(report)
        for expected in ('<span class="status review">Columns and beams not compared</span>',
                         "enter the main bars along each column face to have it worked out",
                         "<strong>No earthquake was analysed along Y</strong>"):
            self.assertIn(expected, section)
        self.assertNotIn("Columns ÷ beams", section)

    def test_the_column_pushes_against_the_bars_that_pull(self):
        report, block = self.changed()
        entry = block["stories"][1]["utilization"]
        part = block["joints"][entry["member"]][entry["direction"]]
        figure = workspace_joint_design.joint_figure(report, block)
        self.assertIn('<line class="joint-column" x1="234" y1="42" x2="194" y2="42"/>', figure)
        part.update(beams=1, top_steel_mm2=600.0, bottom_steel_mm2=1800.0)
        figure = workspace_joint_design.joint_figure(report, block)
        self.assertIn('<line class="joint-column" x1="186" y1="42" x2="226" y2="42"/>', figure)
        self.assertIn("the bottom bars pull with 900 kN", figure)
        self.assertNotIn("Top bars", figure)

    def test_directions_stories_and_the_roof_are_shown_where_they_belong(self):
        report, block = self.changed()
        block["sections"]["y"].update(width_mm=500.0, depth_mm=650.0)
        block["hoops"]["mm2_per_m"]["y"] = 555.0
        entry = block["stories"][1]["utilization"]
        joint = block["joints"][entry["member"]]
        block["counts"]["not_compared"] = 3
        section = self.section(report)
        for expected in ("<dd>700 × 700 mm along X · 500 × 650 mm along Y</dd>", "<dd>692 mm²/m along X · 555 mm²/m along Y</dd>",
                         '<polygon class="joint-bar" points="324,121 316,117 316,125"/>',
                         '<polygon class="joint-bar" points="96,171 104,167 104,175"/>',
                         '<rect class="joint-member" x="170" y="24" width="80" height="244"/>'):
            self.assertIn(expected, section)
        self.assertNotIn("Columns stronger than the beams</span>", section)
        listed = re.findall(r'<tr><th scope="row">(L\d+)</th>', section)
        self.assertEqual(listed, [f"L{number:02d}" for number in range(10, 0, -1)])
        joint["roof"] = True
        joint[entry["direction"]].update(column_shear_n=0.0)
        figure = workspace_joint_design.joint_figure(report, block)
        self.assertIn('<rect class="joint-member" x="170" y="112" width="80" height="156"/>', figure)
        self.assertNotIn("joint-column", figure)
        self.assertIn("with nothing taken off for the column", figure)

    def test_no_drawing_is_shown_when_no_joint_could_be_checked(self):
        report, block = self.changed("wind")
        for row in block["stories"]:
            row.update(utilization=None, spare_steel_mm2=None, not_checked=9)
        block["counts"]["no_beam_steel"] = 90
        section = self.section(report)
        self.assertNotIn("<svg", section)
        self.assertIn("90 joints are not checked", section)


class ColumnPageTests(unittest.TestCase):
    RECORDS = {name: json.loads(path.read_bytes()) for name, path in (("wind", FRAME_RECORD), ("spectrum", SPECTRUM_RECORD),
                                                                      ("suite", SUITE_RECORD))}

    def test_each_record_shows_its_column_reinforcement(self):
        lines = {
            "wind": ("74 %</strong> of its strength: the column at (-3, 0) m in story L01, under 1.2D + 1.6L + 0.5Lr.",
                     "No column needs ties for shear; the spacing limits below still apply.",
                     "The seismic detailing of KDS 14 20 80 is not included."),
            "spectrum": ("74 %</strong> of its strength: the column at (0, 0) m in story L01, under 1.2D + 1.6L + 0.5Lr.",
                         "No column needs more ties for shear than the minimum of <strong>692 mm²/m</strong>",
                         "asks two more things of these columns", "over 700 mm at each end of the column, no further apart than"),
            "suite": ("89 %</strong> of its strength", "No column needs more ties for shear than the minimum of <strong>692 mm²/m</strong>",
                      "earthquake load doubled (4.3.3 (3))")}
        for name, report in self.RECORDS.items():
            section = workspace_column_design.design_section(report)
            with self.subTest(record=name):
                for expected in (*lines[name], '<h2 id="columns-heading">Column reinforcement</h2>',
                                 '<span class="status within">Every column works as a 700 × 700 mm section</span>',
                                 "Every one of the 90 columns carries its axial force, bending and shear.",
                                 "None needs more main bars than the minimum of <strong>4,900 mm²</strong> (1 % of the section).",
                                 "45 columns are slender", "by a factor of up to <strong>1.17</strong>",
                                 "12 equal bars, 4 along each face", "9,596 kN with the least steel · 16,124 kN with the most",
                                 "571.7 mm along X", "16 main bar diameters, 48 tie diameters",
                                 "The beams above carry the end moments raised for sway, as 4.4.7 (5) asks."):
                    self.assertIn(expected, " ".join(section.split()))
                self.assertEqual(section.count('<tr><th scope="row">L'), len(report["levels"]))
                for missing in ("Columns to review", ' style="'):
                    self.assertNotIn(missing, section)
                self.assertEqual("Intermediate moment frame" in section, name != "wind")
                self.assertEqual(workspace_column_design.facts_row(report)[0], "Column design")
                self.assertIn(f'{report["errors"][rc_columns.ERROR]:.1e}', workspace_column_design.check_item(report)[2])
                plain = {key: value for key, value in report.items() if key != rc_columns.KEY}
                self.assertEqual((workspace_column_design.design_section(plain), workspace_column_design.facts_row(plain),
                                  workspace_column_design.check_item(plain)), ("", None, None))
                beams = workspace_beam_design.design_section(plain)
                self.assertEqual("the grade of the main bars (4.1.5), the columns and the shear" in beams, name != "wind")
                earlier = {key: value for key, value in plain.items() if key != rc_joints.KEY}
                self.assertEqual("the columns, the joints (4.3.5) and the shear" in workspace_beam_design.design_section(earlier),
                                 name != "wind")
                self.assertNotIn("the joints (4.3.5)", workspace_beam_design.design_section(report))
                self.assertNotIn("the beam-column joints", section)
                earlier = " ".join(workspace_column_design.design_section(
                    {key: value for key, value in report.items() if key not in (rc_joints.KEY, rc_bars.KEY)}).split())
                self.assertIn("splices, the beam-column joints, torsion", earlier)
                self.assertEqual("is not compared</strong> (KDS 41 17 00, 9.5.1)" in earlier, name != "wind")
                self.assertEqual("(KDS 41 17 00, 9.5.1) is compared under the joints below." in section, name != "wind")

    def test_columns_that_are_too_small_are_counted_and_explained(self):
        report = json.loads(json.dumps(self.RECORDS["spectrum"]))
        block = report[rc_columns.KEY]
        rows, stories = block["columns"], {row["id"]: row for row in block["stories"]}
        rows[0]["adequate"] = rows[1]["adequate"] = rows[2]["adequate"] = block["adequate"] = False
        block["counts"].update(flexure_inadequate=1, shear_inadequate=1, unstable=1, above_splice_ratio=2)
        stories["L01"].update(inadequate=3, steel_mm2=None)
        stories["L02"]["steel_mm2"].update(value=20000.0, ratio=20000 / 490000, governed_by="strength")
        stories["L03"]["ties_mm2_per_m"].update(value=1234.0, governed_by="strength", combination="1.7-5")
        section = " ".join(workspace_column_design.design_section(report).split())
        for expected in ('<span class="status exceeded">3 of 90 columns need a larger section</span>',
                         '<span class="status review">2 above 4 % steel</span>', "1 would need more than 8 % of main steel",
                         "1 would need ties that carry more shear", "raised by more than 1.4 times", "Make the columns larger",
                         "The most main steel is <strong>20,000 mm²</strong> (4.08 % of the section)",
                         "The most ties are <strong>1,234 mm²/m</strong>", "under 1.2D + 2.0E + 0.5L.", "2 columns need more than 4 %",
                         "Columns to review", "<td>3 too small</td>", "<td>Too small<small>needs a larger section</small></td>"):
            self.assertIn(expected, section)

    def test_time_history_form_keeps_the_column_bars(self):
        self.assertTrue(set(workspace_column_design.NAMES) <= set(workspace_time_history.FIELD_NAMES))
        form = workspace_time_history.setup_form("token", {"design_system": "rc_intermediate_moment_frame", "column_bars": "5"})
        self.assertIn("Main bars along each column face", form)
        self.assertRegex(form, r'<input[^>]*name="column_bars"[^>]*value="5"')


class DesktopTests(unittest.TestCase):
    def test_window_serves_the_workspace_until_it_closes(self):
        toolkit = Toolkit()
        with TemporaryDirectory() as root, patch("windforma.workspace.WorkspaceHandler.log_message"):
            self.assertEqual(desktop.open_app(Path(root), launcher="native", toolkit=toolkit), "window")
        title, url, options = toolkit.windows[0]
        self.assertEqual(title, "Windforma")
        self.assertRegex(url, r"^http://127\.0\.0\.1:\d+$")
        self.assertEqual(options["min_size"], desktop.SMALLEST)
        self.assertTrue(toolkit.settings["ALLOW_DOWNLOADS"])
        self.assertIn('class="app-sidebar"', toolkit.page)
        with self.assertRaises(OSError):
            HTTPConnection("127.0.0.1", int(url.rsplit(":", 1)[1]), timeout=2).request("GET", "/")

    def test_browser_opens_when_no_window_toolkit_is_installed(self):
        opened = []
        with TemporaryDirectory() as root, patch("windforma.desktop.window_toolkit", return_value=None), \
                patch("windforma.desktop.webbrowser.open", side_effect=opened.append), \
                patch("http.server.ThreadingHTTPServer.serve_forever", side_effect=KeyboardInterrupt), \
                patch("builtins.print"):
            self.assertEqual(desktop.open_app(Path(root), launcher="native"), "browser")
        self.assertRegex(opened[0], r"^http://127\.0\.0\.1:\d+$")
