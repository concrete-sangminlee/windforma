"""Read retained wall layer cell counts from snappyHexMesh diagnostics."""

import re


def layer_cell_counts(log: str) -> tuple[int, int]:
    before = re.findall(r"^Snapped mesh\s*:\s*cells:(\d+)\b", log, re.MULTILINE)
    after = re.findall(r"^Layer mesh\s*:\s*cells:(\d+)\b", log, re.MULTILINE)
    if len(before) != 1 or len(after) != 1 or not 0 < int(before[0]) <= int(after[0]):
        raise ValueError("snappyHexMesh did not report valid wall layer cell totals")
    return int(before[0]), int(after[0])
