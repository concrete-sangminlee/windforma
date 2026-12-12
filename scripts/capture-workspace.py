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

                    def capture(path, filename, height, step=None, clip=None):
                        context = browser.new_context(viewport={"width": 1360, "height": height}, device_scale_factor=2,
                                                      reduced_motion="reduce")
                        view = context.new_page()
                        view.goto(url + path, wait_until="networkidle")
                        if step is not None:
                            view.get_by_role("status").filter(has_text="columns ·").wait_for()
                            slider = view.get_by_role("slider", name="Time")
                            slider.fill(str(step))
                            slider.dispatch_event("input")
                        if clip:
                            view.locator(clip).scroll_into_view_if_needed()
                        else:
                            view.evaluate("for (const node of document.querySelectorAll('*')) if (node.scrollTop) node.scrollTop = 0")
                        view.wait_for_timeout(800)
                        target = view.locator(clip) if clip else view
                        target.screenshot(path=args.output / filename, type="jpeg", quality=86, animations="disabled")
                        context.close()

                    capture("/", "workspace-app-home.jpg", 860)
                    capture("/example", "workspace-pressure-studio.jpg", 860)
                    capture("/example/frame-analysis", "workspace-frame-analysis.jpg", 1130, step=400)
                    capture("/time-history", "workspace-time-history-setup.jpg", 1420)
                    capture("/example/time-history", "workspace-time-history.jpg", 1290, step=974)
                    capture("/example/gust-history", "workspace-gust-history.jpg", 1000, step=80, clip=".chart-grid")
                finally:
                    browser.close()
        finally:
            server.terminate()


if __name__ == "__main__":
    main()
