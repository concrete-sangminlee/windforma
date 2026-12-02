"""Validate and interpolate height-based boundary profiles."""

from bisect import bisect_right
from math import isfinite


HeightTable = tuple[tuple[float, float], ...]


def read_height_table(value: object, field: str) -> HeightTable:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError(f"{field} must contain at least two height/value pairs")
    rows = []
    for row in value:
        if (not isinstance(row, (list, tuple)) or len(row) != 2
                or any(type(item) not in (float, int) or not isfinite(item) or item < 0 for item in row)):
            raise ValueError(f"{field} must contain finite nonnegative height/value pairs")
        height, sample = row
        if rows and height <= rows[-1][0]:
            raise ValueError(f"{field} heights must be strictly increasing")
        rows.append((height, sample))
    return tuple(rows)


def interpolate(table: HeightTable, height: float) -> float:
    index = bisect_right(table, height, key=lambda row: row[0])
    if index == 0:
        return table[0][1]
    if index == len(table):
        return table[-1][1]
    bottom, low = table[index - 1]
    top, high = table[index]
    fraction = (height - bottom) / (top - bottom)
    return (1 - fraction) * low + fraction * high
