"""Compare indexed and full-scan facade lookup on a deterministic synthetic grid."""

import json
from random import Random
from statistics import median
from time import perf_counter

from windforma.pressure_taps import FacadeIndex


def main() -> None:
    width = 100
    tolerance = 1e-5
    faces = [(row * width + col, ((0, 0), (row, row + 1), (col, col + 1)))
             for row in range(width) for col in range(width)]
    random = Random(415)
    points = [(0, random.uniform(0, width), random.uniform(0, width)) for _ in range(600)]
    points.extend((0, edge, edge) for edge in (0, 10, 20, 50, 100))

    def scan():
        return [[face for face, bounds in faces
                 if all(low - tolerance <= value <= high + tolerance
                        for value, (low, high) in zip(point, bounds, strict=True))]
                for point in points]

    def indexed():
        index = FacadeIndex(faces, tolerance)
        return [index.containing(point) for point in points]

    elapsed = {"scan": [], "indexed": []}
    for _ in range(3):
        start = perf_counter()
        expected = scan()
        elapsed["scan"].append(perf_counter() - start)
        start = perf_counter()
        actual = indexed()
        elapsed["indexed"].append(perf_counter() - start)
        assert actual == expected
    scan_seconds, index_seconds = (median(elapsed[key]) for key in ("scan", "indexed"))
    print(json.dumps({"surface_faces": len(faces), "tap_points": len(points), "repetitions": 3,
                      "full_scan_median_s": scan_seconds, "indexed_median_s": index_seconds,
                      "speedup": scan_seconds / index_seconds}, indent=2))


if __name__ == "__main__":
    main()
