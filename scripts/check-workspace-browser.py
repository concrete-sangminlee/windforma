"""Verify OpenFOAM setup, OpenSees analyses, structural exports, and matched scenes in the installed browser app."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from math import inf
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

from playwright.sync_api import sync_playwright
from windforma.config import Job
from windforma.stl import decode_stl
from windforma.stl_transform import ascii_surface
from windforma.surface_preview import PREVIEW_FOLDER
from windforma.workspace_design import calculate_worksheet
from windforma.workspace_example import (
    COLUMN_BARS, EXAMPLE_SCHEDULE, FRAME_BEAMS, FRAME_COMBINATION, FRAME_RECORD, GUST_HISTORY, SEISMIC_BEAMS, SEISMIC_RECORD, SPECTRUM_RECORD,
    SUITE_RECORD, SUITE_RECORDS, TOWER,
)
from windforma.workspace_runs import STL_MESH_ATTEMPT, verify_workspace_stl_mesh


REPOSITORY = Path(__file__).resolve().parents[1]
GEOMETRY = REPOSITORY / "examples/geometry/trapezoid.stl"
SCHEDULE = REPOSITORY / "examples/geometry/trapezoid-stories.csv"
TAPS = REPOSITORY / "examples/geometry/trapezoid-taps.csv"
FURTHEST = r"Time history at \d+\.\d\d s, when the roof is furthest from rest · displacement × [\d,]+"
MODE_SHAPE = r"Mode \d+ · \d+\.\d{3} s · (sway [XY]|torsion) · mode shape, normalised"
CASE_NAME = "browser-stl-45"
ISOLATED_NAME = "browser-isolated-45"


def follow_navigation(page, name: str) -> None:
    menu = page.get_by_role("button", name="Open navigation")
    if menu.is_visible():
        menu.click()
    page.get_by_role("navigation", name="Primary").get_by_role("link", name=name, exact=True).click()


def audit_accessibility(page, output: Path, stage: str) -> None:
    violations = page.evaluate("""async () => (await axe.run()).violations.map(({id, impact, nodes}) => ({
        id, impact, selectors: nodes.map(node => node.target)
    }))""")
    (output / f"accessibility-{stage}.json").write_text(json.dumps(violations, indent=2) + "\n", encoding="utf-8")
    assert not violations, f"{stage} accessibility violations: {violations}"


PRINT_STATE = """() => {
    const root = document.documentElement;
    const shown = selector => [...document.querySelectorAll(selector)].filter(item => item.getClientRects().length).length;
    const drawn = [...document.querySelectorAll(".viewport-print")].map(sheet => {
        if (!sheet.width || !sheet.height) return [0, 0];
        const pixels = sheet.getContext("2d").getImageData(0, 0, sheet.width, sheet.height).data;
        let inked = 0;
        for (let index = 3; index < pixels.length; index += 4) if (pixels[index]) inked += 1;
        const box = sheet.getBoundingClientRect();
        return [inked / (sheet.width * sheet.height), sheet.width / sheet.height * box.height / box.width];
    });
    return {
        printing: root.hasAttribute("data-printing"), theme: root.dataset.theme,
        charts: [...document.querySelectorAll(".chart-plot svg")].map(chart => chart.getAttribute("viewBox")),
        page: document.querySelector("main").getBoundingClientRect().width,
        widest: Math.max(...[...document.querySelectorAll("main table, main .chart-card, main .panel")].map(item => item.getBoundingClientRect().width)),
        chrome: shown(".app-sidebar, .app-topbar, .case-nav, .exports, .frame-controls, .transport, main button, .screen-only"),
        sheet: shown(".report-sheet"), fingerprint: document.querySelector(".report-record code").textContent,
        printed: document.querySelector("[data-printed]").textContent, caption: shown(".stage-caption"), drawn,
        legend: [...document.querySelectorAll(".stage-caption")].map(item => item.textContent).join(""),
    };
}"""


def check_printed_report(page, output: Path, stage: str, record: bytes, *, view: bool, reduced_motion: bool = False,
                         legend: str = FURTHEST) -> None:
    page.emulate_media(reduced_motion="reduce" if reduced_motion else "no-preference")
    page.get_by_role("button", name="Print report").wait_for()
    page.locator(".chart-plot svg path.series").first.wait_for()
    page.get_by_role("button", name="Switch to dark theme").click()
    before = page.evaluate(PRINT_STATE)
    assert (before["printing"], before["theme"], before["sheet"], before["caption"]) == (False, "dark", 0, 0), before
    page.evaluate("addEventListener('beforeprint', () => { window.printState = (" + PRINT_STATE + ")(); })")
    target = output / f"report-{stage}.pdf"
    page.pdf(path=target, format="A4")
    printed = page.evaluate("window.printState")
    assert (printed["printing"], printed["theme"], printed["chrome"], printed["sheet"]) == (True, "light", 0, 1), printed
    assert printed["fingerprint"] == sha256(record).hexdigest()
    assert re.fullmatch(r"\d{1,2} \w+ \d{4}.* \d{2}:\d{2}", printed["printed"]), printed["printed"]
    assert abs(printed["page"] - 182 * 96 / 25.4) < 1 and printed["widest"] <= printed["page"] + 0.5, printed
    assert printed["charts"] and printed["charts"] != before["charts"], printed["charts"]
    assert printed["caption"] == (1 if view else 0) and len(printed["drawn"]) == (1 if view else 0), printed
    assert all(share > 0.01 and abs(stretch - 1) < 0.02 for share, stretch in printed["drawn"]), printed["drawn"]
    assert not view or re.fullmatch(legend, printed["legend"]), printed["legend"]
    pages = len(re.findall(rb"/Type\s*/Page\b", target.read_bytes()))
    assert target.read_bytes().startswith(b"%PDF") and 2 <= pages <= 24, pages
    after = page.evaluate(PRINT_STATE)
    assert (after["printing"], after["theme"], after["charts"], after["sheet"]) == (False, "dark", before["charts"], 0), after
    page.get_by_role("button", name="Switch to light theme").click()
    page.wait_for_function("() => document.getAnimations().every(animation => !(animation instanceof CSSTransition))")
    page.emulate_media(reduced_motion="no-preference")


def check_pressure_face(page, filename: str, *, minimum: bool, source: Path = TOWER) -> None:
    with page.expect_download() as download:
        page.get_by_role("link", name="Source pressure CSV").click()
    assert download.value.suggested_filename == filename
    assert download.value.path().read_bytes() == (source / filename).read_bytes()
    with download.value.path().open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    index, row = (min if minimum else max)(enumerate(rows, 1), key=lambda item: float(item[1]["cp"]))
    surface = "Target building" if filename == "building_pressure.csv" else "Surroundings"
    assert page.locator("[data-face-heading]").inner_text() == f"{surface} · CSV data row {index:,}"
    assert page.locator("[data-face-cp]").inner_text() == f"{float(row['cp']):.3f}"
    assert page.locator("[data-face-pressure]").inner_text() == f"{float(row['pressure_pa']):.2f} Pa"
    centre = ", ".join(f"{float(row[key]):.3f}" for key in ("x_m", "y_m", "z_m"))
    assert page.locator("[data-face-centre]").inner_text() == f"{centre} m"


def check_offline_tower(browser, output: Path, axe: Path | None) -> None:
    snapshot = output / "windforma-tower.html"
    subprocess.run([sys.executable, str(REPOSITORY / "scripts/build-tower-preview.py"), str(snapshot)], check=True)
    check_offline_report(browser, snapshot, TOWER, output, axe)


def check_offline_report(browser, snapshot: Path, case: Path, output: Path, axe: Path | None) -> None:
    context = browser.new_context(offline=True, viewport={"width": 390, "height": 840}, accept_downloads=True)
    try:
        page = context.new_page()
        requests = []
        errors = []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        if axe:
            page.add_init_script(path=axe)
        page.goto(snapshot.resolve().as_uri())
        page.get_by_role("heading", name=case.name, exact=True).wait_for()
        page.get_by_role("button", name="Minimum Cp").focus()
        page.keyboard.press("Enter")
        check_pressure_face(page, "building_pressure.csv", minimum=True, source=case)
        page.get_by_role("button", name="Maximum Cp").click()
        check_pressure_face(page, "building_pressure.csv", minimum=False, source=case)
        selector = page.get_by_role("combobox", name="Pressure surface")
        if (case / "context_pressure.csv").is_file():
            selector.select_option("context")
            check_pressure_face(page, "context_pressure.csv", minimum=False, source=case)
            page.get_by_role("button", name="Minimum Cp").click()
            check_pressure_face(page, "context_pressure.csv", minimum=True, source=case)
        else:
            assert not selector.is_visible()
        page.get_by_text("Wind and terrain inputs", exact=True).click()
        page.get_by_text("Pressure forces and moments", exact=True).click()
        page.get_by_role("button", name="Plan", exact=True).click()
        assert page.get_by_role("button", name="Plan", exact=True).get_attribute("aria-pressed") == "true"
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        if axe:
            audit_accessibility(page, output, f"offline-{case.name}")
        assert not [url for url in requests if url.startswith(("http:", "https:"))], requests
        assert not errors, errors
        page.screenshot(path=output / f"offline-{case.name}-mobile.png", full_page=True)
    finally:
        context.close()


def check_downloaded_report(page, case: Path, output: Path) -> None:
    with page.expect_download() as download:
        page.get_by_role("link", name="Download offline pressure report").click()
    assert download.value.suggested_filename == f"{case.name}-pressure-report.html"
    snapshot = output / download.value.suggested_filename
    download.value.save_as(snapshot)
    check_offline_report(page.context.browser, snapshot, case, output, None)


def check_wind_record(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    follow_navigation(page, "Wind record")
    page.get_by_role("link", name="Explore a synthetic record").click()
    page.get_by_text("12.247%", exact=True).wait_for()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download example CSV").click()
    sample = output / "wind-record.csv"
    download.value.save_as(sample)
    upload = page.get_by_label("Velocity CSV")
    upload.set_input_files(sample)
    page.get_by_label("Dataset type").select_option("synthetic")
    page.get_by_label("Source or station").fill("Acceptance series")
    page.get_by_label("Measurement height").fill("10")
    page.get_by_label("Averaging window").fill("3")
    page.get_by_role("button", name="Analyze wind record").click()
    page.get_by_text("Synthetic data · Acceptance series · 10 m above ground", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "wind-record")
    with page.expect_download() as download:
        page.get_by_role("link", name="Download analysis JSON").click()
    data = json.loads(download.value.path().read_bytes())
    cli = subprocess.check_output([sys.executable, "-m", "windforma", "wind-record", str(sample), "--kind", "synthetic",
                                   "--source", "Acceptance series", "--height-m", "10", "--window-s", "3"])
    assert data == json.loads(cli)


def check_wind_coherence(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url + "/wind-record")
    page.get_by_role("link", name="Compare paired probes").click()
    page.get_by_role("link", name="Explore a known phase delay").click()
    slider = page.get_by_role("slider", name="Frequency bin")
    assert slider.get_attribute("aria-valuetext") == "0.5 Hz"
    assert "Phase -90°" in page.locator("#coherence-reading").inner_text()
    slider.focus()
    page.keyboard.press("ArrowRight")
    assert slider.get_attribute("aria-valuetext") == "0.625 Hz"
    paths = []
    for probe in ("A", "B"):
        with page.expect_download() as result:
            page.get_by_role("link", name=f"Example probe {probe} CSV").click()
        path = output / result.value.suggested_filename
        result.value.save_as(path)
        paths.append(path)
    page.get_by_label("Probe A CSV").set_input_files(paths[0])
    page.get_by_label("Probe B CSV").set_input_files({"name": "short.csv", "mimeType": "text/csv",
        "buffer": b"\n".join(paths[1].read_bytes().splitlines()[:-1])})
    page.get_by_label("Dataset type").select_option("synthetic")
    page.get_by_label("Source or instrument pair").fill("Browser probe pair")
    page.get_by_label("Probe separation (m)").fill("10")
    page.get_by_label("Separation orientation").select_option("longitudinal")
    page.get_by_label("Segment length (samples)").fill("32")
    page.get_by_role("button", name="Compare wind probes").click()
    assert "timestamps must match" in page.get_by_role("alert").inner_text()
    page.get_by_label("Probe A CSV").set_input_files(paths[0])
    page.get_by_label("Probe B CSV").set_input_files(paths[1])
    page.get_by_role("button", name="Compare wind probes").click()
    with page.expect_download() as result:
        page.get_by_role("link", name="Download analysis JSON").click()
    report = json.loads(result.value.path().read_bytes())
    native = subprocess.check_output([sys.executable, "-m", "windforma", "wind-coherence", *paths,
                                      "--source", "Browser probe pair", "--kind", "synthetic", "--separation-m", "10",
                                      "--orientation", "longitudinal", "--segment-samples", "32"])
    assert report == json.loads(native)
    with page.expect_download() as result:
        page.get_by_role("link", name="Download frequency CSV").click()
    with result.value.path().open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row, expected in zip(rows, report["bins"], strict=True):
        assert {key: float(value) if value else None for key, value in row.items()} == expected
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "wind-coherence")


def check_solved_example(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    page.get_by_role("heading", name="From wind flow to structural response").wait_for()
    page.locator(".example-card img").evaluate("image => image.decode()")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    style = page.locator('link[rel="stylesheet"]').get_attribute("href")
    assert "immutable" in page.request.get(f"{url}{style}").headers["cache-control"]
    assert page.request.get(f"{url}/app.css").headers["cache-control"] == "no-store"
    menu = page.get_by_role("button", name="Open navigation")
    primary = page.get_by_role("navigation", name="Primary")
    assert not primary.is_visible()
    menu.click()
    primary.get_by_role("link", name="Frame analysis", exact=True).wait_for()
    page.keyboard.press("Escape")
    primary.wait_for(state="hidden")
    if accessibility:
        audit_accessibility(page, output, "workbench")
    page.screenshot(path=output / "workbench-mobile.png")

    example = page.get_by_role("link", name="Open solved example")
    example.focus()
    page.keyboard.press("Enter")
    page.get_by_role("heading", name="Tower and surroundings").wait_for()
    page.get_by_role("group", name="Pressure coefficient colour scale").wait_for()
    colour = page.get_by_role("combobox", name="Colour by")
    assert colour.input_value() == "cp"
    assert page.locator("#case-geometry canvas").first.evaluate("canvas => canvas.getContext('webgl2') !== null")
    minimum = page.get_by_role("button", name="Minimum Cp")
    minimum.focus()
    page.keyboard.press("Enter")
    assert minimum.get_attribute("aria-pressed") == "true"
    check_pressure_face(page, "building_pressure.csv", minimum=True)
    page.get_by_role("button", name="Plan", exact=True).click()
    assert page.get_by_role("button", name="Plan", exact=True).get_attribute("aria-pressed") == "true"
    assert minimum.get_attribute("aria-pressed") == "true"
    assert page.get_by_role("combobox", name="Pressure surface").is_visible()
    page.get_by_role("combobox", name="Pressure surface").select_option("context")
    check_pressure_face(page, "context_pressure.csv", minimum=True)
    page.get_by_role("button", name="Maximum Cp").click()
    check_pressure_face(page, "context_pressure.csv", minimum=False)
    page.get_by_role("checkbox", name="Surroundings", exact=True).uncheck()
    check_pressure_face(page, "building_pressure.csv", minimum=False)
    colour.select_option("pressure_pa")
    page.get_by_role("group", name="Gauge pressure colour scale").wait_for()
    check_pressure_face(page, "building_pressure.csv", minimum=False)
    colour.select_option("none")
    assert not page.get_by_role("link", name="Source pressure CSV").is_visible()
    colour.select_option("cp")
    domain = page.get_by_role("checkbox", name="Flow domain", exact=True)
    boundaries = page.locator("#case-geometry .viewport-label").filter(has_text=re.compile("^(Inlet|Outlet)$"))
    assert not domain.is_checked() and boundaries.count() == 0
    domain.check()
    assert sorted(boundaries.all_text_contents()) == ["Inlet", "Inlet", "Outlet", "Outlet"]
    domain.uncheck()
    assert boundaries.count() == 0
    page.get_by_role("link", name="Case files", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Structural load transfer CSV").click()
    rows = list(csv.DictReader(StringIO(download.value.path().read_text())))
    assert len(rows) == 4 and all(row["wind_from_deg"] == "45.0" for row in rows)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert page.request.get(f"{url}/case?name=tower").status == 404
    assert page.request.get(f"{url}/download?name=tower&file=story-loads.csv").status == 404
    if accessibility:
        audit_accessibility(page, output, "solved-example")
    page.get_by_role("link", name="OpenSees verification", exact=True).click()
    page.get_by_text("Import verified", exact=True).wait_for()
    assert page.get_by_role("region", name="Signed story actions").locator("tbody tr").count() == 4
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "example-structural-import")


def check_member_table(page, report, heading: str = "Seismic member forces in two directions") -> None:
    members = report["seismic_design"]["member_forces"]
    rule = members["governing_rule"]
    page.get_by_role("heading", name=heading, exact=True).wait_for()
    table = page.get_by_role("region", name="Largest design member forces of every story")
    rows = table.locator("tbody tr")
    assert rows.count() == len(report["levels"])
    quantities = (("columns", "axial_n"), ("columns", "moment_nm"), ("columns", "shear_n"), ("beams", "moment_nm"),
                  ("beams", "shear_n"))
    for row, story in zip(range(rows.count()), reversed(members["stories"]), strict=True):
        cells = rows.nth(row).locator("td").all_inner_texts()
        assert rows.nth(row).locator("th").inner_text() == story["id"]
        assert cells == [f'{story[kind][name][rule]["value"] / 1000:,.0f}' for kind, name in quantities], (story["id"], cells)


def check_close_table(recorded: bytes, fresh: bytes, relative: float = 1e-6) -> None:
    left, right = (list(csv.reader(StringIO(raw.decode()))) for raw in (recorded, fresh))
    assert left[0] == right[0] and len(left) == len(right), (left[0], right[0], len(left), len(right))
    for column, name in enumerate(left[0]):
        pairs, size = [], 0.0
        for first, second in zip(left[1:], right[1:], strict=True):
            try:
                pairs.append((float(first[column]), float(second[column])))
                size = max(size, abs(pairs[-1][0]))
            except ValueError:
                assert first[column] == second[column], (name, first[column], second[column])
        assert all(abs(first - second) <= relative * size for first, second in pairs), name


def check_peak_table(page, report) -> None:
    block = report["member_forces"]
    page.get_by_role("heading", name="Largest member forces", exact=True).wait_for()
    rows = page.get_by_role("region", name="Largest member forces of every story during the record").locator("tbody tr")
    assert rows.count() == len(report["levels"])
    groups = (("columns", "story", "axial_n"), ("columns", "story", "moment_"), ("columns", "story", "shear_"),
              ("beams", "level", "moment_"), ("beams", "level", "shear_n"))
    for row, level in zip(range(rows.count()), reversed(report["levels"]), strict=True):
        expected = []
        for kind, place, start in groups:
            names = block["column_forces" if kind == "columns" else "beam_forces"]
            pick = [index for index, name in enumerate(names) if name.startswith(start)]
            expected.append(max(peak[index] for member, peak in zip(block[kind], block["peak"][kind], strict=True)
                                if member[place] == level["id"] for index in pick))
        assert rows.nth(row).locator("th").inner_text() == level["id"]
        assert rows.nth(row).locator("td").all_inner_texts() == [f"{value / 1000:,.0f}" for value in expected], level["id"]


def check_suite_member_values(summary, path: Path) -> None:
    code, members = summary["seismic_design"], summary["member_forces"]
    block = code["member_forces"]
    corrections = {axis: row["correction_factor"] for axis, row in code["directions"].items()}
    factor = code["force_factor"] * max(corrections.values())
    assert summary["checks"]["member_equilibrium"] and summary["errors"]["member_envelope_relative"] <= 1e-9
    assert summary["errors"]["member_equilibrium_relative"] <= 1e-6
    assert (block["clause"], block["governing_rule"], block["force_factor"]) == ("7.3.4.2", "simultaneous", factor)
    assert block["correction_direction"] == max(corrections, key=corrections.get)
    part = block["torsion"]
    names = [row["name"] for row in summary["records"]]
    with path.open(newline="") as handle:
        rows = iter(list(csv.DictReader(handle)))
    largest = {}
    for kind, forces in (("columns", members["column_forces"]), ("beams", members["beam_forces"])):
        for index, member in enumerate(members[kind]):
            for component, force in enumerate(forces):
                row = next(rows)
                peaks = [float(row[name]) for name in names]
                assert row["force"] == force and peaks == [record[index][component] for record in members["records"][kind]]
                mean = sum(peaks) / len(peaks)
                twist = max(abs(members["accidental_torsion"][axis][part][kind][index][component]) for axis in corrections)
                expected = factor * (mean + twist)
                assert abs(float(row["suite_mean"]) - mean) <= 1e-12 * max(mean, 1), row
                assert abs(float(row["design_value"]) - expected) <= 1e-9 * max(expected, 1), row
                if kind == "columns" and force == "axial_n":
                    largest[member["story"]] = max(largest.get(member["story"], 0.0), float(row["design_value"]))
    assert next(rows, None) is None
    for story in block["stories"]:
        assert story["columns"]["axial_n"]["simultaneous"]["value"] == largest[story["id"]], story["id"]


def check_member_values(report, path: Path) -> None:
    code, members = report["seismic_design"], report["member_forces"]
    block = code["member_forces"]
    assert (block["seismic_design_category"], block["clause"], block["governing_rule"]) == ("D", "8.1.3.3", "100_30")
    assert report["checks"]["member_equilibrium"] and report["errors"]["member_equilibrium_relative"] <= 1e-6
    factors = {axis: code["force_factor"] * row["correction_factor"] for axis, row in code["directions"].items()}
    assert block["force_factor"] == factors and abs(code["force_factor"] - 1 / 4.5) <= 1e-15
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 8 * len(members["columns"]) + 4 * len(members["beams"])
    names = members["column_forces"]
    for index, column in enumerate(members["columns"]):
        for component, name in enumerate(names):
            row = rows[index * len(names) + component]
            assert (row["member"], row["story_id"], float(row["x_m"]), float(row["y_m"]), row["force"]) == (
                "column", column["story"], column["x_m"], column["y_m"], name)
            design = {axis: factors[axis] * (abs(members["directions"][axis]["columns"][index][component])
                                             + abs(members["directions"][axis]["accidental_torsion"]["columns"][index][component]))
                      for axis in ("x", "y")}
            assert abs(float(row["design_x_direction"]) - design["x"]) <= 1e-9 * max(design["x"], 1)
            assert abs(float(row["design_y_direction"]) - design["y"]) <= 1e-9 * max(design["y"], 1)
            combined = max(design["x"] + 0.3 * design["y"], 0.3 * design["x"] + design["y"])
            assert abs(float(row["combined_100_30"]) - combined) <= 1e-9 * max(combined, 1)
            assert abs(float(row["combined_srss"]) - (design["x"] ** 2 + design["y"] ** 2) ** 0.5) <= 1e-9 * max(combined, 1)
            assert row["governing_value"] == row["combined_100_30"]
    largest = block["stories"][0]["columns"]["axial_n"]["100_30"]
    assert members["columns"][largest["member"]]["story"] == report["levels"][0]["id"]


def check_combination_table(page, report, combos=None) -> None:
    combos = combos or report["seismic_design"]["load_combinations"]
    formulas = {row["equation"]: row["formula"] for row in combos["combinations"]}
    page.get_by_role("heading", name="Member forces with gravity loads").wait_for()
    table = page.get_by_role("region", name="Largest combined member forces of every story")
    rows = table.locator("tbody tr")
    assert rows.count() == len(report["levels"])
    pulled = any(story["columns"]["tension_n"] for story in combos["stories"])
    quantities = (("columns", "compression_n"), *((("columns", "tension_n"),) if pulled else ()), ("columns", "moment_nm"),
                  ("columns", "shear_n"), ("beams", "end_moment_nm"), ("beams", "midspan_moment_nm"), ("beams", "shear_n"))
    heads = table.locator("thead th").all_inner_texts()
    assert len(heads) == 1 + len(quantities) and any("TENSION" in head.upper() for head in heads) == pulled, heads
    for row, story in zip(range(rows.count()), reversed(combos["stories"]), strict=True):
        cells = rows.nth(row).locator("td").all_inner_texts()
        expected = [f'{story[kind][name]["value"] / 1000:,.0f}\n{formulas[story[kind][name]["combination"]]}'
                    if story[kind][name] else "None" for kind, name in quantities]
        assert rows.nth(row).locator("th").inner_text() == story["id"]
        assert cells == expected, (story["id"], cells, expected)


def live_range(row, case: str) -> tuple:
    whole, high, low = (float(row[name]) for name in (case, f"{case}_largest", f"{case}_smallest"))
    assert low <= whole <= high, row
    return max(high, 0.0), min(low, 0.0)


def dead_range(row) -> tuple:
    once, staged = float(row["dead"]), float(row["dead_staged"])
    return max(once, staged), min(once, staged)


def check_combination_values(report, path: Path, members_path: Path, live: float, roof: float) -> None:
    gravity, combos = report["gravity_member_forces"], report["seismic_design"]["load_combinations"]
    assert gravity["construction"] == "dead_load_also_placed_floor_by_floor_on_the_frame_built_so_far"
    assert report["checks"]["gravity_equilibrium"] and report["errors"]["gravity_equilibrium_relative"] <= 1e-9
    assert gravity["inputs"] == {"live_load_kn_m2": live, "roof_live_load_kn_m2": roof, "parking_or_assembly": False}
    assert combos["live_load_factor"] == (0.5 if live <= 5 else 1.0) and combos["code"] == "KDS 41 12 00"
    area = report["frame"]["plan_m"][0] * report["frame"]["plan_m"][1]
    weight = 9.80665 * sum(level["mass_kg"] for level in report["levels"])
    assert abs(gravity["total_load_n"]["dead"] - weight) <= 1e-9 * weight
    assert abs(gravity["total_load_n"]["live"] - live * 1000 * area * (len(report["levels"]) - 1)) <= 1e-6 * weight
    assert abs(gravity["total_load_n"]["roof_live"] - roof * 1000 * area) <= 1e-6 * weight
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    with members_path.open(newline="") as handle:
        seismic = list(csv.DictReader(handle))
    assert len(rows) == len(seismic)
    factor = combos["live_load_factor"]
    for row, earthquake in zip(rows, seismic, strict=True):
        assert [row[key] for key in ("member", "story_id", "x_m", "y_m", "force")] == [
            earthquake[key] for key in ("member", "story_id", "x_m", "y_m", "force")]
        (l, m), (r, q), e = live_range(row, "live"), live_range(row, "roof_live"), float(row["seismic_design"])
        d, s = dead_range(row)
        assert abs(e - float(earthquake.get("governing_value") or earthquake["design_value"])) <= 1e-9 * max(e, 1)
        sums = {"1.7-1": (1.4 * d, 1.4 * s),
                "1.7-2": (1.2 * d + 1.6 * l + 0.5 * r, 1.2 * s + 1.6 * m + 0.5 * q),
                "1.7-3": (1.2 * d + 1.6 * r + factor * l, 1.2 * s + 1.6 * q + factor * m),
                "1.7-5": (1.2 * d + e + factor * l, 1.2 * s - e + factor * m),
                "1.7-7": (0.9 * d + e, 0.9 * s - e)}
        size = max(abs(d), abs(s), l, -m, r, -q, e, 1.0)
        for name, (high, low) in sums.items():
            assert abs(float(row[f"{name}_largest"]) - high) <= 1e-9 * size, (row, name)
            assert abs(float(row[f"{name}_smallest"]) - low) <= 1e-9 * size, (row, name)
        assert abs(float(row["largest"]) - max(high for high, _ in sums.values())) <= 1e-9 * size
        assert abs(float(row["smallest"]) - min(low for _, low in sums.values())) <= 1e-9 * size
    ground = [row for row in rows if row["member"] == "column" and row["story_id"] == report["levels"][0]["id"]
              and row["force"] == "axial_n"]
    for case in ("dead", "dead_staged"):
        assert abs(sum(float(row[case]) for row in ground) + weight) <= 1e-9 * weight, case


def check_wind_combination_values(report, raw: bytes, members: bytes, live: float, roof: float, multiplier: float) -> None:
    gravity, combos = report["gravity_member_forces"], report["load_combinations"]
    assert report["checks"]["gravity_equilibrium"] and report["errors"]["gravity_equilibrium_relative"] <= 1e-9
    assert gravity["inputs"] == {"live_load_kn_m2": live, "roof_live_load_kn_m2": roof, "parking_or_assembly": False}
    assert combos["wind_load_multiplier"] == multiplier and combos["code"] == "KDS 41 12 00"
    factor = combos["live_load_factor"]
    assert factor == (0.5 if live <= 5 else 1.0)
    weight = 9.80665 * sum(level["mass_kg"] for level in report["levels"])
    rows = list(csv.DictReader(StringIO(raw.decode())))
    listed = {(row["x_m"], row["y_m"], row["story_or_level"]): row for row in csv.DictReader(StringIO(members.decode()))
              if row["member"] == "column"}
    names = [row["equation"] for row in combos["combinations"]]
    assert names == ["1.7-1", "1.7-2", "1.7-3", "1.7-3W", "1.7-4", "1.7-6"]
    for row in rows:
        (l, m), (r, q), w = live_range(row, "live"), live_range(row, "roof_live"), float(row["wind_design"])
        d, s = dead_range(row)
        if row["member"] == "column" and row["force"] in ("axial_n", "shear_x_n", "shear_y_n", "torsion_nm"):
            source = float(listed[(row["x_m"], row["y_m"], row["story_id"])][row["force"]])
            assert abs(w - multiplier * source) <= 1e-9 * max(abs(w), 1.0), row

        def worst(share, *terms):
            return share * d + sum(max(term, 0.0) for term in terms), share * s + sum(min(term, 0.0) for term in terms)

        sums = {"1.7-1": worst(1.4), "1.7-2": worst(1.2, 1.6 * l, 1.6 * m, 0.5 * r, 0.5 * q),
                "1.7-3": worst(1.2, 1.6 * r, 1.6 * q, factor * l, factor * m), "1.7-3W": worst(1.2, 1.6 * r, 1.6 * q, 0.5 * w),
                "1.7-4": worst(1.2, w, factor * l, factor * m, 0.5 * r, 0.5 * q), "1.7-6": worst(0.9, w)}
        size = max(abs(d), abs(s), l, -m, r, -q, abs(w), 1.0)
        for name, (high, low) in sums.items():
            assert abs(float(row[f"{name}_largest"]) - high) <= 1e-9 * size, (row, name)
            assert abs(float(row[f"{name}_smallest"]) - low) <= 1e-9 * size, (row, name)
        assert abs(float(row["largest"]) - max(high for high, _ in sums.values())) <= 1e-9 * size
        assert abs(float(row["smallest"]) - min(low for _, low in sums.values())) <= 1e-9 * size
    ground = [row for row in rows if row["member"] == "column" and row["story_id"] == report["levels"][0]["id"]
              and row["force"] == "axial_n"]
    for case in ("dead", "dead_staged"):
        assert abs(sum(float(row[case]) for row in ground) + weight) <= 1e-9 * weight, case
    for story in combos["stories"]:
        own = [row for row in rows if row["member"] == "column" and row["story_id"] == story["id"] and row["force"] == "axial_n"]
        pressed = -min(float(row["smallest"]) for row in own)
        assert abs(story["columns"]["compression_n"]["value"] - pressed) <= 1e-9 * pressed, story["id"]


def check_beam_design(page, report, raw: bytes, materials: dict) -> None:
    block = report["beam_design"]
    seismic = "seismic_design" in report
    combinations = (report["seismic_design"] if seismic else report)["load_combinations"]["combinations"]
    members = report["member_forces" if seismic else "members"]["beams"]
    rules = block.get("frame_rules")
    assert (rules is not None) == (seismic and report["seismic_design"]["system"]["key"] == "rc_intermediate_moment_frame")
    assert report["checks"]["beam_design_strength"] and report["errors"]["beam_design_strength_relative"] <= 1e-9
    assert block["inputs"] == materials and block["code"] == "KDS 14 20"
    assert block["combinations"] == [row["equation"] for row in combinations]
    formulas = {row["equation"]: row["formula"] for row in combinations}
    shaken = {row["equation"] for row in combinations if row["factors"].get("seismic")}
    sheared = {key: text.replace("1.0E", "2.0E") for key, text in formulas.items()} if rules else formulas
    floors = {"one_third_of_top_strength": "⅓ of the top strength here",
              "one_fifth_of_largest_end_strength": "⅕ of the largest strength at a column"}
    faces = {"top_steel_mm2": "top", "bottom_steel_mm2": "bottom"}

    def cause(name, entry):
        if name not in faces:
            return sheared[entry["combination"]]
        rule = block["beams"][entry["member"]]["flexure"][entry["location"]][faces[name]]["governed_by"]
        return floors[rule] if rule in floors else formulas[entry["combination"]]

    page.get_by_role("heading", name="Beam reinforcement", exact=True).wait_for()
    assert page.locator('[data-state="passed"]').filter(has_text="Beam design strength").count() == 1
    rows = page.get_by_role("region", name="Largest required beam reinforcement of every story").locator("tbody tr")
    assert rows.count() == len(report["levels"])
    quantities = ("top_steel_mm2", "bottom_steel_mm2", "stirrups_mm2_per_m")
    for row, story in zip(range(rows.count()), reversed(block["stories"]), strict=True):
        expected = [f'{story[name]["value"]:,.0f}\n{cause(name, story[name])}'
                    if story[name] and story[name]["value"] else "None" for name in quantities]
        assert rows.nth(row).locator("th").inner_text() == story["id"]
        assert rows.nth(row).locator("td").all_inner_texts()[:3] == expected, (story["id"], expected)
    width, depth, effective = (block["section"][key] for key in ("width_mm", "depth_mm", "effective_depth_mm"))
    concrete, rebar, stirrup = (materials[key] for key in ("concrete_strength_mpa", "rebar_yield_mpa", "stirrup_yield_mpa"))
    assert concrete <= 40 and effective == depth - materials["bar_centre_mm"]
    cracking = 0.63 * concrete ** 0.5 * width * depth ** 2 / 6 / 1000
    carried = concrete ** 0.5 / 6 * width * effective
    least = max(0.0625 * concrete ** 0.5, 0.35) * width / stirrup * 1000
    hoops = min(effective / 4, 300.0)
    lines = list(csv.DictReader(StringIO(raw.decode())))
    assert len(lines) == 8 * len(members)
    assert ("earthquake_multiple" in lines[0]) == (rules is not None)
    text = page.locator(".beam-design").inner_text()
    joints = block["joint_moments"]
    sways = [row["id"] for row in joints["stories"] if max(row["sway_factor"].values()) > 1]
    for row in joints["stories"]:
        for axis, index in row["stability_index"].items():
            factor = row["sway_factor"][axis]
            assert factor == 1 or (index > 0.05 and abs(factor - 1 / (1 - index)) <= 1e-9 * factor), row
    gained = [float(line["sway_raise"]) for line in lines if line["check"] == "flexure"]
    assert min(gained) >= 0 and (max(gained) > 0) == bool(sways), (sways, max(gained))
    phrase = f"up to {max(gained) / 1000:,.1f} kN·m more" if sways else "No story sways enough to raise the column moments"
    assert phrase in " ".join(text.split()) and "Beams at columns that sway. When the wind" in " ".join(text.split()), phrase
    if rules:
        assert (rules["hoop_spacing_limit_mm"], rules["hoop_zone_length_mm"], rules["stirrup_spacing_limit_mm"]) == (
            hoops, 2 * depth, min(effective / 2, 600.0)), rules
        for phrase in (f"hoops no further apart than {hoops:g} mm over {2 * depth:,.0f} mm from each column face",
                       "Intermediate moment frame. KDS 14 20 80, 4.3 asks three more things", "shows 2.0E",
                       f"stirrups no further apart than {min(effective / 2, 600.0):g} mm, half of d"):
            assert phrase in " ".join(text.split()), phrase
    else:
        assert "Intermediate moment frame" not in text and "2.0E" not in text
    if seismic and not rules:
        assert "KDS 14 20 80 has no beam rules for an ordinary moment frame" in " ".join(text.split())
    sized = raised = doubled = 0
    for first in range(0, len(lines), 8):
        beam = lines[first:first + 8]
        bending = {(line["location"], line["face"]): line for line in beam if line["check"] == "flexure"}
        assert len(bending) == 6 and [line["location"] for line in beam[6:]] == ["start", "end"]
        whole = all(line["adequate"] == "yes" for line in bending.values())
        nominal = {key: float(line["design_demand"]) / float(line["reduction_factor"]) if float(line["design_demand"]) else 0.0
                   for key, line in bending.items() if key[0] != "midspan"} if whole else {}
        for (location, face), line in bending.items():
            demand, target = float(line["demand"]), float(line["design_demand"])
            if rules and whole:
                fifth = 0.85 * max(nominal.values()) / 5
                third = 0.85 * nominal[(location, "top")] / 3 if location != "midspan" and face == "bottom" else 0.0
                assert target >= max(fifth, third) * (1 - 1e-9), line
                if line["governed_by"] in floors:
                    named = "one_third_of_top_strength" if third > fifth else "one_fifth_of_largest_end_strength"
                    assert line["governed_by"] == named and abs(target - max(fifth, third)) <= 1e-9 * target, line
                    assert target > demand and float(line["required"]) > 0, line
                    raised += 1
            if line["governed_by"] in floors:
                assert rules, line
            elif demand == 0:
                assert (line["governed_by"], float(line["required"]), line["combination"]) == ("none", 0.0, ""), line
                continue
            else:
                rule = {"strength": demand, "cracking_moment": 1.2 * cracking, "one_third_more": 4 / 3 * demand}[line["governed_by"]]
                assert abs(target - rule) <= 1e-9 * rule and target >= demand, line
            if line["adequate"] == "yes" and float(line["reduction_factor"]) == 0.85:
                stress = 0.85 * concrete
                steel = stress / rebar * (1 - (1 - 2 * target * 1000 / (0.85 * width * effective ** 2) / stress) ** 0.5) * width * effective
                assert abs(float(line["required"]) - steel) <= 1e-6 * steel, line
                sized += 1
        for line in beam[6:]:
            demand = float(line["demand"])
            if rules:
                multiple = 2.0 if line["combination"] in shaken else 1.0
                assert float(line["earthquake_multiple"]) == multiple and float(line["stirrup_spacing_limit_mm"]) == hoops, line
                doubled += multiple == 2.0
            if demand <= 0.5 * 0.75 * carried:
                assert (line["governed_by"], float(line["required"])) == ("none", 0.0), line
                continue
            needed = max(demand / 0.75 - carried, 0.0) / (stirrup * effective) * 1000
            assert abs(float(line["required"]) - max(needed, least)) <= 1e-6 * least, line
            assert line["governed_by"] == ("strength" if needed > least else "minimum"), line
    assert sized >= 3 * len(members)
    counted = sum(entry["governed_by"] in floors for row in block["beams"] for both in row["flexure"].values()
                  for entry in both.values())
    assert (raised > 0 and doubled > 0) if rules else raised == counted == 0, (raised, counted, doubled)
    if rules and all(row["adequate"] for row in block["beams"]):
        assert raised == counted, (raised, counted)
    weak = sum(1 for row in block["beams"] if not row["adequate"])
    assert weak == len({tuple(line[key] for key in ("member", "story_id", "x_m", "y_m")) for line in lines if line["adequate"] == "no"})
    verdict = page.locator(".beam-design .drift-summary").inner_text()
    assert (f"{weak} of {len(block['beams'])} beams need a larger section" if weak else "Every beam works as a") in verdict, verdict


def check_column_design(page, report, raw: bytes, materials: dict, bars: int) -> None:
    block, seismic = report["column_design"], "seismic_design" in report
    members = report["member_forces" if seismic else "members"]["columns"]
    combinations = (report["seismic_design"] if seismic else report)["load_combinations"]["combinations"]
    shaken = {row["equation"] for row in combinations if row["factors"].get("seismic")}
    model, rules = report["model"], block["ties"].get("frame_rules")
    width, depth = model["column_width_x_m"] * 1000, model["column_depth_y_m"] * 1000
    concrete, rebar, tie, centre = (materials[key] for key in ("concrete_strength_mpa", "rebar_yield_mpa", "stirrup_yield_mpa",
                                                               "bar_centre_mm"))
    assert concrete <= 40 and block["inputs"] == {**materials, "bars_per_face": bars} and block["section"]["bars"] == 4 * (bars - 1)
    assert report["checks"]["column_design_strength"] and report["errors"]["column_design_strength_relative"] <= 1e-9
    assert (rules is not None) == (seismic and report["seismic_design"]["system"]["key"] == "rc_intermediate_moment_frame")
    page.get_by_role("heading", name="Column reinforcement", exact=True).wait_for()
    assert page.locator('[data-state="passed"]').filter(has_text="Column design strength").count() == 1
    rows = page.get_by_role("region", name="Largest required column reinforcement of every story").locator("tbody tr")
    assert rows.count() == len(report["levels"])
    lines = list(csv.DictReader(StringIO(raw.decode())))
    assert len(lines) == 3 * len(members)
    gross, root = width * depth, concrete ** 0.5
    reach = {}
    for axis, size in (("x", width), ("y", depth)):
        layers = [(centre + (size - 2 * centre) * k / (bars - 1), bars if k in (0, bars - 1) else 2) for k in range(bars)]
        far = [(place, count) for place, count in layers if place > size / 2 + 1e-9]
        reach[axis] = sum(place * count for place, count in far) / sum(count for _, count in far)
    steel, ties, weak = {}, {}, set()
    sized = 0
    for first in range(0, len(lines), 3):
        bent, *cut = lines[first:first + 3]
        story, place = bent["story_id"], (bent["story_id"], bent["x_m"], bent["y_m"])
        assert [bent["check"], *(line["direction"] for line in cut)] == ["axial_and_bending", "x", "y"], bent
        if "no" in (bent["adequate"], bent["stable"], *(line["adequate"] for line in cut)):
            weak.add(place)
        if bent["adequate"] == "yes":
            area, pressed = float(bent["required"]), float(bent["axial_compression_n"])
            assert 0.01 * gross * (1 - 1e-9) <= area <= 0.08 * gross * (1 + 1e-9), bent
            assert pressed <= 0.8 * 0.65 * (0.85 * concrete * (gross - area) + rebar * area) * (1 + 1e-9), bent
            assert (bent["governed_by"] == "minimum") == (abs(area - 0.01 * gross) <= 1e-9 * gross), bent
            assert 0 < float(bent["utilization"]) <= 1 + 1e-8, bent
            steel[story] = max(steel.get(story, 0.0), area)
            sized += 1
        for axis, size in (("x", width), ("y", depth)):
            slender = float(bent[f"slenderness_{axis}"])
            level = [row["id"] for row in report["levels"]].index(story)
            clear = block["stories"][level]["clear_length_m"] * 1000
            assert abs(slender - float(bent[f"effective_length_factor_{axis}"]) * clear / (0.3 * size)) <= 1e-9 * slender, bent
            raised = float(bent[f"sway_factor_{axis}"]) * float(bent[f"curvature_factor_{axis}"])
            assert raised >= 1 and (raised == 1 or slender > 22), bent
            assert float(bent[f"design_moment_along_{axis}_nm"]) >= float(bent[f"moment_along_{axis}_nm"]) * (1 - 1e-9), bent
        for line, across in zip(cut, (depth, width), strict=True):
            stress = float(line["axial_compression_n"]) / gross
            carried = max(1 + stress / (14 if stress >= 0 else 3.5), 0.0) * root / 6 * across * reach[line["direction"]]
            assert abs(float(line["concrete_shear_n"]) - carried) <= 1e-9 * max(carried, 1.0), line
            shear, least = float(line["shear_n"]), max(0.0625 * root, 0.35) * across / tie * 1000
            needed = max(shear / 0.75 - carried, 0.0) / (tie * reach[line["direction"]]) * 1000
            expected = max(needed, least) if shear > 0.375 * carried else 0.0
            assert abs(float(line["required"]) - expected) <= 1e-6 * least, line
            assert line["earthquake_multiple"] == (("2.0" if line["combination"] in shaken else "1.0") if rules else ""), line
            ties[story] = max(ties.get(story, 0.0), expected)
    for row, story in zip(range(rows.count()), reversed(block["stories"]), strict=True):
        cells = rows.nth(row).locator("td").all_inner_texts()
        assert rows.nth(row).locator("th").inner_text() == story["id"]
        assert cells[0].split("\n")[0] == (f'{steel[story["id"]]:,.0f}' if story["id"] in steel else "Too small"), cells
        assert cells[1].split("\n")[0] == (f'{ties[story["id"]]:,.0f}' if ties[story["id"]] else "None"), cells
        assert cells[2].split("\n")[0] == f'{max(story["stability_index"].values()):.3f}', cells
    assert sized and len(weak) == sum(1 for row in block["columns"] if not row["adequate"])
    text = " ".join(page.locator(".column-design").inner_text().split())
    if rules:
        assert (rules["hoop_spacing_limit_mm"], rules["hoop_zone_length_mm"]) == (
            min(min(width, depth) / 2, 300.0), max(width, depth, 450.0, max(row["clear_length_m"] for row in block["stories"]) / 6 * 1000))
        assert "Intermediate moment frame. KDS 14 20 80, 4.3 asks two more things of these columns" in text
    else:
        assert "Intermediate moment frame" not in text
    verdict = page.locator(".column-design .drift-summary").inner_text()
    assert (f"{len(weak)} of {len(members)} columns need a larger section" if weak else "Every column works as a") in verdict, verdict


def check_joint_design(page, report, raw: bytes, beams: bytes, materials: dict) -> None:
    block, seismic = report["joint_design"], "seismic_design" in report
    model, levels = report["model"], [row["id"] for row in report["levels"]]
    rules = seismic and report["seismic_design"]["system"]["key"] == "rc_intermediate_moment_frame"
    compared = rules and "column_design" in report
    concrete, rebar, tie, centre = (materials[key] for key in ("concrete_strength_mpa", "rebar_yield_mpa", "stirrup_yield_mpa",
                                                               "bar_centre_mm"))
    stress = 1.25 * rebar if rules else rebar
    assert report["checks"]["joint_design_strength"] and report["errors"]["joint_design_strength_relative"] <= 1e-9
    assert concrete <= 40 and block["inputs"] == materials and block["bar_stress_mpa"] == stress
    page.get_by_role("heading", name="Beam-column joints", exact=True).wait_for()
    assert page.locator('[data-state="passed"]').filter(has_text="Joint design strength").count() == 1
    around, spans = {}, {}
    for line in csv.DictReader(StringIO(beams.decode())):
        if line["check"] == "flexure":
            ends = {"start": (line["x_m"], line["y_m"]), "end": (line["end_x_m"], line["end_y_m"])}
            steel = float(line["required"]) if line["adequate"] == "yes" else None
            place = (line["member"][-1], line["story_id"], ends["start"], ends["end"])
            spans.setdefault(place, {})[line["location"], line["face"]] = steel
    for (axis, story, start, end), steel in spans.items():
        middle = steel["midspan", "bottom"]
        for location, joint in (("start", start), ("end", end)):
            bottom = steel[location, "bottom"]
            around.setdefault((story, *joint, axis), []).append(
                (steel[location, "top"], None if None in (middle, bottom) else max(bottom, middle / 4)))
    width, depth = model["beam_width_m"] * 1000, model["beam_depth_m"] * 1000
    effective, heights = depth - centre, [upper - lower for lower, upper in zip(
        [0.0, *(row["z_m"] for row in report["levels"])], (row["z_m"] for row in report["levels"]))]
    sizes = {"x": (model["column_width_x_m"] * 1000, model["column_depth_y_m"] * 1000)}
    sizes["y"] = sizes["x"][::-1]
    lines = list(csv.DictReader(StringIO(raw.decode())))
    assert len(lines) == 2 * report["frame"]["column_count"] and ("strength_ratio" in lines[0]) == compared
    used, spare, ratios, weak, skipped = {}, {}, {}, set(), set()
    for line in lines:
        story, axis, place = line["story_id"], line["direction"], (line["story_id"], line["x_m"], line["y_m"])
        level, ends = levels.index(story), around[(*place, line["direction"])]
        assert int(line["beams_meeting"]) == len(ends) and float(line["bar_stress_mpa"]) == stress, line
        if line["not_checked"]:
            assert (line["adequate"], line["utilization"]) == ("no", ""), line
            skipped.add(place)
            continue
        top, bottom = (max(values) for values in zip(*ends))
        near = len(levels) - 1 - level
        share = 0.0 if near == 0 else (0.5 if len(ends) == 2 else 0.0) if near == 1 else 1.0
        height = heights[level] if near == 0 else (heights[level] + heights[level + 1]) / 2
        shears = []
        for areas in (((top, bottom),) if len(ends) == 2 else ((top,), (bottom,))):
            moment = sum(area * stress * (effective - area * stress / (1.7 * concrete * width)) for area in areas)
            shears.append(sum(areas) * stress - share * moment / (1000 * height))
        long, across = sizes[axis]
        carried = 0.75 * float(line["strength_multiple"]) * concrete ** 0.5 * long * min(across, width + long)
        ratio = max(shears) / carried
        assert abs(float(line["joint_shear_n"]) - max(shears)) <= 1e-9 * max(shears), line
        assert abs(float(line["utilization"]) - ratio) <= 1e-9 * ratio, line
        assert line["adequate"] == ("yes" if ratio <= 1 else "no"), line
        if ratio > 1:
            weak.add(place)
        least = max(0.0625 * concrete ** 0.5, 0.35) * across / tie * 1000
        assert abs(float(line["hoops_mm2_per_m"]) - least) <= 1e-9 * least, line
        used[story] = max(used.get(story, 0.0), ratio)
        spare[story] = min(spare.get(story, inf), float(line["spare_steel_mm2"]))
        if compared and line["strength_ratio"]:
            columns, across_beams = float(line["column_strength_nm"]), float(line["beam_strength_nm"])
            single = [0.85 * area * rebar * (effective - area * rebar / (1.7 * concrete * width)) / 1000 for area in (top, bottom)]
            assert across_beams >= (sum(single) if len(ends) == 2 else max(single)) * (1 - 1e-9), line
            assert abs(float(line["strength_ratio"]) - columns / across_beams) <= 1e-9 * columns / across_beams, line
            assert line["columns_stronger"] == ("yes" if columns > across_beams else "no"), line
            ratios[story] = min(ratios.get(story, inf), columns / across_beams)
    rows = page.get_by_role("region", name="Hardest-worked beam-column joint of every story").locator("tbody tr")
    assert rows.count() == len(levels)
    for row, story in zip(range(rows.count()), reversed(levels), strict=True):
        cells = [text.split("\n")[0] for text in rows.nth(row).locator("td").all_inner_texts()]
        assert rows.nth(row).locator("th").inner_text() == story
        assert cells[:2] == ([f"{used[story] * 100:.0f} %", f"{int(spare[story]):,}"] if story in used else ["Not checked"] * 2), cells
        if compared:
            assert cells[2] == (f"{ratios[story]:.2f}" if story in ratios else "Not compared"), cells
    assert (len(weak), len(skipped)) == (block["counts"]["inadequate"], sum(
        block["counts"][key] for key in ("no_beam_steel", "sways_too_far", "no_column_height")))
    text = " ".join(page.locator(".joint-design").inner_text().split())
    verdict = page.locator(".joint-design .drift-summary").inner_text()
    if weak:
        assert f"{len(weak)} of {len(around) // 2} joints need a larger column" in verdict, verdict
    elif not skipped and block["adequate"]:
        assert "Every joint carries the shear of the required beam steel" in verdict, verdict
    assert ("Columns stronger than beams. In an earthquake" in text) == rules and "That clause is written for special moment frames" in text
    if used:
        name = re.compile("Side view of the hardest-worked joint")
        assert page.locator(".joint-design").get_by_role("img", name=name).bounding_box()["width"] > 250
        assert f"{max(used.values()) * 100:.0f} %" in text


BAR_SIZES = {"D10": (9.53, 71.33), "D13": (12.7, 126.7), "D16": (15.9, 198.6), "D19": (19.1, 286.5), "D22": (22.2, 387.1),
             "D25": (25.4, 506.7), "D29": (28.6, 642.4), "D32": (31.8, 794.2), "D35": (34.9, 956.6)}


def check_bar_layout(page, report, placed: bytes, stood: bytes, ends: bytes, beams: bytes, materials: dict) -> None:
    check_cutoffs(page, report, ends, placed)
    block, seismic, model = report["bar_layout"], "seismic_design" in report, report["model"]
    rules = seismic and report["seismic_design"]["system"]["key"] == "rc_intermediate_moment_frame"
    concrete, rebar, tie, centre = (materials[key] for key in ("concrete_strength_mpa", "rebar_yield_mpa", "stirrup_yield_mpa",
                                                               "bar_centre_mm"))
    assert concrete <= 40 and report["checks"]["bar_layout_strength"] and report["errors"]["bar_layout_strength_relative"] <= 1e-9
    page.get_by_role("heading", name="Bar arrangement", exact=True).wait_for()
    assert page.locator('[data-state="passed"]').filter(has_text="Strength of the bars as placed").count() == 1
    width, depth, levels = model["beam_width_m"] * 1000, model["beam_depth_m"] * 1000, [row["id"] for row in report["levels"]]
    asked, bars, stirrups, member = {}, {}, {}, ("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m")
    for line in csv.DictReader(StringIO(beams.decode())):
        asked[tuple(line[key] for key in member), line["check"], line["location"], line["face"]] = line
    for line in csv.DictReader(StringIO(placed.decode())):
        place = tuple(line[key] for key in member)
        assert line["item"] != "not_arranged", line
        (bars if line["item"] == "main_bars" else stirrups).setdefault(place, {})[line["location"], line["face"]] = line
    met, most, closest, good = {}, {}, {}, True
    for place, lines in bars.items():
        nominal, depths, counts = {}, {}, {}
        for key, line in lines.items():
            diameter, area = BAR_SIZES[line["bar"]]
            layers = [int(value) for value in line["layers"].split("+")]
            stirrup = BAR_SIZES[stirrups[place]["ends", ""]["bar"]][0]
            reach = width - 2 * (centre - diameter / 2 + max(diameter / 2, 3 * stirrup))
            levels_mm = [depth - centre - step * (diameter + 25) for step in range(len(layers))]
            force = sum(layers) * area * rebar
            block_depth = force / (0.85 * concrete * width)
            assert 0.0033 * (levels_mm[-1] - block_depth / 0.8) / (block_depth / 0.8) >= rebar / 200000, line
            nominal[key] = rebar * area * sum(n * level for n, level in zip(layers, levels_mm)) - force * block_depth / 2
            strain = 0.0033 * (levels_mm[0] - block_depth / 0.8) / (block_depth / 0.8)
            controlled = 0.005 if rebar <= 400 else 2.5 * rebar / 200000
            factor = 0.65 + 0.2 * min((strain - rebar / 200000) / (controlled - rebar / 200000), 1.0)
            wanted = asked[place, "flexure", *key]
            needed, moment = float(wanted["required"]), float(wanted["design_demand"])
            counts[key], depths[key] = sum(layers), sum(n * level for n, level in zip(layers, levels_mm)) / sum(layers)
            assert int(line["bars"]) == counts[key] >= 2 and abs(float(line["placed"]) - counts[key] * area) <= 1e-6, line
            assert abs(float(line["design_strength_nm"]) * 1000 / (factor * nominal[key]) - 1) <= 1e-9, line
            gap = reach / (layers[0] - 1) - diameter
            passes = (counts[key] * area >= needed * (1 - 1e-9) and factor * nominal[key] >= moment * 1000 * (1 - 1e-9)
                      and gap >= max(diameter, 100 / 3) * (1 - 1e-9) and len(layers) <= 2 and layers[-1] <= layers[0])
            assert line["adequate"] == ("yes" if passes else "no"), line
            good = good and passes
        largest = max(nominal[end, face] for end in ("start", "end") for face in ("top", "bottom"))
        for end, joint in (("start", place[2:4]), ("end", place[4:6])):
            assert counts[end, "top"] >= counts["midspan", "top"] and counts[end, "bottom"] >= counts["midspan", "bottom"] / 4
            assert not rules or nominal[end, "bottom"] >= nominal[end, "top"] / 3 * (1 - 1e-9), place
            met.setdefault((place[1], *joint, place[0]), []).append((counts[end, "top"], counts[end, "bottom"]))
        assert not rules or min(nominal.values()) >= largest / 5 * (1 - 1e-9), place
        for name, keys in (("top_ends", (("start", "top"), ("end", "top"))), ("bottom_ends", (("start", "bottom"), ("end", "bottom"))),
                           ("top_mid", (("midspan", "top"),)), ("bottom_mid", (("midspan", "bottom"),))):
            most[place[1], name] = max(most.get((place[1], name), 0), *(counts[key] for key in keys))
        required, effective = 0.0, []
        for end in ("start", "end"):
            effective.append(min(depths[end, "top"], depths[end, "bottom"]))
            shear, carried = float(asked[place, "shear", end, ""]["demand"]), concrete ** 0.5 / 6 * width * effective[-1]
            if shear > 0.375 * carried:
                required = max(required, (shear / 0.75 - carried) / (tie * effective[-1]), max(0.0625 * concrete ** 0.5, 0.35) * width / tie)
        for zone in ("ends", "middle"):
            line = stirrups[place][zone, ""]
            size, area = BAR_SIZES[line["bar"]]
            spacing = float(line["spacing_mm"])
            assert abs(float(line["required"]) - required * 1000) <= 1e-6 * max(required * 1000, 1) and spacing % 25 == 0, line
            assert 2 * area / spacing >= required * (1 - 1e-9) and spacing <= min(effective) / 2, line
            if rules and zone == "ends":
                assert spacing <= min(min(effective) / 4, 8 * diameter, 24 * size, 300), line
            closest[place[1], zone] = min(closest.get((place[1], zone), inf), spacing)
    assert all(len(set(ends)) == 1 for ends in met.values())
    kind, tied = block["beams"]["bar"], block["beams"]["stirrup"]
    rows = page.get_by_role("region", name="Bars placed in the beams of every story").locator("tbody tr")
    assert rows.count() == len(levels)
    for row, story in zip(range(rows.count()), reversed(levels), strict=True):
        cells = [text.split("\n")[0] for text in rows.nth(row).locator("td").all_inner_texts()]
        assert cells[:6] == [*(f"{most[story, name]}-{kind}" for name in ("top_ends", "bottom_ends", "top_mid", "bottom_mid")),
                             *(f"{tied} @ {closest[story, zone]:.0f}" for zone in ("ends", "middle"))], (story, cells)
    sides = {"x": model["column_width_x_m"] * 1000, "y": model["column_depth_y_m"] * 1000}
    designs, columns = report["column_design"], list(csv.DictReader(StringIO(stood.decode())))
    assert len(columns) == report["frame"]["column_count"]
    for line, design in zip(columns, designs["columns"], strict=True):
        (diameter, area), (size, tie_area) = BAR_SIZES[line["bar"]], BAR_SIZES[line["tie"]]
        needed, count = design["flexure"]["steel_mm2"], designs["section"]["bars"]
        enough = needed is not None and count * area >= needed * (1 - 1e-9)
        assert abs(float(line["placed_mm2"]) - count * area) <= 1e-6 and (line["adequate"] == "no" or enough), line
        middle, ends = float(line["tie_spacing_middle_mm"]), float(line["tie_spacing_ends_mm"])
        assert ends <= middle <= min(16 * diameter, 48 * size, max(min(sides.values()) / 2, 200)), line
        assert not rules or ends <= min(8 * diameter, 24 * size, min(sides.values()) / 2, 300), line
        for axis in ("x", "y"):
            legs = int(line[f"tie_legs_{axis}"])
            assert legs * tie_area * 1000 / middle >= design["shear"][axis]["ties_mm2_per_m"] * (1 - 1e-9), line
            assert legs * tie_area * 1000 / float(line["tie_spacing_joint_mm"]) >= max(
                0.0625 * concrete ** 0.5, 0.35) * sides["y" if axis == "x" else "x"] / tie * 1000 * (1 - 1e-9), line
        good = good and line["adequate"] == "yes"
    assert good or not block["adequate"]
    verdict = page.locator(".bar-layout .drift-summary").inner_text()
    assert ("Every bar fits and every check passes" in verdict) == block["adequate"], verdict
    assert page.locator(".bar-layout").get_by_role("img", name=re.compile("Cross-sections to scale")).bounding_box()["width"] > 250
    area = BAR_SIZES[kind][1]
    for joint, column in zip(block["joints"]["joints"], columns, strict=True):
        for axis in ("x", "y"):
            ends = met[column["story_id"], column["x_m"], column["y_m"], f"beam_{axis}"][0]
            assert abs(joint[axis]["top_steel_mm2"] - ends[0] * area) <= 1e-6 and abs(joint[axis]["bottom_steel_mm2"] - ends[1] * area) <= 1e-6


def check_cutoffs(page, report, raw: bytes, placed: bytes) -> None:
    part, member = report["bar_layout"]["beams"], ("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m", "face")
    assert report["checks"]["bar_cutoff_moments"] and report["errors"]["bar_cutoff_moments_relative"] <= 1e-10
    assert page.locator('[data-state="passed"]').filter(has_text="Moments along the beams").count() == 1
    counts, pieces, column = {}, {}, {"beam_x": report["model"]["column_width_x_m"], "beam_y": report["model"]["column_depth_y_m"]}
    for line in csv.DictReader(StringIO(placed.decode())):
        if line["item"] == "main_bars":
            counts.setdefault(tuple(line[key] for key in member), {})[line["location"]] = int(line["bars"])
    for line in csv.DictReader(StringIO(raw.decode())):
        pieces.setdefault(tuple(line[key] for key in member), []).append(line)
    assert set(pieces) == set(counts)
    weight, longest = 0.0, {}
    for place, lines in pieces.items():
        clear, face = float(lines[0]["clear_span_mm"]), place[-1]
        for location, at in (("start", 0.0), ("midspan", clear / 2), ("end", clear)):
            there = sum(int(line["bars"]) for line in lines if float(line["from_mm"]) - 1e-6 <= at <= float(line["to_mm"]) + 1e-6)
            assert there == counts[place][location], (place, location)
        anchored = part["anchorage"][face]["development_mm"]
        for line in lines:
            begin, stop, size = (float(line[key]) for key in ("from_mm", "to_mm", "length_mm"))
            assert abs(stop - begin - size) < 1e-6 and size >= anchored and float(line["utilization"]) <= 1 + 1e-9, line
            weight += int(line["bars"]) * (size + 500 * column[place[0]] * ((begin == 0) + (stop == clear)))
            if line["column_end"] in ("start", "end"):
                longest[place[1], face] = max(longest.get((place[1], face), 0.0), size)
        ending = sum(int(line["bars"]) for line in lines if line["column_end"] == "start")
        first = max((int(line["bars"]) for line in lines if line["column_end"] == "start"), default=0)
        assert not ending or first <= counts[place]["start"] / 2, place
    weight *= part["geometry"]["area_mm2"] * 7850e-9
    assert abs(weight - part["cutoffs"]["steel_kg"]) <= 1e-6 * weight
    assert f"{weight / 1000:,.1f} t with these lengths" in " ".join(page.locator(".bar-layout").inner_text().split())
    rows = page.get_by_role("region", name="Lengths of the added beam bars of every story").locator("tbody tr")
    for row, story in zip(range(rows.count()), reversed([level["id"] for level in report["levels"]]), strict=True):
        cells = rows.nth(row).locator("td").all_inner_texts()
        for cell, face in zip(cells, ("top", "bottom")):
            assert cell.split(" · ")[-1] == (f"{longest[story, face]:,.0f}" if (story, face) in longest else "None"), (story, cells)
    assert page.locator(".layout-side").get_by_role("img").bounding_box()["width"] > 250
    check_drawings(page, placed)


def check_drawings(page, placed: bytes) -> None:
    with page.expect_download() as receipt:
        page.get_by_role("region", name="Analysis files").get_by_role("link", name="Reinforcement drawings").click()
    assert receipt.value.suggested_filename == "reinforcement.dxf"
    lines = receipt.value.path().read_text(encoding="ascii").splitlines()
    codes = list(zip(lines[::2], lines[1::2], strict=True))
    assert codes[0] == ("0", "SECTION") and codes[-1] == ("0", "EOF")
    bars = {}
    for line in csv.DictReader(StringIO(placed.decode())):
        if line["item"] == "main_bars":
            place = (line["story_id"], *(float(line[key]) for key in ("x_m", "y_m", "end_x_m", "end_y_m")))
            bars.setdefault(place, {})[line["location"], line["face"]] = int(line["bars"])
    section = page.locator("[data-drawings]")
    choice = section.get_by_label("Drawing").and_(section.locator("select"))
    marks = section.locator("option").evaluate_all("items => items.map(item => [item.value, item.textContent])")
    assert section.locator("[data-drawing]:visible").count() == 1 and choice.input_value() == "P1"
    dots, drawn = 0, 0
    for mark, label in marks:
        choice.select_option(mark)
        sheet = section.locator(f'[data-drawing="{mark}"]')
        assert sheet.is_visible() and section.locator("[data-drawing]:visible").count() == 1
        found = sheet.locator("svg").evaluate_all("items => items.reduce((sum, item) => sum + item.querySelectorAll('circle').length, 0)")
        dots += found
        if mark.startswith("B"):
            drawn += int(re.search(r"(\d+) pieces?$", label).group(1))
            texts = sheet.locator("svg").nth(1).locator("text").all_text_contents()
            shown = [int(re.match(r"\d+", text).group()) for text in texts if re.fullmatch(r"\d+-D\d+", text)]
            asked = [(place, face) for place in ("start", "midspan", "end") for face in ("top", "bottom")]
            turned = [(place, face) for place in ("end", "midspan", "start") for face in ("top", "bottom")]
            assert found == sum(shown) and any(shown in ([row[key] for key in asked], [row[key] for key in turned]) for row in bars.values()), mark
    assert drawn == len(bars) and dots == codes.count(("0", "CIRCLE"))
    choice.select_option("P1")
    page.evaluate("addEventListener('beforeprint', () => { window.printedDrawings = [...document.querySelectorAll('[data-drawing]')]"
                  ".filter(item => item.getClientRects().length).length; })")
    for wanted in (False, True):
        section.get_by_label("Include every drawing when printing this page").set_checked(wanted)
        page.pdf(format="A4")
        assert page.evaluate("window.printedDrawings") == (len(marks) if wanted else 1)
    section.get_by_label("Include every drawing when printing this page").set_checked(False)
    link = section.locator("[data-drawing-open^=B]:visible").first
    target = link.get_attribute("data-drawing-open")
    link.click()
    assert choice.input_value() == target and section.locator(f'[data-drawing="{target}"]').is_visible()
    assert section.locator(".is-beam-elevation:visible").bounding_box()["width"] > 700
    choice.select_option("P1")


def download_bars(page) -> tuple:
    tables = []
    for label, filename in (("Bars placed in every beam", "beam-bars.csv"), ("Bars placed in every column", "column-bars.csv"),
                            ("Where the bars of every beam end", "beam-cutoffs.csv")):
        with page.expect_download() as receipt:
            page.get_by_role("region", name="Analysis files").get_by_role("link", name=label).click()
        assert receipt.value.suggested_filename == filename
        tables.append(receipt.value.path().read_bytes())
    return tuple(tables)


def check_bundled_beam_design(page, bundled: dict) -> None:
    with page.expect_download() as receipt:
        page.get_by_role("region", name="Analysis files").get_by_role("link", name="Required reinforcement of every beam").click()
    assert receipt.value.suggested_filename == "beam-design.csv"
    beams = receipt.value.path().read_bytes()
    check_beam_design(page, bundled, beams, SEISMIC_BEAMS)
    page.get_by_text("Beam design strength · passed", exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("region", name="Analysis files").get_by_role("link", name="Required reinforcement of every column").click()
    assert receipt.value.suggested_filename == "column-design.csv"
    check_column_design(page, bundled, receipt.value.path().read_bytes(), SEISMIC_BEAMS, COLUMN_BARS)
    with page.expect_download() as receipt:
        page.get_by_role("region", name="Analysis files").get_by_role("link", name="Check of every beam-column joint").click()
    assert receipt.value.suggested_filename == "joint-design.csv"
    check_joint_design(page, bundled, receipt.value.path().read_bytes(), beams, SEISMIC_BEAMS)
    check_bar_layout(page, bundled, *download_bars(page), beams, SEISMIC_BEAMS)


def refuse_beam_design(page, message: str) -> None:
    labels = ("Concrete strength f_ck (MPa, optional)", "Yield strength of the main bars f_y (MPa)",
              "Yield strength of the stirrups f_yt (MPa)", "Concrete face to centre of the main bars (mm)")
    for label, value in zip(labels, ("30", "500", "400", "60"), strict=True):
        page.get_by_label(label).fill(value)
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/time-history")) as refused:
        page.get_by_role("button", name="Run analysis").click()
    assert refused.value.status == 422
    alert = page.get_by_role("alert").inner_text()
    assert message in alert, alert
    assert [page.get_by_label(label).input_value() for label in labels] == ["30", "500", "400", "60"]
    for label in labels:
        page.get_by_label(label).fill("")


def check_seismic_beam_run(page, output: Path, *, accessibility: bool) -> None:
    page.get_by_label("Record source").select_option("spectrum")
    page.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
    page.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
    page.get_by_label("Long-period transition TL (s)").fill("5")
    if not page.get_by_label("Structural system").is_visible():
        page.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
    page.get_by_label("Structural system").select_option("rc_intermediate_moment_frame")
    page.get_by_label("Seismic class").select_option("i")
    page.get_by_label("Live load of the floors (kN/m², optional)").fill("2.5")
    page.get_by_label("Roof live load (kN/m²)").fill("1")
    materials = {"concrete_strength_mpa": 35.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0}
    for label, value in (("Concrete strength f_ck (MPa, optional)", "35"), ("Yield strength of the main bars f_y (MPa)", "500"),
                         ("Yield strength of the stirrups f_yt (MPa)", "400"),
                         ("Concrete face to centre of the main bars (mm)", "60"),
                         ("Main bars along each column face, corners included (optional)", "4")):
        page.get_by_label(label).fill(value)
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/response-spectrum\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    files = download_files(page, output, "seismic-beams", (
        ("Analysis record", "response-spectrum.json"), ("Required reinforcement of every beam", "beam-design.csv"),
        ("Required reinforcement of every column", "column-design.csv"),
        ("Check of every beam-column joint", "joint-design.csv"), ("Building model", "building.json")))
    args = [sys.executable, "-m", "windforma", "analyze-response-spectrum", "--model", files["building.json"], "--design-sds", "0.5",
            "--design-sd1", "0.3", "--design-long-period", "5",
            "--design-system", "rc-intermediate-moment-frame", "--seismic-class", "i", "--live-load", "2.5", "--roof-live-load", "1",
            "--concrete-strength", "35", "--rebar-yield", "500", "--stirrup-yield", "400", "--bar-centre", "60",
            "--column-bars", "4"]
    raw = files["response-spectrum.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "beams-csv"]) == files["beam-design.csv"].read_bytes()
    report = json.loads(raw)
    assert all(report["checks"].values()) and list(report["checks"])[-5:] == [
        "beam_design_strength", "column_design_strength", "joint_design_strength", "bar_layout_strength", "bar_cutoff_moments"]
    check_beam_design(page, report, files["beam-design.csv"].read_bytes(), materials)
    assert subprocess.check_output([*args, "--format", "columns-csv"]) == files["column-design.csv"].read_bytes()
    check_column_design(page, report, files["column-design.csv"].read_bytes(), materials, 4)
    assert subprocess.check_output([*args, "--format", "joints-csv"]) == files["joint-design.csv"].read_bytes()
    check_joint_design(page, report, files["joint-design.csv"].read_bytes(), files["beam-design.csv"].read_bytes(), materials)
    placed = download_bars(page)
    assert placed == tuple(subprocess.check_output([*args, "--format", kind]) for kind in ("beam-bars-csv", "column-bars-csv", "beam-cutoffs-csv"))
    check_bar_layout(page, report, *placed, files["beam-design.csv"].read_bytes(), materials)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "seismic-beams", raw, view=True, legend=MODE_SHAPE)
    if accessibility:
        audit_accessibility(page, output, "seismic-beam-results")
    page.screenshot(path=output / "seismic-beams-mobile.png", full_page=True)
    print(json.dumps({"seismic_beams": report["beam_design"]["counts"], "seismic_joints": report["joint_design"]["counts"],
                      "seismic_beam_strength_relative": report["errors"]["beam_design_strength_relative"]}))


def check_snow(page, path: Path) -> None:
    load = 0.7 * 1.0 * 1.2 * 1.1 * 3
    section = " ".join(page.get_by_role("region", name="Member forces with gravity loads").inner_text().split())
    assert f"Snow S is {load:.2f} kN/m² on the roof" in section and "1.2D + 1.6S + 0.5L" in section and "1.2D + 1.0E + 0.5L + 0.2S" in section
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            (most, few), (roof, snow, shaken) = live_range(row, "live"), (float(row[key]) for key in ("roof_live", "snow", "seismic_design"))
            deep, thin = live_range(row, "snow")
            dead, staged = dead_range(row)
            size = max(abs(dead), abs(staged), most, -few, abs(snow), shaken, 1.0)
            assert abs(snow - load * roof) <= 1e-9 * size, row
            for name, terms, push in (("1.7-2S", (1.6 * most, 1.6 * few, 0.5 * deep, 0.5 * thin), 0.0),
                                      ("1.7-3S", (1.6 * deep, 1.6 * thin, 0.5 * most, 0.5 * few), 0.0),
                                      ("1.7-5", (0.5 * most, 0.5 * few, 0.2 * deep, 0.2 * thin), shaken)):
                high = 1.2 * dead + push + sum(max(term, 0.0) for term in terms)
                low = 1.2 * staged - push + sum(min(term, 0.0) for term in terms)
                assert abs(float(row[f"{name}_largest"]) - high) <= 1e-9 * size and abs(float(row[f"{name}_smallest"]) - low) <= 1e-9 * size, row


def check_special_frame_run(page, output: Path, *, accessibility: bool) -> None:
    page.goto(re.sub(r"/response-spectrum.*", "/time-history", page.url))
    page.get_by_label("Record source").select_option("spectrum")
    for label, value in (("Short-period design acceleration SDS (g)", "0.5"), ("Design acceleration at 1 s, SD1 (g)", "0.3"),
                         ("Long-period transition TL (s)", "5")):
        page.get_by_label(label).fill(value)
    page.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
    page.get_by_label("Structural system").select_option("rc_special_moment_frame")
    page.get_by_label("Seismic class").select_option("i")
    for label, value in (("Live load of the floors (kN/m², optional)", "2.5"), ("Roof live load (kN/m²)", "1"),
                         ("Concrete strength f_ck (MPa, optional)", "40"), ("Yield strength of the main bars f_y (MPa)", "400"),
                         ("Yield strength of the stirrups f_yt (MPa)", "400"), ("Concrete face to centre of the main bars (mm)", "65"),
                         ("Main bars along each column face, corners included (optional)", "4"),
                         ("Ground snow load (kN/m², optional)", "3")):
        page.get_by_label(label).fill(value)
    page.get_by_label("Column width along X (m)").fill("700")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/time-history")) as refused:
        page.get_by_role("button", name="Run analysis").click()
    assert refused.value.status == 422 and "Did you enter millimetres" in page.get_by_role("alert").inner_text()
    assert page.get_by_label("Ground snow load (kN/m², optional)").input_value() == "3"
    page.get_by_label("Column width along X (m)").fill("0.7")
    page.get_by_label("Building below the roof").select_option("no")
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/response-spectrum\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    files = download_files(page, output, "special-frame", (
        ("Analysis record", "response-spectrum.json"), ("Building model", "building.json"),
        ("Member forces with gravity load combinations", "load-combinations.csv")))
    check_snow(page, files["load-combinations.csv"])
    report = json.loads(files["response-spectrum.json"].read_bytes())
    ends, stood, cuts = download_bars(page)
    args = [sys.executable, "-m", "windforma", "analyze-response-spectrum", "--model", files["building.json"], "--design-sds", "0.5",
            "--design-sd1", "0.3", "--design-long-period", "5", "--design-system", "rc-special-moment-frame",
            "--seismic-class", "i", "--live-load", "2.5", "--roof-live-load", "1", "--concrete-strength", "40", "--rebar-yield", "400",
            "--stirrup-yield", "400", "--bar-centre", "65", "--column-bars", "4", "--ground-snow", "3", "--importance", "1", "--unheated"]
    assert subprocess.check_output([*args, "--format", "beam-bars-csv"]) == ends
    check_cutoffs(page, report, cuts, ends)
    block = report["bar_layout"]
    assert block["adequate"] and all(row["adequate"] for row in block["special_frame"]["limits"])
    shears, bars, member = {}, {}, ("member", "story_id", "x_m", "y_m", "end_x_m", "end_y_m")
    for line in csv.DictReader(StringIO(ends.decode())):
        place = tuple(line[key] for key in member)
        if line["item"] == "main_bars":
            bars.setdefault(place, {})[line["location"], line["face"]] = (float(line["placed"]), float(line["effective_depth_mm"]))
        elif line["location"] == "ends":
            sway = 0.0
            for first, second in ((("start", "top"), ("end", "bottom")), (("start", "bottom"), ("end", "top"))):
                sway = max(sway, sum(area * 500 * (deep - area * 500 / (1.7 * 40 * 400)) for area, deep in (bars[place][first],
                                                                                                          bars[place][second])) / 5800)
            deep = min(bars[place][end, face][1] for end in ("start", "end") for face in ("top", "bottom"))
            assert 0.75 * float(line["placed"]) / 1000 * 400 * deep >= sway * (1 - 1e-9) and float(line["spacing_mm"]) <= deep / 4, line
            shears[place[1]] = max(shears.get(place[1], 0.0), sway)
    for line in csv.DictReader(StringIO(stood.decode())):
        size = BAR_SIZES[line["bar"]][0]
        assert float(line["tie_spacing_ends_mm"]) <= min(6 * size, 700 / 4, 150) and float(line["tie_spacing_middle_mm"]) <= 150, line
        assert int(line["tie_legs_x"]) * BAR_SIZES[line["tie"]][1] / float(line["tie_spacing_ends_mm"]) >= 0.09 * 40 / 400 * 600, line
    rows = page.get_by_role("region", name="Shear at the strength of the bars of every story").locator("tbody tr")
    assert rows.count() == len(report["levels"])
    for row in range(rows.count()):
        story = rows.nth(row).locator("th").inner_text()
        assert float(rows.nth(row).locator("td").first.inner_text().replace(",", "")) * 1000 >= shears[story]
    assert page.get_by_role("region", name="Size limits of a special moment frame").locator("tbody tr").count() == 7
    assert "ntermediate moment frame" not in page.locator(".bar-layout").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "special-frame-results")
    print(json.dumps({"special_frame": block["joints"]["counts"], "stirrup": block["beams"]["stirrup"]}))


def check_response_spectrum(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/time-history")
    page.get_by_role("link", name="Open the solved response spectrum analysis").click()
    page.get_by_role("heading", name="Ten-story frame under a design spectrum").wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    bundled = json.loads(SPECTRUM_RECORD.read_bytes())
    chart = page.locator('[data-chart="spectrum-modes"]')
    chart.locator("path.series").first.wait_for()
    marked = sum(row["effective_mass_ratio"] >= 0.01 for direction in bundled["directions"].values() for row in direction["modes"])
    assert chart.locator("circle.marker:not([visibility])").count() == marked and chart.locator("path.series").count() == 1
    for name in ("spectrum-drift", "spectrum-shear"):
        page.locator(f'[data-chart="{name}"] path.series').first.wait_for()
        assert page.locator(f'[data-chart="{name}"] path.series').count() == len(bundled["directions"])
    assert page.get_by_role("region", name="Combined story response values").locator("tbody tr").count() == len(bundled["levels"])
    modes = page.get_by_role("region", name="Modes along X")
    first = bundled["directions"]["x"]["modes"][0]
    assert modes.locator("tbody tr").first.locator("th").inner_text() == str(first["mode"])
    modes.get_by_role("button", name="Animate").first.click()
    assert page.locator("#frame-display").input_value() == f'mode-{first["mode"]}'
    assert re.fullmatch(MODE_SHAPE, page.locator("[data-frame-caption]").inner_text())
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    assert receipt.value.path().read_bytes() == SPECTRUM_RECORD.read_bytes()
    page.get_by_role("heading", name="Design values to KDS 41 17 00:2022", exact=True).wait_for()
    page.get_by_text("Within the KDS allowable drift", exact=True).wait_for()
    for label in ("Modes included · met", "Combination of the modes · met", "Level of the spectrum · met", "Sway stability · met",
                  "Both directions · met", "Height of the system · met", "Cracked sections · met", "Cracked frame · passed",
                  "Accidental torsion · met", "Modal response · passed", "All of the mass · passed", "Accidental torsion · passed",
                  "Member forces · passed", "Gravity loads · passed"):
        page.get_by_text(label, exact=True).wait_for()
    check_member_table(page, bundled)
    check_combination_table(page, bundled)
    check_bundled_beam_design(page, bundled)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "example-response-spectrum", SPECTRUM_RECORD.read_bytes(), view=True, legend=MODE_SHAPE)
    if accessibility:
        audit_accessibility(page, output, "example-response-spectrum")
    page.get_by_role("link", name="Set up an earthquake time history").click()
    page.get_by_label("Number of stories").fill("5")
    spectrum = page.locator("#time-history-setup details").filter(has_text="Design spectrum of the analysis")
    assert spectrum.get_attribute("open") is None and page.get_by_label("Records along X").is_visible()
    page.get_by_label("Record source").select_option("spectrum")
    assert spectrum.get_attribute("open") is not None
    for label in ("Records along X", "Directions of each record", "Required level (% of design spectrum, optional)", "Damping (% of critical)"):
        assert not page.get_by_label(label).is_visible(), label
    page.get_by_role("button", name="Run analysis").click()
    alert = page.get_by_role("alert")
    alert.wait_for()
    assert "choose the seismic zone and the site class, or enter SDS, SD1 and TL, under Design spectrum" in alert.text_content()
    assert page.get_by_label("Record source").input_value() == "spectrum" and not page.get_by_label("Records along X").is_visible()
    assert page.get_by_label("Number of stories").input_value() == "5"
    page.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
    page.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
    page.get_by_label("Long-period transition TL (s)").fill("5")
    page.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
    page.get_by_label("Structural system").select_option("steel_intermediate_moment_frame")
    page.get_by_label("Seismic class").select_option("ii")
    page.get_by_label("Live load of the floors (kN/m², optional)").fill("3")
    page.get_by_label("Roof live load (kN/m²)").fill("1")
    assert not page.get_by_label("Parking or public assembly").is_checked()
    refuse_beam_design(page, "The beam design sizes reinforcement, so it needs a reinforced concrete moment frame.")
    assert page.get_by_label("Record source").input_value() == "spectrum" and page.get_by_label("Number of stories").input_value() == "5"
    assert page.get_by_label("Structural system").input_value() == "steel_intermediate_moment_frame"
    if accessibility:
        audit_accessibility(page, output, "response-spectrum-setup")
    started = perf_counter()
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/response-spectrum\?result=[0-9a-f]{64}$"), timeout=180000)
    seconds = perf_counter() - started
    page.get_by_role("heading", name="Response spectrum analysis", exact=True).wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    files = download_files(page, output, "response-spectrum", (
        ("Analysis record", "response-spectrum.json"), ("Combined story response", "story-response.csv"),
        ("Modal response", "modal-response.csv"), ("KDS design values of every story", "design-values.csv"),
        ("Design member forces in two directions", "member-forces.csv"),
        ("Member forces with gravity load combinations", "load-combinations.csv"), ("Building model", "building.json")))
    args = [sys.executable, "-m", "windforma", "analyze-response-spectrum", "--model", files["building.json"], "--design-sds", "0.5",
            "--design-sd1", "0.3", "--design-long-period", "5",
            "--design-system", "steel-intermediate-moment-frame", "--seismic-class", "ii", "--live-load", "3",
            "--roof-live-load", "1"]
    raw = files["response-spectrum.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    for style, filename in (("story-csv", "story-response.csv"), ("modes-csv", "modal-response.csv"), ("design-csv", "design-values.csv"),
                            ("members-csv", "member-forces.csv"), ("combinations-csv", "load-combinations.csv")):
        assert subprocess.check_output([*args, "--format", style]) == files[filename].read_bytes(), filename
    report = json.loads(raw)
    assert report["kind"] == "opensees_frame_response_spectrum" and all(report["checks"].values())
    assert len(report["levels"]) == 5 and set(report["directions"]) == {"x", "y"} and report["combination"]["rule"] == "cqc"
    assert report["model"]["damping_ratio"] == 0.05 and report["p_delta"]["gravity_load_factor"] == 1
    design = report["seismic_design"]
    weight = 9.80665 * sum(level["mass_kg"] for level in report["levels"])
    longest = 1.4 * 0.0724 * sum(level["height_m"] for level in report["levels"]) ** 0.8
    for axis, direction in report["directions"].items():
        shares = [row["effective_mass_ratio"] for row in direction["modes"]]
        assert abs(sum(shares) - 1) < 1e-5 and abs(direction["mass_ratio"] - 1) < 1e-9
        alone = [row["base_shear_n"] for row in direction["modes"]]
        root, total = sum(value**2 for value in alone) ** 0.5, sum(map(abs, alone))
        assert 0.98 * root < direction["base_shear_n"] < total, (root, direction["base_shear_n"], total)
        for row in direction["modes"]:
            period = row["period_s"]
            ordinate = 0.5 * (0.4 + 0.6 * period / 0.12) if period < 0.12 else min(0.5, 0.3 / period)
            assert abs(row["spectral_acceleration_g"] - ordinate) <= 1e-12
            inertia = row["effective_mass_ratio"] * weight * ordinate
            assert inertia * (1 - 1e-9) <= row["base_shear_n"] <= 1.08 * inertia, (row["mode"], inertia, row["base_shear_n"])
        period = min(direction["fundamental_period_s"], longest)
        coefficient = max(min(0.5, 0.3 / period) / 4.5, 0.044 * 0.5, 0.01)
        assert 0.9 * direction["base_shear_n"] < direction["floor_force_base_shear_n"] < direction["base_shear_n"]
        expected = max(direction["floor_force_base_shear_n"] / 4.5, 0.85 * coefficient * weight)
        assert abs(design["directions"][axis]["design_base_shear_n"] - expected) <= 1e-9 * expected
    worst = max(level["drift_ratio"][axis]["value"] for level in report["levels"] for axis in report["directions"]) * 4 / 4.5
    assert abs(design["drift"]["governing"]["design_drift_ratio"] - worst) <= 1e-12 and design["drift"]["allowable_ratio"] == 0.020
    page.get_by_text("Not a design check yet: 2 conditions of KDS open" if worst <= 0.020 else "Above the KDS allowable drift",
                     exact=True).wait_for()
    assert [row["key"] for row in design["conditions"] if not row["met"]] == ["solid_sections", "panel_zones"]
    check_member_values(report, files["member-forces.csv"])
    check_member_table(page, report)
    check_combination_values(report, files["load-combinations.csv"], files["member-forces.csv"], 3.0, 1.0)
    check_combination_table(page, report)
    page.get_by_text("2 of them are open", exact=False).wait_for()
    assert page.get_by_role("region", name="Combined story response values").locator("tbody tr").count() == 5
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "response-spectrum", raw, view=True, legend=MODE_SHAPE)
    if accessibility:
        audit_accessibility(page, output, "response-spectrum-results")
    page.screenshot(path=output / "response-spectrum-mobile.png", full_page=True)
    page.get_by_role("link", name="← Earthquake time history").click()
    page.get_by_role("heading", name="Saved response spectrum analyses").wait_for()
    assert page.get_by_role("link", name=re.compile(r"^5 stories · SDS 0\.5 g · SD1 0\.3 g · P-Δ · KDS design values")).count() == 1
    check_seismic_beam_run(page, output, accessibility=accessibility)
    check_special_frame_run(page, output, accessibility=accessibility)
    print(json.dumps({"response_spectrum_seconds": seconds, "modal_static_relative": report["errors"]["modal_static_relative"],
                      "modal_completeness": report["errors"]["modal_completeness"]}))


def torsion_rows(page) -> list[list[str]]:
    table = page.get_by_role("region", name="Accidental torsion of every story")
    return [[cell.inner_text() for cell in row.locator("th, td").all()] for row in table.locator("tbody tr").all()]


def expected_torsion_rows(report: dict) -> list[list[str]]:
    twist, design = report["accidental_torsion"]["directions"], report["seismic_design"]["levels"]
    rows = []
    for k in reversed(range(len(report["levels"]))):
        stories = [twist[axis]["stories"][k] for axis in twist]
        rows.append([report["levels"][k]["id"],
                     *[f'{design[k]["design_torsional_moment_nm"][axis] / 1000:,.0f}' for axis in twist],
                     *[f'{story["displacement_ratio"]:.3f}' for story in stories],
                     *[f'{story["amplification_factor"]:.3f}' for story in stories]])
    return rows


def run_narrow_plan(page, output: Path, prefix: str, sds: str, sd1: str) -> tuple[dict, bytes]:
    for label, value in (("Number of stories", "3"), ("Bays along X", "8"), ("Bay width along X (m)", "7"), ("Bays along Y", "1"),
                         ("Bay width along Y (m)", "7")):
        page.get_by_label(label).fill(value)
    page.get_by_label("Record source").select_option("spectrum")
    page.get_by_label("Short-period design acceleration SDS (g)").fill(sds)
    page.get_by_label("Design acceleration at 1 s, SD1 (g)").fill(sd1)
    page.get_by_label("Long-period transition TL (s)").fill("5")
    if not page.get_by_label("Structural system").is_visible():
        page.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
    page.get_by_label("Structural system").select_option("steel_intermediate_moment_frame")
    page.get_by_label("Seismic class").select_option("ii")
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/response-spectrum\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_role("heading", name="Accidental torsion", exact=True).wait_for()
    files = download_files(page, output, prefix, (
        ("Analysis record", "response-spectrum.json"), ("Combined story response", "story-response.csv"),
        ("KDS design values of every story", "design-values.csv"), ("Building model", "building.json")))
    args = [sys.executable, "-m", "windforma", "analyze-response-spectrum", "--model", files["building.json"], "--design-sds", sds,
            "--design-sd1", sd1, "--design-long-period", "5",
            "--design-system", "steel-intermediate-moment-frame", "--seismic-class", "ii"]
    raw = files["response-spectrum.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    for style, filename in (("story-csv", "story-response.csv"), ("design-csv", "design-values.csv")):
        assert subprocess.check_output([*args, "--format", style]) == files[filename].read_bytes(), filename
    report = json.loads(raw)
    assert all(report["checks"].values()) and report["checks"]["accidental_torsion"]
    assert report["errors"]["accidental_torsion_relative"] <= report["tolerances"]["solver_relative"]
    return report, raw


def check_torsion_values(report: dict, *, amplified: bool) -> None:
    twist, design = report["accidental_torsion"], report["seismic_design"]
    lines = report["frame"]["column_lines_x_m"]
    assert report["frame"]["plan_m"] == [56, 7] and len(lines) == 9
    assert twist["irregular"] and design["accidental_torsion"]["irregular"] and design["accidental_torsion"]["amplified"] is amplified
    centre = sum(lines) / len(lines)
    identical_frames = 1 + 0.05 * 56 * 28 * len(lines) / sum((line - centre) ** 2 for line in lines)
    assert abs(identical_frames - 1.24) < 1e-12
    assert 1.2 < twist["directions"]["y"]["largest_ratio"]["value"] < identical_frames
    assert 1 <= twist["directions"]["x"]["largest_ratio"]["value"] < 1.01
    largest = 1.0
    for axis, across in (("x", 7.0), ("y", 56.0)):
        direction, correction = twist["directions"][axis], design["directions"][axis]["correction_factor"]
        assert abs(direction["eccentricity_m"] - 0.05 * across) <= 1e-12 and direction["plan_dimension_m"] == across
        for level, row, designed in zip(report["levels"], direction["stories"], design["levels"], strict=True):
            moment = 0.05 * across * level["story_shear_n"][axis]
            factor = min(max((row["displacement_ratio"] / 1.2) ** 2, 1.0), 3.0)
            drift, turned = level["drift_ratio"][axis], row["amplified_drift_ratio"]
            assert abs(row["torsional_moment_nm"] - moment) <= 1e-9 * moment
            assert abs(row["amplification_factor"] - factor) <= 1e-12
            assert abs(row["amplified_torsional_moment_nm"] - factor * moment) <= 1e-9 * moment
            assert abs(drift["value"] - drift["combined_modes"] - drift["accidental_torsion"]) <= 1e-15
            assert turned["value"] >= drift["value"] > drift["combined_modes"] and turned["combined_modes"] == drift["combined_modes"]
            used, edge = (factor, turned) if amplified else (1.0, drift)
            largest = max(largest, used)
            assert abs(designed["design_torsional_moment_nm"][axis] - used * moment / 4.5 * correction) <= 1e-9 * moment
            assert abs(designed["design_drift_ratio"][axis] - edge["value"] * 4 / 4.5) <= 1e-15
    assert abs(design["accidental_torsion"]["largest_amplification"] - largest) <= 1e-12 and (largest > 1) is amplified
    worst = max(level["design_drift_ratio"][axis] for level in design["levels"] for axis in ("x", "y"))
    assert abs(design["drift"]["governing"]["design_drift_ratio"] - worst) <= 1e-15


def check_accidental_torsion(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/time-history")
    page.get_by_role("link", name="Open the solved response spectrum analysis").click()
    page.get_by_role("heading", name="Accidental torsion", exact=True).wait_for()
    bundled = json.loads(SPECTRUM_RECORD.read_bytes())
    section, plan = page.locator("section.accidental-torsion"), page.locator("figure.torsion-plan")
    assert not bundled["accidental_torsion"]["irregular"] and bundled["seismic_design"]["seismic_design_category"]["governing"] == "D"
    page.get_by_role("img", name="Floor plan of 12 by 13 m with the columns and the centre of mass. The seismic force is assumed to "
                                 "act 0.65 m to either side of the centre for the force along X and 0.6 m for the force along Y."
                     ).wait_for()
    assert plan.locator("circle.plan-column").count() == 9 and plan.locator("line.force-line").count() == 4
    assert section.get_by_text("not torsionally irregular", exact=True).count() == 1
    assert torsion_rows(page) == expected_torsion_rows(bundled)
    assert all(row[5:] == ["1.000", "1.000"] for row in torsion_rows(page))
    page.get_by_role("link", name="Set up an earthquake time history").click()
    report, raw = run_narrow_plan(page, output, "torsion", "0.5", "0.3")
    check_torsion_values(report, amplified=True)
    design = report["seismic_design"]
    assert design["seismic_design_category"] == {"short_period": "D", "one_second": "D", "governing": "D"}
    section, plan = page.locator("section.accidental-torsion"), page.locator("figure.torsion-plan")
    page.get_by_role("img", name="Floor plan of 56 by 7 m with the columns and the centre of mass. The seismic force is assumed to "
                                 "act 0.35 m to either side of the centre for the force along X and 2.8 m for the force along Y."
                     ).wait_for()
    assert plan.locator("circle.plan-column").count() == 18 and plan.locator("line.force-line").count() == 4
    assert section.get_by_text("torsional irregularity H-1", exact=True).count() == 1
    heads = [cell.inner_text() for cell in page.get_by_role("region", name="Accidental torsion of every story").locator("thead th").all()]
    assert [" ".join(head.split()) for head in heads] == [
        "STORY", "DESIGN MOMENT X (KN·M)", "DESIGN MOMENT Y (KN·M)", "δmax / δavg X", "δmax / δavg Y", "Ax X", "Ax Y"], heads
    assert torsion_rows(page) == expected_torsion_rows(report)
    largest = design["accidental_torsion"]["largest_amplification"]
    assert section.get_by_text(f"{largest:.3f}", exact=True).count() >= 1
    condition = page.locator(".condition-list li").filter(has_text="Accidental torsion · met")
    assert "torsional irregularity H-1 (Table 5.3-1). In seismic design category D" in condition.inner_text()
    assert page.locator(".fact-grid div").filter(has_text="Seismic design category").locator("dd").inner_text().startswith("D · ")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "torsion", raw, view=True, legend=MODE_SHAPE)
    if accessibility:
        audit_accessibility(page, output, "accidental-torsion-results")
    page.screenshot(path=output / "accidental-torsion-mobile.png", full_page=True)
    page.get_by_role("link", name="← Earthquake time history").click()
    page.get_by_role("heading", name="Saved response spectrum analyses").wait_for()
    low, _ = run_narrow_plan(page, output, "torsion-low", "0.2", "0.08")
    check_torsion_values(low, amplified=False)
    assert low["seismic_design"]["seismic_design_category"] == {"short_period": "B", "one_second": "B", "governing": "B"}
    section = page.locator("section.accidental-torsion")
    assert section.get_by_text("this building is in category B, so the moments are used as they are.", exact=False).count() == 1
    assert section.get_by_text("listed for reference and not applied", exact=False).count() == 1
    assert torsion_rows(page) == expected_torsion_rows(low)
    condition = page.locator(".condition-list li").filter(has_text="Accidental torsion · met")
    assert "this building is in category B." in condition.inner_text()
    print(json.dumps({"torsion_ratio": report["accidental_torsion"]["directions"]["y"]["largest_ratio"],
                      "torsion_amplification": largest,
                      "accidental_torsion_relative": report["errors"]["accidental_torsion_relative"]}))


def check_site_spectrum(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/time-history")
    page.get_by_label("Number of stories").fill("4")
    page.get_by_label("Record source").select_option("spectrum")
    zone, ground = page.get_by_label("Site in Korea"), page.get_by_label("Site class of the ground")
    mapped, status = page.get_by_label("S from the hazard map (g, optional)"), page.locator("[data-site-result]")
    entered = [page.get_by_label(label) for label in ("Short-period design acceleration SDS (g)",
                                                      "Design acceleration at 1 s, SD1 (g)", "Long-period transition TL (s)")]
    assert status.inner_text() == "" and all(field.get_attribute("readonly") is None for field in entered)
    zone.select_option("1")
    assert status.inner_text() == "Choose the site class to work out SDS and SD1."
    assert all(field.get_attribute("readonly") is not None for field in entered)
    ground.select_option("s4")
    acceleration = 0.11 * 2.0
    short, one_second = 1.4 + (1.2 - 1.4) * (acceleration - 0.2) / 0.1, 2.0 + (1.8 - 2.0) * (acceleration - 0.2) / 0.1
    sds, sd1 = acceleration * 2.5 * short * 2 / 3, acceleration * one_second * 2 / 3
    worked = "() => document.querySelector('[data-site-result]').textContent.startsWith('S ')"
    page.wait_for_function(worked)
    assert status.inner_text() == (f"S 0.22 g · Fa 1.36 · Fv 1.96 → SDS {sds:.4g} g · SD1 {sd1:.4g} g · TL 5 s. "
                                   "The result page shows every step."), status.inner_text()
    assert [float(field.input_value()) for field in entered] == [float(f"{sds:.6g}"), float(f"{sd1:.6g}"), 5.0]
    mapped.fill("0.35")
    mapped.press("Tab")
    page.wait_for_function("() => document.querySelector('[data-site-result]').textContent.includes('0.3 g')")
    assert [field.input_value() for field in entered] == ["", "", ""]
    mapped.fill("")
    mapped.press("Tab")
    page.wait_for_function(worked)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "site-spectrum-setup")
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/response-spectrum\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_role("heading", name="Where the design spectrum comes from", exact=True).wait_for()
    steps = page.get_by_role("region", name="Design spectrum of the site, step by step").locator("tbody tr")
    rows = [[cell.inner_text() for cell in row.locator("th, td").all()] for row in steps.all()]
    assert [row[0] for row in rows] == [
        "Seismic zone", "Effective ground acceleration, 2,400-year return period", "Site class", "Short-period site coefficient",
        "One-second site coefficient", "Short-period design acceleration", "Design acceleration at one second", "Corner periods"], rows
    for index, value, source in ((0, "Zone I · zone factor Z = 0.11 g", "KDS 17 10 00:2024 Tables 4.2-1 and 4.2-2"),
                                 (1, "S = Z × I = 0.11 × 2.0 = 0.22 g", "KDS 41 17 00:2022 §3.2 · I from KDS 17 10 00:2024 Table 4.2-3"),
                                 (2, "S4 · deep, stiff soil", "KDS 17 10 00:2024 Table 4.2-4"),
                                 (3, "Fa = 1.36 at S = 0.22 g", "KDS 41 17 00:2022 Table 4.2-1"),
                                 (4, "Fv = 1.96 at S = 0.22 g", "KDS 41 17 00:2022 Table 4.2-2"),
                                 (5, f"SDS = S × 2.5 × Fa × 2/3 = 0.22 × 2.5 × 1.36 × 2/3 = {sds:.4f} g", "KDS 41 17 00:2022 Eq. (4.2-4)"),
                                 (6, f"SD1 = S × Fv × 2/3 = 0.22 × 1.96 × 2/3 = {sd1:.4f} g", "KDS 41 17 00:2022 Eq. (4.2-5)")):
        assert rows[index][1:] == [value, source], rows[index]
    files = download_files(page, output, "site-spectrum", (("Analysis record", "response-spectrum.json"),
                                                           ("Building model", "building.json")))
    raw = files["response-spectrum.json"].read_bytes()
    site = ["--seismic-zone", "1", "--site-class", "s4"]
    args = [sys.executable, "-m", "windforma", "analyze-response-spectrum", "--model", files["building.json"], *site]
    assert subprocess.check_output(args) == raw
    report = json.loads(raw)
    spectrum = report["spectrum"]
    assert spectrum["site"] == json.loads(subprocess.check_output([sys.executable, "-m", "windforma", "design-spectrum", *site]))
    assert abs(spectrum["sds_g"] - sds) <= 5e-7 and abs(spectrum["sd1_g"] - sd1) <= 5e-7 and spectrum["long_period_s"] == 5
    assert all(report["checks"].values()) and len(report["levels"]) == 4
    rising, corner = 0.2 * spectrum["sd1_g"] / spectrum["sds_g"], spectrum["sd1_g"] / spectrum["sds_g"]
    for direction in report["directions"].values():
        for row in direction["modes"]:
            period = row["period_s"]
            ordinate = (spectrum["sds_g"] * (0.4 + 0.6 * period / rising) if period < rising
                        else spectrum["sds_g"] if period <= corner else spectrum["sd1_g"] / period)
            assert abs(row["spectral_acceleration_g"] - ordinate) <= 1e-12, (row["mode"], ordinate)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "site-spectrum", raw, view=True, legend=MODE_SHAPE)
    if accessibility:
        audit_accessibility(page, output, "site-spectrum-results")
    page.screenshot(path=output / "site-spectrum-mobile.png", full_page=True)
    page.get_by_role("link", name="← Earthquake time history").click()
    assert page.get_by_role("link", name=re.compile(rf"^4 stories · SDS {sds:.4g} g · SD1 {sd1:.4g} g · P-Δ")).count() == 1
    page.get_by_label("Number of stories").fill("3")
    page.get_by_text("Scale to a design spectrum (optional)", exact=True).click()
    zone.select_option("2")
    ground.select_option("s2")
    page.wait_for_function(worked)
    acceleration = 0.07 * 2.0
    one_second = 1.5 + (1.4 - 1.5) * (acceleration - 0.1) / 0.1
    sds, sd1 = acceleration * 2.5 * 1.4 * 2 / 3, acceleration * one_second * 2 / 3
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/time-history\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_role("heading", name="Where the design spectrum comes from", exact=True).wait_for()
    steps = page.get_by_role("region", name="Design spectrum of the site, step by step").locator("tbody tr")
    assert steps.nth(0).locator("td").first.inner_text() == "Zone II · zone factor Z = 0.07 g"
    assert steps.nth(4).locator("td").first.inner_text() == "Fv = 1.46 at S = 0.14 g"
    files = download_files(page, output, "site-history", (("Analysis record", "time-history.json"),))
    target = json.loads(files["time-history.json"].read_bytes())["spectrum_scaling"]["target"]
    assert abs(target["sds_g"] - sds) <= 5e-7 and abs(target["sd1_g"] - sd1) <= 5e-7 and target["site"]["site"]["site_class"] == "s2"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "site-history-results")


def check_building_response(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url + "/example")
    page.get_by_role("link", name="Building response", exact=True).click()
    page.get_by_label("Axis", exact=True).select_option("y")
    page.get_by_label("Attachment node").select_option("roof")
    page.get_by_label("Quantity").select_option("drift")
    page.get_by_role("button", name="Show response").click()
    page.get_by_role("heading", name="Node-to-node drift · roof · Y").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with page.expect_download() as download:
        page.get_by_role("link", name="Download time histories").click()
    download.value.save_as(output / "tower-response-history.csv")
    with (output / "tower-response-history.csv").open(newline="") as stream:
        samples = list(csv.DictReader(stream))
    assert len(samples) == 6408 and samples[-1]["load_factor"] == "1.0"
    if accessibility:
        audit_accessibility(page, output, "building-response")


def check_project_response(page, url: str, case: Path, output: Path, *, accessibility: bool) -> None:
    page.set_viewport_size({"width": 390, "height": 840})
    page.goto(f"{url}/case?name={case.name}")
    page.get_by_role("link", name="Story loads", exact=True).click()
    page.locator('input[name="schedule"]').set_input_files(SCHEDULE)
    page.get_by_role("button", name="Calculate story loads").click()
    page.locator("summary").filter(has_text="Stick model response").click()
    form = page.locator('form[action="/building-response"]')
    fields = {"young": "32", "ix": "5.5", "iy": "7.25", "damping": "1.5", "ramp": "0.7",
              "duration": "3.5", "steps": "700", "mass_0": "140", "mass_1": "145", "mass_2": "150", "mass_3": "115"}
    for name, value in fields.items():
        form.locator(f'input[name="{name}"]').fill(value)
    if accessibility:
        audit_accessibility(page, output, "project-response-inputs")
    page.set_viewport_size({"width": 980, "height": 900})
    form.screenshot(path=output / "project-response-inputs.png")
    page.set_viewport_size({"width": 390, "height": 840})
    form.locator('input[name="duration"]').fill("0.1")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/building-response")) as invalid:
        form.get_by_role("button", name="Calculate building response").click()
    assert invalid.value.status == 422 and form.locator('input[name="mass_0"]').input_value() == "140"
    form.locator('input[name="duration"]').fill(fields["duration"])
    form.get_by_role("button", name="Calculate building response").click()
    page.get_by_role("heading", name="Building response", exact=True).wait_for()
    base = page.url
    page.get_by_label("Axis", exact=True).select_option("y")
    page.get_by_label("Quantity").select_option("displacement")
    page.get_by_role("button", name="Show response").click()
    page.get_by_role("heading", name="Lateral displacement · roof · Y").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for label, filename in (("Verification JSON", "building-response.json"), ("Model inputs", "response-model.json"),
                            ("Download time histories", "response-history.csv"), ("Simultaneous loads", "story-loads.csv"),
                            ("Node schedule", "node-schedule.csv")):
        with page.expect_download() as receipt:
            page.get_by_role("link", name=label, exact=True).click()
        assert receipt.value.suggested_filename == filename
        receipt.value.save_as(output / ("project-" + filename))
    args = [sys.executable, "-m", "windforma", "verify-building-response", "--case", case,
            "--loads", output / "project-story-loads.csv", "--model", output / "project-response-model.json",
            "--schedule", output / "project-node-schedule.csv"]
    raw = (output / "project-building-response.json").read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "history-csv"]) == (output / "project-response-history.csv").read_bytes()
    record = json.loads(raw)
    assert record["verified"] and record["load_case"] == case.name
    assert record["wind_from_deg"] == json.loads((case / "inputs.json").read_bytes())["wind"]["from_deg"]
    assert sum(record["model"]["mass_kg_by_story"].values()) == 550000
    if accessibility:
        audit_accessibility(page, output, "project-response-results")
    page.set_viewport_size({"width": 980, "height": 900})
    page.locator("main").screenshot(path=output / "project-response-view.png")
    page.get_by_role("link", name="← " + case.name, exact=True).click()
    page.get_by_role("heading", name="Saved building responses").wait_for()
    page.locator(f'a[href="{base.removeprefix(url)}"]').click()
    page.get_by_role("heading", name="Building response", exact=True).wait_for()


def check_example_frame(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    follow_navigation(page, "Frame analysis")
    page.get_by_role("heading", name="Tower moment frame").wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    record = json.loads(FRAME_RECORD.read_bytes())
    assert page.get_by_role("region", name="Story response values").locator("tbody tr").count() == len(record["levels"])
    page.get_by_role("combobox", name="Show").select_option("mode-1")
    frame = record["frame"]
    summary = f'{frame["column_count"]} columns · {frame["beam_count"]} beams · mode shape, normalised'
    page.get_by_role("status").filter(has_text=summary).wait_for()
    assert not page.get_by_role("slider", name="Time").is_visible()
    page.get_by_role("combobox", name="Show").select_option("history")
    assert page.get_by_role("slider", name="Time").is_visible()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    assert receipt.value.path().read_bytes() == FRAME_RECORD.read_bytes()
    check_combination_table(page, record, record["load_combinations"])
    assert page.locator('[data-state="passed"]').filter(has_text="Gravity loads").count() == 1
    tables = {}
    for label, filename in (("Member forces under every load combination", "load-combinations.csv"),
                            ("Member end forces", "frame-members.csv"),
                            ("Required reinforcement of every beam", "beam-design.csv"),
                            ("Required reinforcement of every column", "column-design.csv"),
                            ("Check of every beam-column joint", "joint-design.csv")):
        with page.expect_download() as receipt:
            page.get_by_role("region", name="Analysis files").get_by_role("link", name=label).click()
        assert receipt.value.suggested_filename == filename
        tables[filename] = receipt.value.path().read_bytes()
    choice = FRAME_COMBINATION
    options = ["--live-load", str(choice["live_load_kn_m2"]), "--roof-live-load", str(choice["roof_live_load_kn_m2"]),
               "--wind-load-multiplier", str(choice["wind_load_multiplier"])]
    check_close_table(tables["load-combinations.csv"], subprocess.check_output(
        [sys.executable, "-m", "windforma", "analyze-frame", *options, "--format", "combinations-csv"]))
    check_wind_combination_values(record, tables["load-combinations.csv"], tables["frame-members.csv"], choice["live_load_kn_m2"],
                                  choice["roof_live_load_kn_m2"], choice["wind_load_multiplier"])
    options += ["--concrete-strength", str(FRAME_BEAMS["concrete_strength_mpa"]), "--rebar-yield", str(FRAME_BEAMS["rebar_yield_mpa"]),
                "--stirrup-yield", str(FRAME_BEAMS["stirrup_yield_mpa"]), "--bar-centre", str(FRAME_BEAMS["bar_centre_mm"]),
                "--column-bars", str(COLUMN_BARS)]
    check_close_table(tables["beam-design.csv"], subprocess.check_output(
        [sys.executable, "-m", "windforma", "analyze-frame", *options, "--format", "beams-csv"]))
    check_beam_design(page, record, tables["beam-design.csv"], FRAME_BEAMS)
    check_close_table(tables["column-design.csv"], subprocess.check_output(
        [sys.executable, "-m", "windforma", "analyze-frame", *options, "--format", "columns-csv"]))
    check_column_design(page, record, tables["column-design.csv"], FRAME_BEAMS, COLUMN_BARS)
    check_close_table(tables["joint-design.csv"], subprocess.check_output(
        [sys.executable, "-m", "windforma", "analyze-frame", *options, "--format", "joints-csv"]))
    check_joint_design(page, record, tables["joint-design.csv"], tables["beam-design.csv"], FRAME_BEAMS)
    check_bar_layout(page, record, *download_bars(page), tables["beam-design.csv"], FRAME_BEAMS)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "example-frame", FRAME_RECORD.read_bytes(), view=True)
    if accessibility:
        audit_accessibility(page, output, "example-frame")
    page.screenshot(path=output / "frame-mobile.png", full_page=True)


def download_files(page, output: Path, prefix: str, labels) -> dict[str, Path]:
    files = {}
    for label, filename in labels:
        with page.expect_download() as receipt:
            page.get_by_role("region", name="Analysis files").get_by_role("link", name=label).click()
        assert receipt.value.suggested_filename == filename
        files[filename] = output / f"{prefix}-{filename}"
        receipt.value.save_as(files[filename])
    return files


def check_time_history(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    follow_navigation(page, "Time history")
    page.get_by_role("heading", name="Earthquake time history", exact=True).wait_for()
    page.get_by_role("link", name="Open the solved example").click()
    page.get_by_role("heading", name="Ten-story frame in a synthetic earthquake").wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    record = json.loads(SEISMIC_RECORD.read_bytes())
    assert page.get_by_role("region", name="Story response values").locator("tbody tr").count() == len(record["levels"])
    page.get_by_role("heading", name="Gravity and sway stability (P-Δ)", exact=True).wait_for()
    assert page.get_by_role("region", name="Story stability values").locator("tbody tr").count() == len(record["levels"])
    page.get_by_text("Gravity (P-Δ) · passed", exact=True).wait_for()
    frame = record["frame"]
    page.get_by_role("status").filter(has_text=f'{frame["column_count"]} columns · {frame["beam_count"]} beams').wait_for()
    for title in ("Ground acceleration", "Base shear", "Roof acceleration", "Response spectrum of the record"):
        page.get_by_role("heading", name=title, exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    assert receipt.value.path().read_bytes() == SEISMIC_RECORD.read_bytes()
    check_peak_table(page, record)
    for label in ("Member forces", "Member force peaks"):
        assert page.locator('[data-state="passed"]').filter(has_text=label).count() >= 1, label
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Largest force of every column and beam").click()
    assert receipt.value.suggested_filename == "member-forces.csv"
    check_close_table(receipt.value.path().read_bytes(), subprocess.check_output(
        [sys.executable, "-m", "windforma", "analyze-ground-motion", "--format", "members-csv"]))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "example-time-history", SEISMIC_RECORD.read_bytes(), view=True)
    check_printed_report(page, output, "example-time-history-reduced-motion", SEISMIC_RECORD.read_bytes(), view=True,
                         reduced_motion=True)
    if accessibility:
        audit_accessibility(page, output, "example-time-history")
    page.goto(f"{url}/example/gust-history")
    page.get_by_role("heading", name="Tower frame in gusting wind").wait_for()
    page.get_by_role("heading", name="Wind speed", exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    assert receipt.value.path().read_bytes() == GUST_HISTORY.read_bytes()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "example-gust-history", GUST_HISTORY.read_bytes(), view=True)
    if accessibility:
        audit_accessibility(page, output, "example-gust-history")
    page.goto(f"{url}/time-history")
    if accessibility:
        audit_accessibility(page, output, "time-history-setup")
    page.get_by_label("Number of stories").fill("4")
    page.get_by_text("Each floor weighs 13.0 kN/m² with its beams and columns, 207 t", exact=False).wait_for()
    page.get_by_label("Slab thickness (mm)").fill("2000")
    page.get_by_label("Slab thickness (mm)").blur()
    page.get_by_text("A slab of 2000 mm is thicker than 1000 mm", exact=False).wait_for()
    page.get_by_label("Slab thickness (mm)").fill("180")
    page.get_by_label("Slab thickness (mm)").blur()
    page.get_by_text("Each floor weighs 13.7 kN/m² with its beams and columns", exact=False).wait_for()
    page.get_by_label("Your own limit on the elastic drift (%, optional)").fill("1.5")
    page.get_by_label("Scale factor along Y").fill("")
    page.get_by_label("Record source").select_option("upload")
    page.get_by_role("button", name="Run analysis").click()
    alert = page.get_by_role("alert")
    alert.wait_for()
    assert "Choose a record file along X" in alert.text_content()
    assert page.get_by_label("Number of stories").input_value() == "4"
    page.get_by_label("Record source").select_option("sample")
    started = perf_counter()
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/time-history\?result=[0-9a-f]{64}$"), timeout=180000)
    seconds = perf_counter() - started
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_text("Every story is within the limit", exact=True).wait_for()
    files = download_files(page, output, "earthquake", (
        ("Analysis record", "time-history.json"), ("Floor time histories", "floor-history.csv"),
        ("Building model", "building.json"), ("Ground motion X", "ground-motion-x.txt")))
    args = [sys.executable, "-m", "windforma", "analyze-ground-motion", "--model", files["building.json"],
            "--record-x", files["ground-motion-x.txt"], "--drift-limit-pct", "1.5"]
    raw = files["time-history.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "history-csv"]) == files["floor-history.csv"].read_bytes()
    report = json.loads(raw)
    assert report["kind"] == "opensees_frame_time_history" and all(report["checks"].values())
    assert len(report["levels"]) == 4 and set(report["excitation"]["components"]) == {"x"}
    assert report["checks"]["p_delta_stiffness"] and report["p_delta"]["gravity_load_factor"] == 1
    assert page.get_by_role("region", name="Story stability values").locator("tbody tr").count() == 4
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "time-history-results")
    page.screenshot(path=output / "time-history-mobile.png", full_page=True)
    page.get_by_role("link", name="← Earthquake time history").click()
    page.get_by_role("heading", name="Saved earthquake time histories").wait_for()
    page.get_by_text("Scale to a design spectrum (optional)", exact=True).click()
    page.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
    page.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
    page.get_by_role("button", name="Run analysis").click()
    alert = page.get_by_role("alert")
    alert.wait_for()
    assert "enter SDS, SD1 and TL" in alert.text_content()
    choices = page.locator("#time-history-setup details")
    assert choices.filter(has_text="Scale to a design spectrum (optional)").get_attribute("open") is not None
    assert choices.filter(has_text="Design values to KDS 41 17 00 (optional)").get_attribute("open") is None
    page.get_by_label("Long-period transition TL (s)").fill("5")
    page.get_by_label("Required level (% of design spectrum, optional)").fill("117")
    page.get_by_label("Weight of the building (P-Δ)").select_option("omit")
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/time-history\?result=[0-9a-f]{64}$"), timeout=180000)
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_role("heading", name="Scaled record against the design spectrum", exact=True).wait_for()
    assert page.locator('[data-chart="scaling"] path.series').count() == 2
    scaled = download_files(page, output, "scaled-earthquake", (
        ("Analysis record", "time-history.json"), ("Building model", "building.json"),
        ("Ground motion X", "ground-motion-x.txt"), ("Ground motion Y", "ground-motion-y.txt")))
    raw = scaled["time-history.json"].read_bytes()
    assert subprocess.check_output([
        sys.executable, "-m", "windforma", "analyze-ground-motion", "--model", scaled["building.json"],
        "--record-x", scaled["ground-motion-x.txt"], "--record-y", scaled["ground-motion-y.txt"],
        "--design-sds", "0.5", "--design-sd1", "0.3", "--design-long-period", "5", "--scaling-range", "0.2", "1.5",
        "--scaling-ratio", "1.17"]) == raw
    scaling = json.loads(raw)["spectrum_scaling"]
    assert json.loads(raw)["checks"]["spectrum_scaling"] and scaling["combination"] == "srss"
    assert scaling["target"]["required_ratio"] == 1.17
    assert "p_delta" not in json.loads(raw) and "p_delta_stiffness" not in json.loads(raw)["checks"]
    page.get_by_text("Not included · first-order analysis", exact=True).wait_for()
    assert page.get_by_role("heading", name="Gravity and sway stability (P-Δ)").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "time-history-scaled")
    print(json.dumps({"time_history_seconds": seconds, "peak_relative_error": report["errors"]["peak_relative"],
                      "scale_factor": scaling["factor"], "scaling_independent_ratio": scaling["independent_ratio"]}))


def check_record_suite(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/time-history")
    page.get_by_role("link", name="Open the solved suite of seven records").click()
    page.get_by_role("heading", name="Ten-story frame in seven synthetic earthquakes").wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    bundled = json.loads(SUITE_RECORD.read_bytes())
    assert page.get_by_role("region", name="Record response values").locator("tbody tr").count() == len(SUITE_RECORDS)
    assert page.get_by_role("region", name="Design story response values").locator("tbody tr").count() == len(bundled["levels"])
    for axis in ("x", "y"):
        chart = page.locator(f'[data-chart="suite-drift-{axis}"]')
        chart.locator("path.series").first.wait_for()
        assert chart.locator("path.series.muted").count() == len(SUITE_RECORDS)
        assert chart.locator("path.series").count() == len(SUITE_RECORDS) + 2
    spectra = page.locator('[data-chart="suite-spectra"]')
    spectra.locator("path.series").first.wait_for()
    assert spectra.locator("path.series").count() == len(SUITE_RECORDS) + 2
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Suite record").click()
    assert receipt.value.path().read_bytes() == SUITE_RECORD.read_bytes()
    design = page.get_by_role("region", name="Design values of every story")
    assert design.locator("tbody tr").count() == len(bundled["levels"])
    page.get_by_role("heading", name="Design values to KDS 41 17 00:2022", exact=True).wait_for()
    page.get_by_text("Not a design check yet: 2 conditions of KDS open", exact=True).wait_for()
    page.get_by_text("2 of them are open", exact=False).wait_for()
    for label in ("Scaling level · open", "Both orientations · open", "Sway stability · met", "Accidental torsion · met",
                  "Accidental torsion · passed", "Member forces · passed", "Gravity loads · passed"):
        page.get_by_text(label, exact=True).wait_for()
    check_member_table(page, bundled, "Seismic member forces")
    check_combination_table(page, bundled)
    check_bundled_beam_design(page, bundled)
    page.get_by_role("heading", name="Accidental torsion", exact=True).wait_for()
    assert not bundled["accidental_torsion"]["irregular"] and torsion_rows(page) == expected_torsion_rows(bundled)
    assert page.locator("section.accidental-torsion").get_by_text("not torsionally irregular", exact=True).count() == 1
    with page.expect_download() as receipt:
        page.get_by_role("link", name="KDS design values of every story").click()
    assert receipt.value.path().read_text().splitlines()[0].startswith("story_id,top_z_m,direction,design_story_shear_n")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    check_printed_report(page, output, "example-record-suite", SUITE_RECORD.read_bytes(), view=False)
    if accessibility:
        audit_accessibility(page, output, "example-record-suite")
    page.get_by_role("link", name="Set up an earthquake time history").click()
    page.get_by_label("Number of stories").fill("3")
    page.get_by_label("Record source").select_option("suite")
    page.get_by_label("Directions of each record").select_option("both")
    page.get_by_text("Scale to a design spectrum (optional)", exact=True).click()
    page.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
    page.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
    page.get_by_label("Long-period transition TL (s)").fill("5")
    assert page.get_by_label("Required level (% of design spectrum, optional)").input_value() == ""
    assert page.get_by_label("With several records, scale").input_value() == "suite_mean"
    page.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
    page.get_by_label("Structural system").select_option("rc_special_moment_frame")
    page.get_by_label("Seismic class").select_option("special")
    page.get_by_label("Live load of the floors (kN/m², optional)").fill("2.5")
    page.get_by_label("Roof live load (kN/m²)").fill("1")
    refuse_beam_design(page, "give the number of main bars along each column face as well")
    assert page.get_by_label("Record source").input_value() == "suite" and page.get_by_label("Number of stories").input_value() == "3"
    assert page.get_by_label("Directions of each record").input_value() == "both"
    assert page.get_by_label("Required level (% of design spectrum, optional)").input_value() == ""
    started = perf_counter()
    page.get_by_role("button", name="Run analysis").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/time-history\?suite=[0-9a-f]{64}$"), timeout=600000)
    seconds = perf_counter() - started
    page.get_by_role("heading", name="Earthquake record suite", exact=True).wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_text("Suite scaling · passed", exact=True).wait_for()
    page.get_by_role("heading", name="Scaled records against the design spectrum", exact=True).wait_for()
    files = download_files(page, output, "suite", (
        ("Suite record", "suite.json"), ("Story response of every record", "story-response.csv"),
        ("KDS design values of every story", "design-values.csv"),
        ("Design member forces with the peak of every record", "member-forces.csv"),
        ("Member forces with gravity load combinations", "load-combinations.csv"), ("Building model", "building.json")))
    check_printed_report(page, output, "record-suite", files["suite.json"].read_bytes(), view=False)
    args = [sys.executable, "-m", "windforma", "analyze-ground-motion-suite", "--model", files["building.json"],
            "--records-x", *(paths["x"] for _, paths in SUITE_RECORDS), "--records-y", *(paths["y"] for _, paths in SUITE_RECORDS),
            "--names", *(name for name, _ in SUITE_RECORDS), "--design-sds", "0.5",
            "--design-sd1", "0.3", "--design-long-period", "5", "--scaling-ratio", "1.17", "--exchange-components",
            "--design-system", "rc-special-moment-frame", "--seismic-class", "special", "--live-load", "2.5",
            "--roof-live-load", "1"]
    raw = files["suite.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "story-csv"]) == files["story-response.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "design-csv"]) == files["design-values.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "members-csv"]) == files["member-forces.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "combinations-csv"]) == files["load-combinations.csv"].read_bytes()
    summary = json.loads(raw)
    check_suite_member_values(summary, files["member-forces.csv"])
    check_member_table(page, summary, "Seismic member forces")
    check_combination_values(summary, files["load-combinations.csv"], files["member-forces.csv"], 2.5, 1.0)
    check_combination_table(page, summary)
    page.get_by_text("no 100 % + 30 % rule is added", exact=False).wait_for()
    scaling = summary["spectrum_scaling"]
    design = summary["seismic_design"]
    assert all(row["met"] for row in design["conditions"]) and design["stability"]["within"]
    page.get_by_role("heading", name="Design values to KDS 41 17 00:2022", exact=True).wait_for()
    page.get_by_text("All of them are met.", exact=False).wait_for()
    weight = 9.80665 * sum(level["mass_kg"] for level in summary["levels"])
    longest = 1.4 * 0.0466 * sum(level["height_m"] for level in summary["levels"]) ** 0.9
    for axis, direction in design["directions"].items():
        period = min(scaling["fundamental_period_s"][axis], longest)
        coefficient = max(min(0.5, 0.3 / period) * 1.5 / 8, 0.044 * 0.5 * 1.5, 0.01)
        reduced = summary["floor_force_base_shear_n"][axis]["design"] * 1.5 / 8
        columns = summary["base_shear_n"][axis]["design"] * 1.5 / 8
        expected = max(reduced, 0.85 * coefficient * weight)
        assert abs(direction["design_base_shear_n"] - expected) <= 1e-9 * expected
        first = design["levels"][0]["design_story_shear_n"][axis]
        assert columns > reduced and abs(first - columns * expected / reduced) <= 1e-6 * expected
    twist = summary["accidental_torsion"]["directions"]
    assert not summary["accidental_torsion"]["irregular"] and not design["accidental_torsion"]["amplified"]
    for axis, direction in design["directions"].items():
        across = 13.0 if axis == "x" else 12.0
        assert abs(twist[axis]["eccentricity_m"] - 0.05 * across) <= 1e-12
        for level, row, designed in zip(summary["levels"], twist[axis]["stories"], design["levels"], strict=True):
            shear = level["peak_story_shear_n"][axis]["design"]
            drift = level["drift_ratio_with_accidental_torsion"][axis]
            assert abs(row["torsional_moment_nm"] - 0.05 * across * shear) <= 1e-9 * shear
            assert drift["records"] == level["peak_drift_ratio"][axis]["design"] and drift["accidental_torsion"] > 0
            expected = row["torsional_moment_nm"] * 1.5 / 8 * direction["correction_factor"]
            assert abs(designed["design_torsional_moment_nm"][axis] - expected) <= 1e-9 * expected
    softer = summary["cracked_sections"]
    worst = max(level["drift_ratio"][axis]["value"] for level in softer["levels"] for axis in design["directions"]) * 5.5 / 8
    for axis, period in softer["fundamental_period_s"].items():
        assert 1.2 * scaling["fundamental_period_s"][axis] < period <= scaling["period_range_s"][1] / 1.5 * (1 + 1e-5)
    assert abs(design["drift"]["governing"]["design_drift_ratio"] - worst) <= 1e-12
    assert design["drift"]["allowable_ratio"] == 0.010 and design["drift"]["within"] == (worst <= 0.010)
    page.get_by_text("Within the KDS allowable drift" if worst <= 0.010 else "Above the KDS allowable drift", exact=True).wait_for()
    assert summary["kind"] == "opensees_frame_time_history_suite" and all(summary["checks"].values())
    assert (summary["statistic"]["rule"], len(summary["records"]), len(summary["levels"])) == ("mean", len(SUITE_RECORDS), 3)
    assert (summary["statistic"]["components_exchanged"], summary["statistic"]["analysis_count"]) == (True, 2 * len(SUITE_RECORDS))
    page.get_by_text("larger of its two peaks", exact=False).first.wait_for()
    assert scaling["mode"] == "suite_mean" and abs(scaling["independent_ratio"] - 1) <= scaling["independent_tolerance"]
    assert page.get_by_role("region", name="Record response values").get_by_role("link").count() == 2 * len(SUITE_RECORDS)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "record-suite-results")
    page.screenshot(path=output / "record-suite-mobile.png", full_page=True)
    page.get_by_role("link", name="Synthetic 2", exact=True).click()
    page.get_by_role("heading", name="Synthetic 2 · record 2 of 7", exact=True).wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    page.get_by_text("This record is one of a suite", exact=False).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    record = receipt.value.path().read_bytes()
    assert sha256(record).hexdigest() == summary["records"][1]["report_sha256"]
    assert json.loads(record)["suite_scaling"]["factor"] == scaling["factors"][1]
    check_peak_table(page, json.loads(record))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "record-suite-record")
    page.get_by_role("link", name="← Record suite").click()
    page.get_by_role("heading", name="Earthquake record suite", exact=True).wait_for()
    page.get_by_role("link", name="Synthetic 2, X and Y exchanged", exact=True).click()
    page.get_by_role("heading", name="Synthetic 2 · record 2 of 7 · X and Y exchanged", exact=True).wait_for()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Analysis record").click()
    turned = receipt.value.path().read_bytes()
    assert sha256(turned).hexdigest() == summary["records"][1]["exchanged"]["report_sha256"]
    assert json.loads(turned)["suite_scaling"]["factor"] == scaling["factors"][1]
    assert json.loads(turned)["sha256"]["record_x"] == json.loads(record)["sha256"]["record_y"]
    if accessibility:
        audit_accessibility(page, output, "record-suite-exchanged")
    page.get_by_role("link", name="← Record suite").click()
    page.get_by_role("heading", name="Earthquake record suite", exact=True).wait_for()
    page.get_by_role("link", name="← Earthquake time history").click()
    page.get_by_role("heading", name="Saved record suites").wait_for()
    print(json.dumps({"record_suite_seconds": seconds, "suite_factor": scaling["suite_factor"],
                      "suite_independent_ratio": scaling["independent_ratio"],
                      "largest_peak_relative_error": summary["errors"]["largest_peak_relative"],
                      "design_base_shear_kn": {axis: direction["design_base_shear_n"] / 1000
                                               for axis, direction in design["directions"].items()},
                      "design_drift_pct": worst * 100}))


def check_project_gust(page, case: Path, files: dict[str, Path], output: Path, *, accessibility: bool) -> None:
    form = page.locator('form[action="/gust-history"]')
    form.get_by_label("Story drift limit (%, optional)").fill("0.25")
    started = perf_counter()
    form.get_by_role("button", name="Run gust time history").click(no_wait_after=True)
    page.wait_for_url(re.compile(r"/gust-history\?"), timeout=300000)
    seconds = perf_counter() - started
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    gust = download_files(page, output, "gust", (
        ("Analysis record", "time-history.json"), ("Floor time histories", "floor-history.csv"), ("Wind speed record", "wind-speed.csv")))
    args = [sys.executable, "-m", "windforma", "analyze-gust", "--case", case, "--loads", files["story-loads.csv"],
            "--schedule", files["node-schedule.csv"], "--model", files["frame-model.json"], "--wind", gust["wind-speed.csv"],
            "--drift-limit-pct", "0.25"]
    raw = gust["time-history.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "history-csv"]) == gust["floor-history.csv"].read_bytes()
    report = json.loads(raw)
    assert report["excitation"]["type"] == "wind_gust" and all(report["checks"].values())
    assert all(report["pressure_transfer_checks"].values()) and report["load_case"] == case.name
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "project-gust-results")
    page.screenshot(path=output / "gust-mobile.png", full_page=True)
    page.get_by_role("link", name="← Frame analysis").click()
    page.get_by_role("heading", name="Saved gust time histories").wait_for()
    print(json.dumps({"gust_history_seconds": seconds, "peak_load_factor": report["excitation"]["peak_load_factor"]}))


def check_project_frame(page, url: str, case: Path, output: Path, *, accessibility: bool) -> None:
    page.set_viewport_size({"width": 390, "height": 840})
    page.goto(f"{url}/case?name={case.name}")
    page.get_by_role("link", name="Story loads", exact=True).click()
    page.locator('input[name="schedule"]').set_input_files(SCHEDULE)
    page.get_by_role("button", name="Calculate story loads").click()
    form = page.locator('form[action="/frame-analysis"]')
    form.get_by_label("Column lines along X (m)").fill("-4, 2.5, 9")
    form.get_by_label("Column lines along Y (m)").fill("-6")
    form.get_by_label("Same mass on every floor (t)").fill("180")
    assert form.locator('input[name="mass_3"]').input_value() == "180"
    form.get_by_label("Drift limit (%, optional)").fill("0.2")
    if accessibility:
        audit_accessibility(page, output, "project-frame-inputs")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/frame-analysis")) as invalid:
        form.get_by_role("button", name="Run frame analysis").click()
    assert invalid.value.status == 422 and form.locator('input[name="mass_0"]').input_value() == "180"
    assert "between 2 and" in page.get_by_role("alert").inner_text()
    form.get_by_label("Column lines along Y (m)").fill("-6, -1.5, 3")
    form.get_by_label("Live load of the floors (kN/m², optional)").fill("3")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/frame-analysis")) as invalid:
        form.get_by_role("button", name="Run frame analysis").click()
    assert invalid.value.status == 422 and form.locator('input[name="live_load"]').input_value() == "3"
    assert "need both the live load of the floors and the multiplier" in page.get_by_role("alert").inner_text()
    form.get_by_label("Roof live load (kN/m²)").fill("1")
    form.get_by_label("Design wind load ÷ CFD load").fill("2.2")
    form.get_by_label("Concrete strength f_ck (MPa, optional)").fill("27")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/frame-analysis")) as invalid:
        form.get_by_role("button", name="Run frame analysis").click()
    assert invalid.value.status == 422 and form.locator('input[name="concrete_strength"]').input_value() == "27"
    assert "A beam design needs all four entries" in page.get_by_role("alert").inner_text()
    form.get_by_label("Yield strength of the main bars f_y (MPa)").fill("500")
    form.get_by_label("Yield strength of the stirrups f_yt (MPa)").fill("400")
    form.get_by_label("Concrete face to centre of the main bars (mm)").fill("60")
    form.get_by_label("Main bars along each column face, corners included (optional)").fill("3")
    start = perf_counter()
    form.get_by_role("button", name="Run frame analysis").click()
    page.get_by_text("All verification checks passed", exact=True).wait_for(timeout=120_000)
    seconds = round(perf_counter() - start, 2)
    result = page.url
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    files = {}
    for label, filename in (("Analysis record", "frame-response.json"), ("Floor time histories", "frame-history.csv"),
                            ("Member end forces", "frame-members.csv"),
                            ("Member forces under every load combination", "load-combinations.csv"),
                            ("Required reinforcement of every beam", "beam-design.csv"),
                            ("Required reinforcement of every column", "column-design.csv"),
                            ("Check of every beam-column joint", "joint-design.csv"),
                            ("Frame model inputs", "frame-model.json"),
                            ("Story loads", "story-loads.csv"), ("Floor node schedule", "node-schedule.csv")):
        with page.expect_download() as receipt:
            page.get_by_role("region", name="Analysis files").get_by_role("link", name=label).click()
        assert receipt.value.suggested_filename == filename
        files[filename] = output / ("frame-" + filename.removeprefix("frame-"))
        receipt.value.save_as(files[filename])
    args = [sys.executable, "-m", "windforma", "analyze-frame", "--case", case, "--loads", files["story-loads.csv"],
            "--schedule", files["node-schedule.csv"], "--model", files["frame-model.json"], "--drift-limit-pct", "0.2",
            "--live-load", "3", "--roof-live-load", "1", "--wind-load-multiplier", "2.2", "--concrete-strength", "27",
            "--rebar-yield", "500", "--stirrup-yield", "400", "--bar-centre", "60", "--column-bars", "3"]
    raw = files["frame-response.json"].read_bytes()
    assert subprocess.check_output(args) == raw
    assert subprocess.check_output([*args, "--format", "history-csv"]) == files["frame-history.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "member-csv"]) == files["frame-members.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "combinations-csv"]) == files["load-combinations.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "beams-csv"]) == files["beam-design.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "columns-csv"]) == files["column-design.csv"].read_bytes()
    assert subprocess.check_output([*args, "--format", "joints-csv"]) == files["joint-design.csv"].read_bytes()
    record = json.loads(raw)
    check_combination_table(page, record, record["load_combinations"])
    check_wind_combination_values(record, files["load-combinations.csv"].read_bytes(), files["frame-members.csv"].read_bytes(),
                                  3.0, 1.0, 2.2)
    check_beam_design(page, record, files["beam-design.csv"].read_bytes(),
                      {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0})
    check_column_design(page, record, files["column-design.csv"].read_bytes(),
                        {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0}, 3)
    check_joint_design(page, record, files["joint-design.csv"].read_bytes(), files["beam-design.csv"].read_bytes(),
                       {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0})
    placed = download_bars(page)
    assert placed == tuple(subprocess.check_output([*args, "--format", kind]) for kind in ("beam-bars-csv", "column-bars-csv", "beam-cutoffs-csv"))
    check_bar_layout(page, record, *placed, files["beam-design.csv"].read_bytes(),
                     {"concrete_strength_mpa": 27.0, "rebar_yield_mpa": 500.0, "stirrup_yield_mpa": 400.0, "bar_centre_mm": 60.0})
    assert record["kind"] == "opensees_frame_response" and all(record["checks"].values())
    assert record["load_case"] == case.name and record["drift_check"]["limit_pct"] == 0.2
    assert len(record["levels"]) == 4 and record["frame"]["column_count"] == 36
    if accessibility:
        audit_accessibility(page, output, "project-frame-results")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.screenshot(path=output / "frame-desktop.png", full_page=True)
    page.set_viewport_size({"width": 390, "height": 840})
    page.get_by_role("link", name="← Case results", exact=True).click()
    page.get_by_role("heading", name="Saved frame analyses").wait_for()
    page.locator(f'a[href="{result.removeprefix(url)}"]').click()
    page.get_by_text("All verification checks passed", exact=True).wait_for()
    print(json.dumps({"frame_analysis_seconds": seconds, "first_mode_hz": record["modes"][0]["frequency_hz"]}))
    check_project_gust(page, case, files, output, accessibility=accessibility)


def check_model_comparison(page, url: str, case: Path, output: Path, *, accessibility: bool) -> None:
    page.get_by_role("link", name="Edit a model copy").click()
    form = page.locator('form[action="/building-response"]')
    ix = form.get_by_label("Second moment about X (m⁴)", exact=True)
    assert float(ix.input_value()) == 5.5
    assert float(form.locator('input[name="mass_0"]').input_value()) == 140
    ix.fill("6.875")
    form.get_by_role("button", name="Calculate and compare").click()
    page.get_by_role("heading", name="Compare building responses", exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Download comparison JSON").click()
    receipt.value.save_as(output / "model-comparison.json")
    raw = (output / "model-comparison.json").read_bytes()
    result = json.loads(raw)
    assert result["comparable"]
    folder = case / "building-responses"
    inputs = [folder / result[key] / "building-response.json" for key in ("baseline_sha256", "candidate_sha256")]
    assert subprocess.check_output([sys.executable, "-m", "windforma", "compare-building-responses", *inputs]) == raw
    px, py = (result["axes"][axis] for axis in ("x", "y"))
    frequencies = py["first_mode_hz"]
    assert abs(frequencies["candidate"] / frequencies["baseline"] - 1.25 ** .5) < 1e-8
    for row in py["stories"]:
        assert abs(row["static_m"]["candidate"] - .8 * row["static_m"]["baseline"]) < 1e-10
    assert all(row["peak_displacement_m"]["magnitude_change_pct"] == 0 for row in px["stories"])
    page.set_viewport_size({"width": 390, "height": 840})
    page.get_by_label("Axis", exact=True).select_option("x")
    page.get_by_label("Attachment", exact=True).select_option("middle")
    page.get_by_label("Quantity", exact=True).select_option("drift")
    page.get_by_role("button", name="Update comparison").click()
    page.get_by_role("heading", name="Node-to-node drift · middle · X").wait_for()
    field = page.get_by_label("Drift limit (%)", exact=True)
    assert field.input_value() == ""
    field.fill("0")
    page.get_by_role("button", name="Check drift").click()
    assert "greater than zero" in page.get_by_role("alert").inner_text()
    assert field.get_attribute("aria-invalid") == "true"
    assert page.get_by_role("link", name="Download offline report").count() == 0
    field.fill("0.04")
    page.get_by_role("button", name="Check drift").click()
    check = page.locator("#drift-check")
    assert check.get_by_role("table").locator("tbody tr").count() == len(py["stories"]) * 2
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Download comparison JSON").click()
    receipt.value.save_as(output / "model-comparison.json")
    raw = (output / "model-comparison.json").read_bytes()
    assert raw == subprocess.check_output([sys.executable, "-m", "windforma", "compare-building-responses", *inputs,
                                           "--drift-limit-pct", "0.04"])

    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if accessibility:
        audit_accessibility(page, output, "compare-models")
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Download offline report").click()
    assert receipt.value.suggested_filename == "response-comparison.html"
    snapshot = output / "model-comparison.html"
    receipt.value.save_as(snapshot)
    args = [sys.executable, "-m", "windforma", "compare-building-responses", *inputs, "--format", "html",
            "--axis", "x", "--story", "middle", "--quantity", "drift", "--drift-limit-pct", "0.04"]
    assert snapshot.read_bytes() == subprocess.check_output(args)
    page.get_by_role("link", name="Swap models").click()
    page.get_by_role("heading", name="Node-to-node drift · middle · X").wait_for()
    assert field.input_value() == "0.04"
    check.get_by_role("link", name="View candidate governing history").click()
    summary = json.loads(raw)["drift_check"]
    governing = summary["intervals"][summary["models"]["baseline"]["governing_index"]]
    page.get_by_role("heading", name=f'Node-to-node drift · {governing["attachment"]} · {governing["axis"].upper()}').wait_for()
    check.get_by_role("link", name="Clear limit").click()
    assert field.input_value() == ""
    assert check.get_by_role("table").count() == 0
    page.get_by_role("link", name="← " + case.name, exact=True).click()
    page.get_by_label("Baseline model", exact=True).select_option(result["baseline_sha256"])
    page.get_by_label("Candidate model", exact=True).select_option(result["candidate_sha256"])
    page.get_by_role("button", name="Compare saved models").click()
    page.get_by_role("heading", name="Lateral displacement · roof · Y").wait_for()
    page.set_viewport_size({"width": 1024, "height": 820})
    page.locator("main").screenshot(path=output / "response-model-comparison.png")


def check_offline_comparison(browser, case: Path, output: Path) -> None:
    context = browser.new_context(offline=True, java_script_enabled=False, viewport={"width": 390, "height": 840})
    try:
        page = context.new_page()
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto((output / "model-comparison.html").resolve().as_uri())
        page.get_by_role("heading", name="Node-to-node drift · middle · X").wait_for()
        assert page.get_by_role("img", name="Time history in %.", exact=False).count() == 1
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        raw = (output / "model-comparison.json").read_bytes()
        result = json.loads(raw)
        for role in ("Baseline", "Candidate", "Comparison"):
            with page.expect_download() as receipt:
                page.get_by_role("link", name=f"{role} JSON").click()
            assert receipt.value.suggested_filename == f"{role.lower()}.json"
            expected = raw if role == "Comparison" else (
                case / "building-responses" / result[f"{role.lower()}_sha256"] / "building-response.json").read_bytes()
            assert receipt.value.path().read_bytes() == expected
        page.set_viewport_size({"width": 1060, "height": 900})
        page.emulate_media(media="print")
        assert page.get_by_role("heading", name="Project drift check").is_visible()
        assert page.get_by_role("table", name="Drift utilization by attachment and axis").locator("tbody tr").count() == 8
        assert page.get_by_role("heading", name="Global Y results").is_visible()
        assert page.get_by_role("table", name="SHA-256 fingerprints").is_visible()
        assert page.pdf(format="A4").startswith(b"%PDF-")
        assert not any(u.startswith(("http:", "https:")) for u in requests)
    finally:
        context.close()


def check_story_directions(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/studies")
    page.get_by_role("link", name="Explore the solved tower wind directions").click()
    page.get_by_role("heading", name="Governing winds by story").wait_for()
    page.locator("summary").filter(has_text="roof").focus()
    page.keyboard.press("Enter")
    roof = page.get_by_role("region", name="roof signed extrema")
    assert roof.locator("tbody tr").count() == 6
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "story-directions")
    governing = roof.get_by_role("row", name="Mz (kN·m)").get_by_role("link").last
    angle, case = governing.inner_text().split(" · ")
    governing.click()
    page.get_by_role("heading", name=f"Wind from {angle}").wait_for()
    assert page.get_by_role("region", name="Simultaneous story loads").locator("tbody tr").count() == 4
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "simultaneous-story-loads")
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Download this load case CSV").click()
    assert receipt.value.suggested_filename == f"{case}-story-loads.csv"
    data = list(csv.DictReader(StringIO(receipt.value.path().read_text())))
    entire = list(csv.DictReader(StringIO((TOWER / "directional-story-loads.csv").read_text())))
    assert data == [row for row in entire if row["load_case"] == case]
    page.get_by_role("link", name="Governing winds by story").click()
    page.get_by_role("heading", name="Governing winds by story").wait_for()
    assert page.request.get(f"{url}/story-directions?example=1&case=absent").status == 404
    assert page.request.get(f"{url}/story-directions?example=1&format=csv").status == 400


def check_wind_design(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    follow_navigation(page, "Wind design")
    page.get_by_role("heading", name="Wind design", exact=True).wait_for()
    assert page.get_by_text("10-minute mean at 10 m", exact=False).is_visible()
    assert page.get_by_role("cell", name="1.371", exact=True).is_visible()
    page.get_by_role("link", name="ASCE/SEI 7-22").click()
    assert page.get_by_text("3-second gust at 10 m", exact=False).is_visible()
    page.get_by_text("Edit design inputs", exact=True).click()
    worksheet = page.get_by_role("textbox", name="Design worksheet (TOML)")
    edited = worksheet.input_value().replace("basic_speed_m_s = 50", "basic_speed_m_s = 51")
    worksheet.fill(edited.replace('wind_speed_basis = "asce-7-22"', 'wind_speed_basis = "kds-41-12-00-2022"'))
    page.get_by_role("button", name="Calculate wind design").click()
    page.get_by_role("alert").get_by_text("confirm the basic wind speed basis", exact=False).wait_for()
    worksheet.fill(edited)
    page.get_by_role("button", name="Calculate wind design").click()
    assert page.get_by_role("heading", name="Enclosed wall strips").is_visible()
    with page.expect_download() as export:
        page.get_by_role("button", name="Calculation JSON").click()
    result = json.loads(export.value.path().read_bytes())
    assert result["basic_speed_m_s"] == 51 and len(result["wall_strip_loads"]) == 4
    assert result["wall_strip_loads"][0]["load_case"] == "positive_internal"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "wind-design")


def check_wall_cladding(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/wind-design")
    page.get_by_role("link", name="Wall cladding", exact=True).click()
    page.get_by_role("heading", name="Wall cladding design envelope").wait_for()
    envelope = page.get_by_role("region", name="Wall cladding design pressures and forces")
    assert envelope.get_by_role("row").count() == 4
    assert envelope.get_by_role("cell", name="Corner 5", exact=True).count() == 2
    page.get_by_text("Inspect peak coefficients and raw pressures", exact=True).click()
    trace = page.get_by_role("region", name="Cladding coefficient and raw pressure trace")
    assert trace.get_by_role("cell", name="-2.800", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "kds-wall-cladding")
    page.get_by_role("link", name="ASCE/SEI 7-22").click()
    assert envelope.get_by_role("cell", name="+0.770 · Code minimum", exact=True).count() == 2
    page.get_by_text("Edit design inputs", exact=True).click()
    worksheet = page.get_by_role("textbox", name="Design worksheet (TOML)")
    supplied = worksheet.input_value()
    worksheet.fill(supplied.replace("least_horizontal_dimension_m = 22", "least_horizontal_dimension_m = 10"))
    page.get_by_role("button", name="Calculate wind design").click()
    page.get_by_role("alert").get_by_text("ASCE low-rise cladding requires mean roof height", exact=False).wait_for()
    assert page.get_by_role("link", name="Wall cladding", exact=True).get_attribute("aria-current") == "page"
    worksheet.fill(supplied.replace("basic_speed_m_s = 36", "basic_speed_m_s = 37"))
    page.get_by_role("button", name="Calculate wind design").click()
    with page.expect_download() as export:
        page.get_by_role("button", name="Wall cladding CSV").click()
    with export.value.path().open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 4 and rows[2]["governing"] == "minimum_pressure"
    assert float(rows[3]["design_pressure_pa"]) < -980
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "asce-wall-cladding")


def check_guided_cladding(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/wind-design?view=cladding")
    page.get_by_role("link", name="Create wall cladding worksheet").click()
    page.get_by_role("heading", name="Create wall cladding worksheet").wait_for()
    page.get_by_role("link", name="Load example inputs").click()
    scope = page.get_by_role("checkbox", name="I verified the enclosure")
    assert not scope.is_checked()
    component = page.get_by_role("group", name="Component 1", exact=True)
    component.get_by_role("textbox", name="Component ID").fill("Facade-A")
    page.get_by_role("button", name="Add component").click()
    page.get_by_role("group", name="Component 4", exact=True).wait_for()
    assert component.get_by_role("textbox", name="Component ID").input_value() == "Facade-A"
    page.get_by_role("button", name="Remove component 4").click()
    assert page.get_by_role("group", name="Component 4", exact=True).count() == 0
    scope.check()
    if accessibility:
        audit_accessibility(page, output, "guided-kds")
    page.get_by_role("button", name="Calculate cladding pressures").click()
    page.get_by_role("rowheader", name="Facade-A").wait_for()
    with page.expect_download() as worksheet:
        page.get_by_role("button", name="Worksheet TOML").click()
    preview = calculate_worksheet(Path(worksheet.value.path()).read_text(encoding="utf-8"))
    with page.expect_download() as record:
        page.get_by_role("button", name="Calculation JSON").click()
    assert json.loads(record.value.path().read_bytes()) == json.loads(json.dumps(preview))
    page.get_by_role("button", name="Edit in form").click()
    assert component.get_by_role("textbox", name="Component ID").input_value() == "Facade-A"

    page.get_by_role("link", name="ASCE/SEI 7-22").click()
    page.get_by_role("link", name="Load example inputs").click()
    width = page.get_by_role("spinbutton", name="Least horizontal dimension (m)")
    width.fill("10")
    scope.check()
    page.get_by_role("button", name="Calculate cladding pressures").click()
    page.get_by_role("alert").get_by_text("ASCE low-rise cladding requires mean roof height", exact=False).wait_for()
    assert width.input_value() == "10"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "guided-asce")
    width.fill("22")
    page.get_by_role("button", name="Calculate cladding pressures").click()
    assert page.get_by_role("cell", name="+0.770 · Code minimum", exact=True).count() == 2


def check_roof_uplift(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/wind-design")
    page.get_by_role("link", name="Flat-roof uplift", exact=True).click()
    table = page.get_by_role("region", name="Roof panel uplift results")
    assert "−6.272" in table.inner_text().replace("-", "−")
    assert page.get_by_role("img", name="Roof plan with edge strips, corners and panel footprints").is_visible()
    if accessibility:
        audit_accessibility(page, output, "roof-uplift")
    page.get_by_role("link", name="Create roof uplift worksheet").click()
    page.get_by_role("link", name="Load example inputs").click()
    field = page.get_by_role("group", name="Component 1", exact=True)
    field.get_by_role("textbox", name="Panel ID").fill("Roof A")
    field.get_by_role("spinbutton", name="Minimum X (m)").fill("1.5")
    scope = page.get_by_role("checkbox", name="I verified the enclosure")
    assert not scope.is_checked()
    scope.check()
    page.get_by_role("button", name="Calculate roof uplift").click()
    assert "crosses a roof zone boundary" in page.get_by_role("alert").inner_text()
    assert field.get_by_role("textbox", name="Panel ID").input_value() == "Roof A"
    field.get_by_role("spinbutton", name="Minimum X (m)").fill("14.5")
    if accessibility:
        audit_accessibility(page, output, "roof-setup")
    page.get_by_role("button", name="Calculate roof uplift").click()
    with page.expect_download() as worksheet:
        page.get_by_role("button", name="Worksheet TOML").click()
    with page.expect_download() as results:
        page.get_by_role("button", name="Roof uplift CSV").click()
    cli_csv = subprocess.check_output([sys.executable, "-m", "windforma", "design-wind",
                                       worksheet.value.path(), "--format", "roof-csv"])
    assert results.value.path().read_bytes() == cli_csv
    page.get_by_role("button", name="Edit in form").click()
    assert field.get_by_role("textbox", name="Panel ID").input_value() == "Roof A"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def check_facade_validation(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    follow_navigation(page, "Pressure validation")
    page.get_by_role("heading", name="TPU T114_4 · facade mean pressure").wait_for()
    page.locator("[data-validation-plot]").wait_for(state="visible")
    assert page.locator("[data-validation-position]").count() == 12
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.get_by_label("Baseline").select_option(label="Oblique box · fine")
    page.get_by_label("Candidate").select_option(label="Wind-aligned STL · refined")
    page.get_by_label("Chart").select_option("error")
    page.get_by_role("button", name="Compare runs").focus()
    page.keyboard.press("Enter")
    page.get_by_role("heading", name="Signed error (ΔCp) by facade").wait_for()
    table = page.get_by_role("region", name="Facade pressure values")
    north = table.get_by_role("row").filter(has=page.get_by_role("rowheader", name="North", exact=True))
    assert north.get_by_role("cell").all_text_contents()[:3] == ["−0.630", "+0.181", "+0.110"]
    with page.expect_download() as export:
        page.get_by_role("link", name="Selected runs CSV").click()
    path = export.value.path()
    with path.open(newline="", encoding="utf-8") as stream:
        rows = {row["facade"]: row for row in csv.DictReader(stream)}
    assert len(rows) == 4 and float(rows["north"]["candidate_minus_observed_cp"]) > .7
    page.get_by_label("Baseline").select_option(label="Wind-aligned STL · pilot")
    page.get_by_label("Candidate").select_option(label="Wind-aligned STL · SST upwind")
    page.get_by_role("button", name="Compare runs").click()
    page.get_by_text("Compare model settings", exact=True).click()
    settings = page.get_by_role("region", name="Selected model settings")
    settings.get_by_role("cell", name="k–ω SST", exact=True).wait_for()
    settings.get_by_role("cell", name="Upwind", exact=True).wait_for()
    page.get_by_text("Both runs have identical OpenFOAM mesh fingerprints.").wait_for()
    if accessibility:
        audit_accessibility(page, output, "pressure-validation")


def check_tap_bands(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(f"{url}/validation")
    page.get_by_role("link", name="Pressure tap validation", exact=True).click()
    page.get_by_role("heading", name="North facade by elevation").wait_for()
    assert page.get_by_role("region", name="Pressure taps by elevation").get_by_role("row").count() == 5
    assert page.get_by_role("region", name="Pressure taps by horizontal span").get_by_role("row").count() == 6
    page.get_by_label("OpenFOAM run").select_option(label="SST · 117,987 cells · logarithmic inlet")
    page.get_by_role("combobox", name="Facade", exact=True).select_option("south")
    page.get_by_role("button", name="Show facade").click()
    page.get_by_role("heading", name="South facade by span").wait_for()
    assert page.get_by_text("0.0248", exact=False).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "tap-bands")


def check_inlet_form(page, url: str, output: Path) -> None:
    name = "browser-profile"
    page.goto(f"{url}/new")
    page.get_by_role("textbox", name="Case name").fill(name)
    page.get_by_text("Measured inlet profile (optional)", exact=True).focus()
    page.keyboard.press("Enter")
    profile = page.get_by_role("textbox", name="Inlet profile CSV")
    profile.fill("invalid")
    page.get_by_role("button", name="Create case").click()
    page.get_by_role("alert").wait_for()
    assert profile.input_value() == "invalid"
    profile.fill("height_m,mean_speed_m_s,k_m2_s2\n0,2,0.5\n40,10,0.7\n80,25,0.6")
    page.get_by_role("button", name="Create case").click()
    page.get_by_role("heading", name=name).wait_for()
    wind = Job.read_case(output / "cases" / name).wind
    assert wind.inlet_velocity_profile[1] == (40, 10)
    assert wind.inlet_tke_profile[1] == (40, 0.7)
    inlet_table = page.get_by_role("table", name="Inlet conditions at selected heights")
    reference = inlet_table.get_by_role("row").filter(has=page.get_by_role("rowheader", name="40", exact=True))
    assert reference.get_by_role("cell").all_text_contents() == ["20", "0.7"]
    page.get_by_text("Reference speed scale 2×", exact=False).wait_for()


def fill_stl_inputs(page, name: str, *, surroundings: bool) -> None:
    page.get_by_role("textbox", name="Case name").fill(name)
    page.get_by_label("STL file").set_input_files(GEOMETRY)
    if surroundings:
        _, triangles = decode_stl(GEOMETRY.read_bytes())
        surrounding = ascii_surface([tuple((x - 45, y, z) for x, y, z in face) for face in triangles])
        page.get_by_label("Surroundings STL (optional)").set_input_files(
            {"name": "surrounding.stl", "mimeType": "application/octet-stream", "buffer": surrounding},
        )
    page.get_by_role("spinbutton", name="Wind from (°)").fill("45")


def check_stl_turbulence_form(page, url: str, output: Path) -> None:
    name = "browser-sst"
    page.goto(f"{url}/new-stl")
    fill_stl_inputs(page, name, surroundings=True)
    page.get_by_text("Mesh and solver settings", exact=True).click()
    page.get_by_label("Turbulence model").select_option("kOmegaSST")
    page.get_by_label("Turbulence transport").select_option("upwind")
    page.get_by_role("button", name="Create case").click()
    page.get_by_role("heading", name=name, exact=True).wait_for()
    solver = Job.read_case(output / "cases" / name).solver
    assert (solver.turbulence_model, solver.turbulence_advection) == ("kOmegaSST", "upwind")
    source = output / "cases" / name
    (source / STL_MESH_ATTEMPT).touch()
    (source / "log.blockMesh").write_text("Interrupted test case")
    page.reload()
    page.get_by_role("link", name="Duplicate to retry").click()
    page.get_by_label("New case name").fill(name)
    page.get_by_role("button", name="Create new case").click()
    assert "already has that name" in page.get_by_role("alert").inner_text()
    retry = name + "-retry"
    page.get_by_label("New case name").fill(retry)
    page.get_by_role("button", name="Create new case").click()
    page.get_by_role("heading", name=retry, exact=True).wait_for()
    assert page.get_by_role("button", name="Build OpenFOAM mesh").is_visible()
    verify_workspace_stl_mesh(source.parent / retry)
    assert Job.read_case(source.parent / retry).solver == solver
    assert (source / "log.blockMesh").read_text() == "Interrupted test case"


def solve_stl_case(page, name: str) -> dict[str, float]:
    start = perf_counter()
    page.get_by_role("button", name="Create case").click()
    page.get_by_role("heading", name=name, exact=True).wait_for()
    page.locator("#case-geometry").get_by_text("Wind from 45°", exact=True).wait_for(state="attached")
    prepared = perf_counter()
    page.get_by_role("button", name="Build OpenFOAM mesh").click()
    page.get_by_text("Mesh checked", exact=True).wait_for(timeout=180_000)
    meshed = perf_counter()
    page.get_by_role("button", name="Run OpenFOAM").click()
    page.get_by_role("progressbar").wait_for(timeout=120_000)
    monitor = page.locator("[data-run-monitor]")
    monitor.locator('[data-run-stages] li[aria-current="step"]').filter(has_text="Solve the flow").wait_for(timeout=120_000)
    monitor.locator('[data-run-chart="residuals"] svg').first.wait_for(timeout=120_000)
    monitor.locator('[role="progressbar"][aria-valuenow]').wait_for(timeout=120_000)
    monitor.locator("[data-run-count]").filter(has_text=re.compile(r"Iteration [\d,]+ of [\d,]+")).wait_for(timeout=120_000)
    assert monitor.locator("[data-run-stages] li").count() >= 3
    studio = page.locator("#case-geometry")
    studio.locator("[data-live]").filter(has_text=re.compile(r"Live preview\s*Iteration [\d,]+ of [\d,]+")).wait_for(timeout=120_000)
    studio.get_by_role("group", name="Pressure coefficient colour scale").filter(has_text="· iteration").wait_for()
    assert "not a result" in studio.locator("[data-studio-status]").inner_text()
    assert studio.get_by_role("combobox", name="Colour by").input_value() == "cp"
    page.get_by_text("Numerical checks passed", exact=True).wait_for(timeout=240_000)
    studio.get_by_role("group", name="Pressure coefficient colour scale").filter(has_not_text="iteration").wait_for()
    assert page.locator("#case-geometry [data-live]").is_hidden()
    return {"prepare_seconds": round(prepared - start, 2), "mesh_seconds": round(meshed - prepared, 2),
            "solve_and_open_seconds": round(perf_counter() - meshed, 2)}


def check_flow(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.goto(url)
    if accessibility:
        audit_accessibility(page, output, "case-list")
    page.get_by_role("link", name="Open solved example").click()
    page.get_by_role("link", name="Run this example").click()
    assert page.get_by_role("combobox", name="Scene", exact=True).input_value() == "surrounded"
    assert page.get_by_role("spinbutton", name="Wind from (°)").input_value() == "45"
    page.get_by_role("textbox", name="Case name").fill(CASE_NAME)
    if accessibility:
        audit_accessibility(page, output, "tower-setup")
    timings = solve_stl_case(page, CASE_NAME)
    case = output / "cases" / CASE_NAME
    assert not (case / PREVIEW_FOLDER).exists()
    check_downloaded_report(page, case, output)
    assert Job.read_case(case) == Job.read_case(TOWER)
    page.get_by_text("Final iteration 400", exact=False).wait_for()
    scale = page.get_by_role("group", name="Pressure coefficient colour scale")
    scale.wait_for()
    colour = page.get_by_role("combobox", name="Colour by")
    assert colour.input_value() == "cp"
    bounds = scale.inner_text()
    surface = page.get_by_label("Pressure surface")
    surface.select_option("context")
    assert scale.inner_text() == bounds
    assert page.get_by_role("checkbox", name="Surroundings").is_checked()
    page.get_by_role("button", name="Maximum Cp").click()
    check_pressure_face(page, "context_pressure.csv", minimum=False, source=case)
    surface.select_option("target")
    check_pressure_face(page, "building_pressure.csv", minimum=False, source=case)
    colour.select_option("none")
    scale.wait_for(state="hidden")
    colour.select_option("cp")
    scale.wait_for()
    nav = page.get_by_role("navigation", name="On this page")
    for label, section in (("Geometry", "case-geometry"), ("Case tools", "case-tools"),
                           ("Diagnostics", "case-diagnostics"), ("Case files", "case-files")):
        nav.get_by_role("link", name=label, exact=True).focus()
        page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == section
    if accessibility:
        audit_accessibility(page, output, "solved-case")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.screenshot(path=output / "case-mobile.png", full_page=True)

    page.get_by_role("link", name="Story loads", exact=True).click()
    schedule = page.get_by_label("Story intervals and structural nodes CSV")
    schedule.set_input_files({"name": "invalid.csv", "mimeType": "text/csv", "buffer": b"id\ninvalid\n"})
    page.get_by_role("button", name="Calculate story loads").click()
    page.get_by_role("alert").wait_for()
    start = perf_counter()
    page.get_by_role("button", name="Use four-story example schedule").click()
    page.get_by_text("Force and moment conservation verified", exact=True).wait_for()
    page.get_by_text(f"Schedule · {SCHEDULE.name}", exact=True).wait_for()
    assert not schedule.is_visible()
    timings["story_transfer_seconds"] = round(perf_counter() - start, 2)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "story-export")
    for name, filename in (("Structural loads CSV", "story-loads.csv"), ("Verification record JSON", "story-loads.json")):
        with page.expect_download() as receipt:
            page.get_by_role("link", name=name).click()
        receipt.value.save_as(output / filename)
    page.get_by_text("Calculate with a different schedule", exact=True).focus()
    page.keyboard.press("Enter")
    assert schedule.is_visible()
    schedule.set_input_files(SCHEDULE)
    page.get_by_role("button", name="Calculate story loads").click()
    page.get_by_text("Force and moment conservation verified", exact=True).wait_for()
    assert not schedule.is_visible()

    summary = (output / "cases" / CASE_NAME / "stl-summary.json").read_bytes()
    solver = json.loads(summary)
    assert solver["mesh"]["mesh_check_fingerprints"]["status"] == "verified"
    assert solver["execution_inputs"]["status"] == "verified"
    assert solver["pressure_integration"]["matches_openfoam_loads"]
    assert solver["context_pressure_integration"]["matches_openfoam_loads"]
    exported = json.loads((output / "story-loads.json").read_bytes())
    assert exported["source_summary_sha256"] == sha256(summary).hexdigest()
    assert exported["schedule_sha256"] == sha256(SCHEDULE.read_bytes()).hexdigest()
    assert EXAMPLE_SCHEDULE.read_bytes() == SCHEDULE.read_bytes()
    cli = subprocess.check_output([sys.executable, "-m", "windforma", "stl-story-loads", case, SCHEDULE, "--require-converged"])
    assert exported == json.loads(cli)
    assert exported["conservation"]["matches_pressure_audit"]
    table = list(csv.DictReader(StringIO((output / "story-loads.csv").read_text(encoding="utf-8"))))
    assert [row["story_id"] for row in table] == [row["id"] for row in exported["stories"]]
    for row, story in zip(table, exported["stories"], strict=True):
        assert tuple(float(row[f"force_{axis}_n"]) for axis in "xyz") == tuple(story["force_xyz_n"])
        assert tuple(float(row[f"couple_{axis}_nm"]) for axis in "xyz") == tuple(story["couple_xyz_nm"])
    page.set_viewport_size({"width": 1440, "height": 900})
    page.screenshot(path=output / "structural-desktop.png", full_page=True)
    start = perf_counter()
    page.locator("summary").filter(has_text="Load import check").click()
    page.get_by_role("button", name="Verify in OpenSees").click()
    page.get_by_text("Import verified", exact=True).wait_for()
    timings["structural_verification_seconds"] = round(perf_counter() - start, 2)
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Download OpenSees record JSON").click()
    receipt.value.save_as(output / "structural-import.json")
    record = json.loads((output / "structural-import.json").read_bytes())
    independent = subprocess.check_output([sys.executable, "-m", "windforma", "verify-story-import",
                                           case, output / "story-loads.csv", SCHEDULE])
    assert record == json.loads(independent) and all(record["checks"].values())
    assert record["sha256"]["source_summary"] == exported["source_summary_sha256"]
    assert len(record["stories"]) == len(exported["stories"])
    evidence = {"wind_from_deg": exported["wind_from_deg"], "mesh_cells": solver["mesh"]["mesh_quality"]["cells"],
                "solver_build": solver["run"]["openfoam_build"], "story_count": len(exported["stories"]),
                "solver_summary_sha256": exported["source_summary_sha256"], "browser_wall_seconds": timings}
    (output / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence))


def check_scene_comparison(page, url: str, output: Path, *, accessibility: bool) -> None:
    page.set_viewport_size({"width": 390, "height": 840})
    page.goto(f"{url}/new-stl")
    fill_stl_inputs(page, ISOLATED_NAME, surroundings=False)
    if accessibility:
        audit_accessibility(page, output, "stl-setup")
    page.get_by_text("Mesh and solver settings", exact=True).click()
    page.get_by_role("spinbutton", name="MPI ranks").fill("2")
    solve_stl_case(page, ISOLATED_NAME)
    check_downloaded_report(page, output / "cases" / ISOLATED_NAME, output)
    page.get_by_text("Numerical checks passed", exact=True).wait_for()
    page.get_by_role("link", name="Compare STL cases").click()
    page.get_by_label("Candidate case").select_option(CASE_NAME)
    page.get_by_label("Comparison type").select_option("context")
    page.get_by_role("button", name="Compare results").click()
    page.get_by_role("heading", name="Effect of surroundings", exact=True).wait_for()
    with page.expect_download() as receipt:
        page.get_by_role("link", name="Comparison JSON").click()
    comparison_file = output / "scene-comparison.json"
    receipt.value.save_as(comparison_file)
    comparison = json.loads(comparison_file.read_bytes())
    assert comparison["both_screening_passed"]
    assert comparison["changes"]["mesh_cells"]["candidate"] > comparison["changes"]["mesh_cells"]["baseline"]

    page.get_by_role("link", name="Compare pressure taps").click()
    upload = page.get_by_label("Pressure taps CSV")
    upload.set_input_files({"name": "out-of-range.csv", "mimeType": "text/csv",
                            "buffer": b"id,x_m,y_m,z_m\nfar,1000,1000,1000\n"})
    page.get_by_role("spinbutton", name="Maximum distance to wall (m)").fill("1")
    page.get_by_role("button", name="Compare tap pressures").click()
    assert "exceeding" in page.get_by_role("alert").inner_text()
    upload.set_input_files(TAPS)
    page.get_by_role("button", name="Compare tap pressures").click()
    page.get_by_role("heading", name="Matched tap pressures").wait_for()
    assert page.get_by_role("rowheader").all_text_contents() == ["west", "sloped_east", "roof"]
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    if accessibility:
        audit_accessibility(page, output, "scene-taps")
    page.screenshot(path=output / "scene-taps-mobile.png", full_page=True)

    upload.set_input_files(TAPS)
    with page.expect_download() as receipt:
        page.get_by_role("button", name="Download tap comparison JSON").click()
    tap_file = output / "scene-taps.json"
    receipt.value.save_as(tap_file)
    native_cli = subprocess.check_output([sys.executable, "-m", "windforma", "compare-stl-context-pressure",
                                          output / "cases" / ISOLATED_NAME, output / "cases" / CASE_NAME, TAPS,
                                          "--max-distance-m", "1", "--require-converged"])
    report = json.loads(tap_file.read_bytes())
    assert report == json.loads(native_cli)
    assert report["taps_sha256"] == sha256(TAPS.read_bytes()).hexdigest()
    assert report["summary_sha256"] == comparison["summary_sha256"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", help="optional system Chromium executable")
    parser.add_argument("--axe", type=Path, help="optional path to axe.min.js for mobile accessibility checks")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    command = [sys.executable, "-m", "windforma", "workspace", "--root", str(output / "cases"),
               "--port", "0", "--foam-launcher", str(REPOSITORY / "scripts/openfoam-docker")]
    with (output / "workspace.log").open("w", encoding="utf-8") as log, subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=log, text=True,
    ) as process:
        try:
            line = process.stdout.readline().strip()
            if not line.startswith("Windforma workspace: http://127.0.0.1:"):
                raise RuntimeError("Windforma workspace did not start. See workspace.log.")
            url = line.split()[-1]
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chromium, headless=True,
                                                     args=["--enable-unsafe-swiftshader"])
                try:
                    check_offline_tower(browser, output, args.axe)
                    page = browser.new_page(viewport={"width": 390, "height": 840}, accept_downloads=True)
                    if args.axe:
                        page.add_init_script(path=args.axe)
                    check_solved_example(page, url, output, accessibility=args.axe is not None)
                    check_example_frame(page, url, output, accessibility=args.axe is not None)
                    check_time_history(page, url, output, accessibility=args.axe is not None)
                    check_record_suite(page, url, output, accessibility=args.axe is not None)
                    check_response_spectrum(page, url, output, accessibility=args.axe is not None)
                    check_accidental_torsion(page, url, output, accessibility=args.axe is not None)
                    check_site_spectrum(page, url, output, accessibility=args.axe is not None)
                    check_building_response(page, url, output, accessibility=args.axe is not None)
                    check_story_directions(page, url, output, accessibility=args.axe is not None)
                    check_wind_record(page, url, output, accessibility=args.axe is not None)
                    check_wind_coherence(page, url, output, accessibility=args.axe is not None)
                    check_wind_design(page, url, output, accessibility=args.axe is not None)
                    check_wall_cladding(page, url, output, accessibility=args.axe is not None)
                    check_guided_cladding(page, url, output, accessibility=args.axe is not None)
                    check_roof_uplift(page, url, output, accessibility=args.axe is not None)
                    check_facade_validation(page, url, output, accessibility=args.axe is not None)
                    check_tap_bands(page, url, output, accessibility=args.axe is not None)
                    check_stl_turbulence_form(page, url, output)
                    check_inlet_form(page, url, output)
                    check_flow(page, url, output, accessibility=args.axe is not None)
                    check_project_frame(page, url, output / "cases" / CASE_NAME, output, accessibility=args.axe is not None)
                    check_project_response(page, url, output / "cases" / CASE_NAME, output, accessibility=args.axe is not None)
                    check_model_comparison(page, url, output / "cases" / CASE_NAME, output, accessibility=args.axe is not None)
                    check_offline_comparison(browser, output / "cases" / CASE_NAME, output)
                    check_scene_comparison(page, url, output, accessibility=args.axe is not None)
                finally:
                    browser.close()
        finally:
            process.terminate()


if __name__ == "__main__":
    main()
