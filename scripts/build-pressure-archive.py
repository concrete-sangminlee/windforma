"""Pack the installed benchmark data, license and field guide for standalone download."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from windforma.pressure_benchmark import DATA, evaluate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    evaluate()
    with ZipFile(args.output, "x") as archive:
        for path in sorted(DATA.rglob("*")):
            if path.is_file():
                member = ZipInfo("pressure-v1/" + path.relative_to(DATA).as_posix())
                member.compress_type = ZIP_DEFLATED
                member.external_attr = 0o100644 << 16
                archive.writestr(member, path.read_bytes())


if __name__ == "__main__":
    main()
