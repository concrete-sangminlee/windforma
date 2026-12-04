"""Compare one fresh OpenFOAM holdout with the packaged reference face data."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path

from windforma.case import prepare_case
from windforma.pressure_benchmark import DATA, case_job, native_receipt, read_split
from windforma.results import summarize
from windforma.runner import run_openfoam


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new case directory")
    parser.add_argument("--case-id", default="d-225")
    parser.add_argument("--foam-launcher", required=True)
    args = parser.parse_args()
    spec = read_split()
    case = next((c for c in spec["cases"] if c["id"] == args.case_id and c["split"] == "test"), None)
    if not case:
        parser.error("Choose a held-out case ID")
    folder = args.directory.resolve()
    job = case_job(spec, case)
    count = prepare_case(job, folder)
    run_openfoam(folder, job.solver.ranks, args.foam_launcher)
    report = summarize(job, folder, count)
    receipt = native_receipt(DATA)["cases"][case["id"]]
    if report["quality"]["status"] != receipt["screening_status"] or report["mesh_cells"] != receipt["cells"]:
        raise ValueError("Native mesh or screening result differs")
    reference = DATA / "faces" / (case["id"] + ".csv")
    if sha256(reference.read_bytes()).hexdigest() != receipt["faces_sha256"]:
        raise ValueError("Reference face table differs from the native receipt")
    with reference.open(newline="") as first, (folder / "facade_pressure.csv").open(newline="") as second:
        rows = zip(csv.DictReader(first), csv.DictReader(second), strict=True)
        max_error = 0.0
        for expected, actual in rows:
            if any(expected[k] != actual[k] for k in ("facade", "face_index")):
                raise ValueError("Native face identification differs")
            if any(abs(float(expected[k]) - float(actual[k])) > 1e-6 for k in ("x_m", "y_m", "z_m", "area_m2")):
                raise ValueError("Native face geometry differs")
            max_error = max(max_error, abs(float(expected["cp"]) - float(actual["cp"])))
    print(f'{case["id"]} maximum absolute face Cp difference {max_error:.8g}')
    if max_error > 1e-3:
        raise ValueError("Native face pressure differs beyond 0.001 Cp")


if __name__ == "__main__":
    main()
