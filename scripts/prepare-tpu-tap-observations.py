"""Convert the pinned, published T114_4 tap means to the Windforma CSV layout."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import sys


TAP_SHA256 = "dd5586502e10254bd7f24917b685f6171d3de6cc11e2c9aa3fcbd928f30df4ef"
FACADES = {"Windward": "west", "R-Sideward": "south", "Leeward": "east", "L-Sideward": "north"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pinned tap_locations_3D.csv from the published comparison")
    args = parser.parse_args()
    raw = args.source.read_bytes()
    if sha256(raw).hexdigest() != TAP_SHA256:
        parser.error("source CSV does not match the published T114_4 fingerprint")
    observations = list(csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline="")))
    if len(observations) != 400:
        parser.error("expected 400 pressure taps")
    writer = csv.writer(sys.stdout)
    writer.writerow(("id", "facade", "x_m", "y_m", "z_m", "observed_cp"))
    writer.writerows((row["tap"], FACADES[row["face"]], row["x"], row["y"], row["z"], row["Cp_mean"])
                     for row in observations)


if __name__ == "__main__":
    main()
