"""Build the downloadable, self-contained viewer from the packaged tower case."""

import argparse
from pathlib import Path

from windforma.workspace import STATUS_LABELS, case_status, read_report
from windforma.workspace_example import TOWER
from windforma.workspace_offline import pressure_report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="destination HTML file")
    args = parser.parse_args()
    report = read_report(TOWER / "stl-summary.json")
    page = pressure_report(TOWER, report, STATUS_LABELS[case_status(report)])
    args.output.write_text(page, encoding="utf-8", newline="\n")
