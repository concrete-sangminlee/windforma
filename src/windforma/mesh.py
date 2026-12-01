"""A conformal, multi-block mesh for a rectangular building on level ground."""

from itertools import product
from math import exp, expm1, isfinite, log

from .config import Domain, Job


FACADE_NORMALS = {
    "east": (1, 0, 0), "west": (-1, 0, 0),
    "north": (0, 1, 0), "south": (0, -1, 0), "roof": (0, 0, 1),
}
FACADES = tuple(FACADE_NORMALS)
OBSTACLE = (1, 1, 0)
# (neighbour offset, outward-facing vertex order, building face opposite it)
FACES = (
    ((-1, 0, 0), (0, 4, 7, 3), "east"),
    ((1, 0, 0), (1, 2, 6, 5), "west"),
    ((0, -1, 0), (0, 1, 5, 4), "north"),
    ((0, 1, 0), (3, 7, 6, 2), "south"),
    ((0, 0, -1), (0, 3, 2, 1), ""),
    ((0, 0, 1), (4, 5, 6, 7), ""),
)


def foam_vector(values) -> str:
    return "(" + " ".join(format(value, ".12g") for value in values) + ")"


def horizontal_axis(
    size: float, height: float, component: float, resolution: int,
    first_wall_cell: float | None = None, domain: Domain = Domain(),
):
    if component == 0:
        before = after = domain.lateral_h
    elif component > 0:
        before, after = domain.upstream_h, domain.downstream_h
    else:
        before, after = domain.downstream_h, domain.upstream_h
    bounds = (-size / 2 - before * height, -size / 2, size / 2, size / 2 + after * height)
    cells = (
        max(6, round(before * resolution / 3)),
        max(2, round(size / height * resolution)),
        max(6, round(after * resolution / 3)),
    )
    grading = (0.2, 1, 5)
    if first_wall_cell is not None:
        setting = "solver.facade_first_cell_m"
        lower = grading_for_first_cell(before * height, cells[0], first_wall_cell, setting)
        upper = grading_for_first_cell(after * height, cells[2], first_wall_cell, setting)
        reversed_lower = 1 / lower
        if not isfinite(reversed_lower):
            raise ValueError(f"{setting} is too large for geometric grading")
        grading = (reversed_lower, 1, upper)
    return bounds, cells, grading


def grading_for_first_cell(length: float, cells: int, first: float, setting: str) -> float:
    """Return OpenFOAM's end/start cell expansion for geometric grading."""
    target = length / first
    if target <= 1 or not isfinite(target):
        raise ValueError(f"{setting} must be smaller than its {length:g} m mesh block")
    if target == cells:
        return 1.0
    end = log(target) / (cells - 1)
    low, high = -max(64.0, end), end
    # Solve 1 + r + ... + r**(cells-1) = length / first in log-r space.
    for _ in range(96):
        midpoint = (low + high) / 2
        if midpoint == 0:
            total = cells
        elif cells * midpoint >= 709:
            total = float("inf")
        else:
            total = expm1(cells * midpoint) / expm1(midpoint)
        if total < target:
            low = midpoint
        else:
            high = midpoint
    expansion = exp((low + high) / 2 * (cells - 1))
    if expansion == 0:
        raise ValueError(f"{setting} is too large for geometric grading")
    return expansion


def outer_patch(offset, direction) -> str:
    if offset[2]:
        return "top" if offset[2] > 0 else "ground"
    projection = sum(a * b for a, b in zip(offset[:2], direction))
    if projection < 0:
        return "inlet"
    if projection > 0:
        return "outlet"
    return "sides"


def vertex(i, j, k) -> int:
    return i + 4 * j + 16 * k


def block_mesh(job: Job, *, obstacle: bool = True) -> tuple[str, dict[str, str], int]:
    b, s = job.building, job.solver
    direction = job.wind.direction
    xs, nx, gx = horizontal_axis(
        b.width_m, b.height_m, direction[0], s.cells_per_height, s.facade_first_cell_m, job.domain,
    )
    ys, ny, gy = horizontal_axis(
        b.depth_m, b.height_m, direction[1], s.cells_per_height, s.facade_first_cell_m, job.domain,
    )
    above_roof = job.domain.above_roof_h
    zs = (0, b.height_m, (1 + above_roof) * b.height_m)
    nz = (max(2, s.cells_per_height), max(6, round(above_roof * s.cells_per_height / 3)))
    gz = (
        1 if s.ground_first_cell_m is None else grading_for_first_cell(
            b.height_m, nz[0], s.ground_first_cell_m, "solver.ground_first_cell_m"
        ),
        5 if s.roof_first_cell_m is None else grading_for_first_cell(
            above_roof * b.height_m, nz[1], s.roof_first_cell_m, "solver.roof_first_cell_m"
        ),
    )
    vertices = [foam_vector((x, y, z)) for z, y, x in product(zs, ys, xs)]
    blocks = []
    faces_by_patch: dict[str, list[str]] = {}
    cell_count = 0
    for i, j, k in product(range(3), range(3), range(2)):
        if obstacle and (i, j, k) == OBSTACLE:
            continue
        indices = (
            vertex(i, j, k), vertex(i + 1, j, k), vertex(i + 1, j + 1, k), vertex(i, j + 1, k),
            vertex(i, j, k + 1), vertex(i + 1, j, k + 1), vertex(i + 1, j + 1, k + 1),
            vertex(i, j + 1, k + 1),
        )
        blocks.append(
            f"hex {foam_vector(indices)} {foam_vector((nx[i], ny[j], nz[k]))}"
            f" simpleGrading {foam_vector((gx[i], gy[j], gz[k]))}"
        )
        cell_count += nx[i] * ny[j] * nz[k]
        for (di, dj, dk), face, facade in FACES:
            ni, nj, nk = neighbour = (i + di, j + dj, k + dk)
            if obstacle and neighbour == OBSTACLE:
                patch = facade or "roof"
            elif not (0 <= ni < 3 and 0 <= nj < 3 and 0 <= nk < 2):
                patch = outer_patch((di, dj, dk), direction)
            else:
                continue
            faces_by_patch.setdefault(patch, []).append(foam_vector(indices[n] for n in face))

    patch_types = {
        "inlet": "patch", "outlet": "patch", "ground": "wall",
        "top": "symmetry", "sides": "symmetry",
        **dict.fromkeys(FACADES, "wall"),
    }
    patch_types = {name: kind for name, kind in patch_types.items() if name in faces_by_patch}
    boundary = [
        f"{name}\n{{\n    type {kind};\n    faces (\n        "
        + "\n        ".join(faces_by_patch[name]) + "\n    );\n}"
        for name, kind in patch_types.items()
    ]
    mesh = (
        "scale 1;\nvertices\n(\n" + "\n".join(vertices) + "\n);\n"
        "blocks\n(\n" + "\n".join(blocks) + "\n);\n"
        "boundary\n(\n" + "\n".join(boundary) + "\n);\n"
    )
    return mesh, patch_types, cell_count
