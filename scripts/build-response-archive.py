"""Export the verified tower response and the exact pressure inputs needed to replay it."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from windforma.building_response import response_csv
from windforma.workspace_example import TOWER


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    raw = (TOWER / "building-response.json").read_bytes()
    report = json.loads(raw)
    if not report["verified"]:
        raise ValueError("The saved tower response did not pass verification")
    files = {"building-response.json": raw, "response-history.csv": response_csv(report).encode()}
    inputs = {"source_summary": "stl-summary.json", "pressure_vtp": "building.vtp", "pressure_table": "building_pressure.csv",
              "structural_csv": "story-loads.csv", "schedule_csv": "trapezoid-stories.csv", "model": "response-model.json",
              "case_inputs": "inputs.json"}
    for key, name in inputs.items():
        files[name] = (TOWER / name).read_bytes()
        if sha256(files[name]).hexdigest() != report["sha256"][key]:
            raise ValueError(f"{name} differs from the verified response")
    for name in ("LICENSE", "NOTICE", "LICENSES/MIT-legacy.txt"):
        files[name] = (repo / name).read_bytes()
    files["README.md"] = ("""# Tower response verification

Open response-history.csv in a spreadsheet to view signed displacement (m) and attachment-to-attachment drift ratios.
The source is one steady 45-degree pressure field. The model prescribes a simultaneous ramp and hold.
The four floor masses and flexural rigidities are illustrative engineering inputs.

With Windforma 0.8.0 and its structural extra installed, run the following from this directory.

```sh
windforma verify-building-response --case . --loads story-loads.csv --schedule trapezoid-stories.csv --model response-model.json
```

[Methods and interpretation](https://github.com/concrete-sangminlee/windforma/blob/v0.8.0/docs/building-response.md)
""").encode()
    with ZipFile(args.output, "x") as archive:
        for name, data in sorted(files.items()):
            member = ZipInfo("tower-response-v1/" + name)
            member.compress_type = ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)


if __name__ == "__main__":
    main()
