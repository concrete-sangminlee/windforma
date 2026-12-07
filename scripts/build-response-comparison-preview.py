"""Build the offline worked comparison from the shipped 45-degree pressure case."""

import argparse
import json
from pathlib import Path

from windforma.building_response import verify_response
from windforma.comparison_report import comparison_report
from windforma.drift_check import with_drift_check
from windforma.response_comparison import read_comparison
from windforma.workspace_example import TOWER


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    model = json.loads((TOWER / "response-model.json").read_bytes())
    model["inertia_about_x_m4"] *= 1.25
    candidate = verify_response(TOWER, (TOWER / "story-loads.csv").read_bytes(), (TOWER / "trapezoid-stories.csv").read_bytes(),
                                (json.dumps(model, indent=2) + "\n").encode())
    raw = (TOWER / "building-response.json").read_bytes(), (json.dumps(candidate, indent=2, allow_nan=False) + "\n").encode()
    result, records = read_comparison(*raw)
    if not result["comparable"]:
        raise ValueError(f'Example requires review: {result["differences"]} {result["unverified"]}')
    result = with_drift_check(result, 0.04)
    args.output.write_bytes(comparison_report(result, records, raw, {}).encode("utf-8"))


if __name__ == "__main__":
    main()
