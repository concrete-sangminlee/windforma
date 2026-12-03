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
                browser = playwright.chromium.launch(executable_path=args.chromium, headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 1100})
                    page.goto(f"{url}/case?{urlencode({'name': args.case})}")
                    page.get_by_role("heading", name=args.case, exact=True).wait_for()
                    page.get_by_text(re.compile(r"^Wind from \d+(?:\.\d+)?° · Orange arrow")).wait_for()
                    page.get_by_role("checkbox", name="Surface Cp samples").check()
                    page.get_by_text(re.compile(r"^Cp .* face centres")).wait_for()
                    page.evaluate("window.scrollTo(0, 0)")
                    page.screenshot(path=args.output / "workspace-results.jpg", quality=94, animations="disabled")

                    if args.story_schedule:
                        page.get_by_role("link", name="Story loads").click()
                        page.get_by_label("Story intervals and structural nodes CSV").set_input_files(args.story_schedule)
                        page.get_by_role("button", name="Calculate story loads").click()
                        page.get_by_text("Force and moment conservation verified", exact=True).wait_for()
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
                    page.locator(".tower-scene img").evaluate("image => image.decode()")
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
                        geometry.screenshot(path=args.output / filename, quality=93, animations="disabled")
                finally:
                    browser.close()
        finally:
            server.terminate()


if __name__ == "__main__":
    main()
