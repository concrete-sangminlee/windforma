"""Integrate native wall pressures independently over the structural story intervals."""

import csv
from bisect import bisect_right
from math import isclose
from pathlib import Path

import numpy as np

from .surface import polydata, surface_field


def triangle_below(vertices, height, centroid):
    a, b, c = vertices
    if height <= a[2]:
        return 0.0, np.zeros(3)
    if height >= c[2]:
        return 1.0, centroid
    if height <= b[2]:
        ab, ac = (height - a[2]) / (b[2] - a[2]), (height - a[2]) / (c[2] - a[2])
        fraction = ab * ac
        return fraction, fraction * (a + (ab * (b - a) + ac * (c - a)) / 3)
    ca, cb = (c[2] - height) / (c[2] - a[2]), (c[2] - height) / (c[2] - b[2])
    cap = ca * cb
    return 1 - cap, centroid - cap * (c + (ca * (a - c) + cb * (b - c)) / 3)


def integrate_story_pressures(surface: Path, table: Path, iteration, density, stories, face_count):
    piece, polygons = polydata(surface, iteration)
    if len(polygons) != face_count:
        raise ValueError("native surface face count differs from the audited patch")
    pressures = surface_field(piece, "p", len(polygons), 1, surface)
    edges = [stories[0].bottom, *(story.top for story in stories)]
    totals = np.zeros((len(stories), 6))
    with table.open(encoding="utf-8", newline="") as stream:
        for index, (face, p, row) in enumerate(zip(polygons, pressures, csv.DictReader(stream), strict=True)):
            points = np.array(face)
            if points[:, 2].min() < edges[0] or points[:, 2].max() > edges[-1]:
                raise ValueError("story intervals must cover the full pressure surface")
            centre = points.mean(axis=0)
            ends = np.roll(points, -1, axis=0)
            vectors = np.cross(points - centre, ends - centre) / 2
            area = vectors.sum(axis=0)
            length = np.linalg.norm(area)
            pressure = p * density
            csv_area = [float(row[f"area_{axis}_m2"]) for axis in "xyz"]
            if (int(row["face_index"]) != index or not np.isfinite(length) or length <= 0
                    or not np.allclose(area, csv_area, rtol=1e-9, atol=1e-10)
                    or not isclose(pressure, float(row["pressure_pa"]), rel_tol=1e-10, abs_tol=1e-10)):
                raise ValueError(f"native pressure surface differs from the audited face table at face {index}")
            normal = area / length
            face_centre = (vectors @ normal) @ ((centre + points + ends) / 3) / length
            if not np.allclose(face_centre, [float(row[f"{axis}_m"]) for axis in "xyz"], rtol=1e-9, atol=1e-10):
                raise ValueError(f"native face position differs from the audited face table at face {index}")
            for first, last, vector in zip(points, ends, vectors, strict=True):
                force = normal * (pressure * (vector @ normal))
                vertices = sorted((centre, first, last), key=lambda point: point[2])
                lo, hi = vertices[0][2], vertices[2][2]
                lower_band = min(len(stories) - 1, bisect_right(edges, lo) - 1)
                centroid = (centre + first + last) / 3
                if hi <= edges[lower_band + 1]:
                    totals[lower_band, :3] += force
                    totals[lower_band, 3:] += np.cross(centroid, force)
                    continue
                fraction, moment_arm = 0.0, np.zeros(3)
                for band in range(lower_band, len(stories)):
                    next_fraction, next_arm = triangle_below(vertices, edges[band + 1], centroid)
                    totals[band, :3] += (next_fraction - fraction) * force
                    totals[band, 3:] += np.cross(next_arm - moment_arm, force)
                    if hi <= edges[band + 1]:
                        break
                    fraction, moment_arm = next_fraction, next_arm
    return totals
