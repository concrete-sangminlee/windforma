"""Capture the English workspace from an existing solved STL case."""

import argparse
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory containing the solved case")
    parser.add_argument("case", help="name of the solved STL case")
    parser.add_argument("output", type=Path, help="new screenshot directory")
    parser.add_argument("--story-schedule", type=Path, help="CSV schedule for a structural export screenshot")
    parser.add_argument("--isolated-case", help="matched case without surroundings for a comparison screenshot")
    parser.add_argument("--chromium", help="optional system Chromium executable")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    command = [sys.executable, "-m", "windforma", "workspace", "--root", str(args.root), "--port", "0"]
    with subprocess.Popen(command, text=True, stdout=subprocess.PIPE) as server:
        try:
            address = server.stdout.readline().strip()
            if not address.startswith("Windforma workspace: http://127.0.0.1:"):
                raise RuntimeError("The local workspace did not start")
            url = address.split()[-1]
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chromium, headless=True,
                                                     args=["--enable-unsafe-swiftshader"])
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 1100})
                    page.goto(f"{url}/case?{urlencode({'name': args.case})}")
                    page.get_by_role("heading", name=args.case, exact=True).wait_for()
                    page.locator("#case-geometry").get_by_text(re.compile(r"Wind from \d+(?:\.\d+)?°")).first.wait_for(state="attached")
                    page.get_by_role("combobox", name="Colour by").select_option("cp")
                    page.get_by_role("group", name="Pressure coefficient colour scale").wait_for()
                    page.wait_for_timeout(800)
                    page.screenshot(path=args.output / "workspace-results.jpg", quality=94, animations="disabled")

                    if args.story_schedule:
                        page.get_by_role("link", name="Story loads", exact=True).click()
                        page.locator('input[name="schedule"]').set_input_files(args.story_schedule)
                        page.get_by_role("button", name="Calculate story loads").click()
                        page.locator('form[action="/frame-analysis"]').wait_for()
                        page.screenshot(path=args.output / "workspace-story-loads.jpg", quality=94, animations="disabled", full_page=True)

                    if args.isolated_case:
                        comparison = urlencode({"name": args.isolated_case, "candidate": args.case, "mode": "context"})
                        page.goto(f"{url}/compare-cases?{comparison}")
                        page.get_by_role("heading", name="Effect of surroundings", exact=True).wait_for()
                        page.screenshot(path=args.output / "workspace-context-comparison.jpg", quality=94,
                                        animations="disabled", full_page=True)

                    page.set_viewport_size({"width": 1280, "height": 1040})
                    page.goto(f"{url}/story-directions?example=1")
                    page.get_by_role("heading", name="Governing winds by story").wait_for()
                    page.screenshot(path=args.output / "workspace-story-directions.jpg", quality=93, animations="disabled")

                    page.goto(f"{url}/example/structural-import")
                    page.get_by_text("Import verified", exact=True).wait_for()
                    page.screenshot(path=args.output / "workspace-structural-import.jpg", quality=93, animations="disabled")

                    page.goto(f"{url}/wind-design?view=roof")
                    page.get_by_role("region", name="Roof panel uplift results").wait_for()
                    page.screenshot(path=args.output / "workspace-roof-uplift.jpg", quality=92, animations="disabled")

                    page.set_viewport_size({"width": 860, "height": 1180})
                    page.goto(f"{url}/new-tower")
                    page.get_by_role("heading", level=1).wait_for()
                    page.wait_for_load_state("networkidle")
                    page.screenshot(path=args.output / "workspace-tower-setup.jpg", quality=92, animations="disabled")

                    page.set_viewport_size({"width": 390, "height": 860})
                    page.goto(f"{url}/new-stl")
                    page.get_by_role("heading", name="Create STL case", exact=True).wait_for()
                    page.screenshot(path=args.output / "workspace-setup-mobile.jpg", quality=94, animations="disabled")

                    page.goto(f"{url}/example")
                    page.get_by_role("button", name="Minimum Cp").click()
                    geometry = page.locator("#case-geometry")
                    for width, filename in ((390, "workspace-pressure-face-mobile.jpg"), (1280, "workspace-pressure-face.jpg")):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_timeout(600)
                        geometry.screenshot(path=args.output / filename, quality=93, animations="disabled")

                    def capture(path, filename, height, step=None, clip=None, prepare=None, width=1360, top=None):
                        context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2,
                                                      reduced_motion="reduce")
                        view = context.new_page()
                        view.goto(url + path, wait_until="networkidle")
                        if prepare is not None:
                            prepare(view)
                            view.wait_for_load_state("networkidle")
                        if step is not None:
                            view.get_by_role("status").filter(has_text="columns ·").wait_for()
                            slider = view.get_by_role("slider", name="Time")
                            slider.fill(str(step))
                            slider.dispatch_event("input")
                        if clip:
                            view.locator(clip).scroll_into_view_if_needed()
                        elif top:
                            view.locator(top).evaluate("node => node.scrollIntoView({block: 'start'})")
                        else:
                            view.evaluate("for (const node of document.querySelectorAll('*')) if (node.scrollTop) node.scrollTop = 0")
                        view.wait_for_timeout(800)
                        target = view.locator(clip) if clip else view
                        target.screenshot(path=args.output / filename, type="jpeg", quality=86, animations="disabled")
                        context.close()

                    def american_edition(view):
                        view.get_by_role("link", name="ASCE/SEI 7-22").click()
                        view.get_by_text("3-second gust at 10 m", exact=False).wait_for()

                    def cladding_form(view):
                        view.get_by_role("link", name="Create wall cladding worksheet").click()
                        view.get_by_role("link", name="Load example inputs").click()
                        view.get_by_role("group", name="Component 1", exact=True).wait_for()

                    def phase_delay(view):
                        view.get_by_role("link", name="Explore a known phase delay").click()
                        slider = view.get_by_role("slider", name="Frequency bin")
                        slider.fill("3")
                        slider.dispatch_event("input")
                        view.locator("#coherence-reading").get_by_text("Phase -90°", exact=False).wait_for()
                        slider.blur()

                    def facade_runs(baseline, candidate, chart, settings=False):
                        def prepare(view):
                            view.get_by_label("Baseline").select_option(label=baseline)
                            view.get_by_label("Candidate").select_option(label=candidate)
                            view.get_by_label("Chart").select_option(label=chart)
                            view.get_by_role("button", name="Compare runs").click()
                            view.locator("[data-validation-plot]").wait_for(state="visible")
                            if settings:
                                view.get_by_text("Compare model settings", exact=True).click()
                                view.get_by_role("region", name="Selected model settings").wait_for()
                        return prepare

                    def tap_bands(view):
                        view.get_by_label("OpenFOAM run").select_option(label="SST · 117,987 cells · logarithmic inlet")
                        view.get_by_role("combobox", name="Facade", exact=True).select_option("north")
                        view.get_by_role("button", name="Show facade").click()
                        view.get_by_role("heading", name="North facade by span").wait_for()

                    def scaled_earthquake(view):
                        view.get_by_text("Scale to a design spectrum (optional)", exact=True).click()
                        view.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
                        view.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
                        view.get_by_label("Long-period transition TL (s)").fill("5")
                        view.get_by_role("button", name="Run analysis").click()
                        view.get_by_role("heading", name="Scaled record against the design spectrum").wait_for(timeout=180000)

                    def exchanged_suite(view):
                        view.get_by_label("Record source").select_option("suite")
                        view.get_by_label("Directions of each record").select_option("both")
                        view.get_by_text("Scale to a design spectrum (optional)", exact=True).click()
                        view.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
                        view.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
                        view.get_by_label("Long-period transition TL (s)").fill("5")
                        view.get_by_role("button", name="Run analysis").click(no_wait_after=True)
                        view.get_by_role("heading", name="Earthquake record suite", exact=True).wait_for(timeout=600000)

                    def first_mode(view):
                        view.get_by_role("status").filter(has_text="columns ·").wait_for()
                        view.locator('[data-chart="spectrum-modes"] circle.marker').first.wait_for()

                    def site_choice(view):
                        view.get_by_label("Record source").select_option("spectrum")
                        view.get_by_label("Site in Korea").select_option("1")
                        view.get_by_label("Site class of the ground").select_option("s4")
                        view.locator("[data-site-result]").filter(has_text="SDS").wait_for()

                    def site_analysis(view):
                        site_choice(view)
                        view.get_by_role("button", name="Run analysis").click(no_wait_after=True)
                        view.get_by_role("heading", name="Where the design spectrum comes from").wait_for(timeout=180000)
                        view.locator('[data-chart="spectrum-modes"] circle.marker').first.wait_for()

                    def narrow_plan(view):
                        for label, value in (("Number of stories", "3"), ("Bays along X", "8"), ("Bay width along X (m)", "7"),
                                             ("Bays along Y", "1"), ("Bay width along Y (m)", "7")):
                            view.get_by_label(label).fill(value)
                        view.get_by_label("Record source").select_option("spectrum")
                        view.get_by_label("Short-period design acceleration SDS (g)").fill("0.5")
                        view.get_by_label("Design acceleration at 1 s, SD1 (g)").fill("0.3")
                        view.get_by_label("Long-period transition TL (s)").fill("5")
                        view.get_by_text("Design values to KDS 41 17 00 (optional)", exact=True).click()
                        view.get_by_label("Structural system").select_option("steel_intermediate_moment_frame")
                        view.get_by_label("Seismic class").select_option("ii")
                        view.get_by_role("button", name="Run analysis").click(no_wait_after=True)
                        view.get_by_role("heading", name="Accidental torsion", exact=True).wait_for(timeout=180000)

                    def printed_report(view):
                        view.get_by_role("status").filter(has_text="columns ·").wait_for()
                        view.evaluate("document.body.style.paddingTop = '15mm'; dispatchEvent(new Event('beforeprint'))")

                    def flow_domain(view):
                        view.get_by_role("checkbox", name="Flow domain", exact=True).check()
                        view.locator("#case-geometry .viewport-label").filter(has_text="Inlet").first.wait_for(state="attached")

                    capture("/", "workspace-app-home.jpg", 860)
                    capture("/example", "workspace-pressure-studio.jpg", 860)
                    capture("/example", "workspace-flow-domain.jpg", 860, prepare=flow_domain, clip="#case-geometry")
                    capture("/example/frame-analysis", "workspace-frame-analysis.jpg", 1130, step=400)
                    capture("/example/frame-analysis", "workspace-wind-combinations.jpg", 2000,
                            clip='section[aria-labelledby="combinations-heading"]', width=1440)
                    capture("/example/frame-analysis", "workspace-beam-design.jpg", 2000,
                            clip='section[aria-labelledby="beams-heading"]', width=1440)
                    capture("/example/response-spectrum", "workspace-column-design.jpg", 2600,
                            clip='section[aria-labelledby="columns-heading"]', width=1440)
                    capture("/example/response-spectrum", "workspace-joint-design.jpg", 2600,
                            clip='section[aria-labelledby="joints-heading"]', width=1440)
                    capture("/example/response-spectrum", "workspace-bar-layout.jpg", 3400,
                            clip='section[aria-labelledby="bars-heading"]', width=1440)
                    capture("/time-history", "workspace-time-history-setup.jpg", 1930)
                    capture("/example/time-history", "workspace-time-history.jpg", 1290, step=974)
                    capture("/time-history", "workspace-time-history-scaling.jpg", 1000, prepare=scaled_earthquake,
                            clip='section[aria-labelledby="scaling-heading"]')
                    capture("/example/time-history", "workspace-print-report.jpg", 972, prepare=printed_report, width=794)
                    capture("/example/time-history", "workspace-time-history-gravity.jpg", 1000,
                            clip='section[aria-labelledby="gravity-heading"]', width=1180)
                    capture("/example/time-history-suite", "workspace-record-suite.jpg", 1490)
                    capture("/example/time-history-suite", "workspace-record-suite-scaling.jpg", 1000,
                            clip='section[aria-labelledby="spectra-heading"]', width=1180)
                    capture("/example/time-history-suite", "workspace-design-values.jpg", 1900,
                            top='section[aria-labelledby="design-heading"]', width=1440)
                    capture("/time-history", "workspace-record-suite-exchanged.jpg", 1000, prepare=exchanged_suite,
                            clip='section[aria-labelledby="records-heading"]')
                    capture("/example/response-spectrum", "workspace-response-spectrum.jpg", 1386, prepare=first_mode)
                    capture("/example/response-spectrum", "workspace-response-spectrum-modes.jpg", 1250, prepare=first_mode,
                            clip=".frame-layout", width=1440)
                    capture("/example/response-spectrum", "workspace-member-forces.jpg", 1300,
                            clip='section[aria-labelledby="members-heading"]')
                    capture("/example/response-spectrum", "workspace-load-combinations.jpg", 1500,
                            clip='section[aria-labelledby="combinations-heading"]', width=1440)
                    capture("/example/time-history-suite", "workspace-suite-member-forces.jpg", 1300,
                            clip='section[aria-labelledby="members-heading"]')
                    capture("/time-history", "workspace-accidental-torsion.jpg", 1300, prepare=narrow_plan,
                            clip='section[aria-labelledby="torsion-heading"]', width=1180)
                    capture("/time-history", "workspace-site-spectrum-form.jpg", 1000, prepare=site_choice,
                            clip="[data-design-spectrum]", width=1180)
                    capture("/time-history", "workspace-site-spectrum.jpg", 1500, prepare=site_analysis,
                            clip='section[aria-labelledby="spectrum-heading"]', width=1180)
                    capture("/example/gust-history", "workspace-gust-history.jpg", 1000, step=80, clip=".chart-grid")
                    capture("/", "workspace-workbench.jpg", 835)
                    capture("/wind-design", "workspace-wind-design.jpg", 1240, prepare=american_edition)
                    capture("/wind-design?view=cladding", "workspace-wall-cladding.jpg", 1000)
                    capture("/wind-design?view=cladding", "workspace-guided-cladding.jpg", 1160, prepare=cladding_form)
                    capture("/wind-record?example=1", "workspace-wind-record.jpg", 1150)
                    capture("/wind-coherence", "workspace-wind-coherence.jpg", 1100, prepare=phase_delay)
                    capture("/validation", "workspace-tpu-validation.jpg", 1110,
                            prepare=facade_runs("Oblique box · fine", "Wind-aligned STL · pilot", "Mean Cp"))
                    capture("/validation", "workspace-tpu-sensitivity.jpg", 1460,
                            prepare=facade_runs("Wind-aligned STL · pilot", "Wind-aligned STL · SST upwind", "Signed error", settings=True))
                    capture("/tap-validation", "workspace-tpu-tap-bands.jpg", 1240, prepare=tap_bands)
                finally:
                    browser.close()
        finally:
            server.terminate()


if __name__ == "__main__":
    main()
