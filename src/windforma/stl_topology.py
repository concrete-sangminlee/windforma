"""Check exact shared-edge topology, orientation, and solid volume of STL shells."""

from collections import Counter, defaultdict
from hashlib import sha256
from math import fsum, isfinite
from pathlib import Path

from .stl import Triangle, decode_stl, triangle_area


def component_from(start: int, neighbors: list[set], allowed: set[int]) -> set[int]:
    component = {start}
    pending = [start]
    while pending:
        node = pending.pop()
        unseen = (neighbors[node] & allowed) - component
        pending.extend(unseen)
        component.update(unseen)
    return component


def signed_volume(triangles: list[Triangle], faces: set[int]) -> float:
    origin = triangles[min(faces)][0]
    terms = []
    for index in sorted(faces):
        a, b, c = (tuple(value - reference for value, reference in zip(point, origin, strict=True))
                   for point in triangles[index])
        terms.append(a[0] * (b[1]*c[2] - b[2]*c[1]) -
                     a[1] * (b[0]*c[2] - b[2]*c[0]) +
                     a[2] * (b[0]*c[1] - b[1]*c[0]))
    return fsum(terms) / 6


def shell_topology(triangles: list[Triangle], scale: float) -> dict:
    edges = defaultdict(list)
    at_vertex = defaultdict(set)
    copies = Counter()
    degenerate = 0
    active = set()
    for i, triangle in enumerate(triangles):
        if triangle_area(triangle) == 0:
            degenerate += 1
            continue
        active.add(i)
        copies[tuple(sorted(triangle))] += 1
        for vertex in triangle:
            at_vertex[vertex].add(i)
        a, b, c = triangle
        for start, end in ((a, b), (b, c), (c, a)):
            edge = tuple(sorted((start, end)))
            edges[edge].append((i, start == edge[0]))

    adjacency = [set() for _ in triangles]
    open_edges = nonmanifold_edges = reversed_edges = 0
    boundary_vertices = set()
    for edge, entries in edges.items():
        first, direction = entries[0]
        if len(entries) != 2:
            open_edges += len(entries) == 1
            nonmanifold_edges += len(entries) > 2
            boundary_vertices.update(edge)
        elif entries[1][1] == direction:
            reversed_edges += 1
        for other, _ in entries[1:]:
            adjacency[first].add(other)
            adjacency[other].add(first)

    pinched_vertices = sum(
        len(component_from(min(faces), adjacency, faces)) != len(faces)
        for point, faces in at_vertex.items() if point not in boundary_vertices
    )
    duplicate_faces = sum(count - 1 for count in copies.values())
    closed = bool(active) and not any((
        degenerate, duplicate_faces, open_edges, nonmanifold_edges, reversed_edges, pinched_vertices,
    ))
    components = []
    remaining = active.copy()
    for index in sorted(active):
        if index not in remaining:
            continue
        component = component_from(index, adjacency, active)
        remaining.difference_update(component)
        volume = signed_volume(triangles, component) * scale**3 if closed else None
        if volume is not None and not isfinite(volume):
            raise ValueError("scaled STL volume is outside the numeric range")
        components.append({"triangles": len(component), "signed_volume_m3": volume})
    return {
        "exact_shared_vertices": len(at_vertex),
        "open_edges": open_edges, "nonmanifold_edges": nonmanifold_edges,
        "same_direction_shared_edges": reversed_edges, "pinched_vertices": pinched_vertices,
        "duplicate_faces": duplicate_faces, "degenerate_faces": degenerate,
        "closed_and_consistently_oriented": closed,
        "outward_nonzero_shells": closed and all(part["signed_volume_m3"] > 0 for part in components),
        "components": components,
    }


def check_stl_data(data: bytes, scale_to_metres: float) -> dict:
    if not isfinite(scale_to_metres) or scale_to_metres <= 0:
        raise ValueError("STL unit scale must be finite and positive")
    _, triangles = decode_stl(data)
    return {"source_sha256": sha256(data).hexdigest(), "scale_to_metres": scale_to_metres,
            **shell_topology(triangles, scale_to_metres)}


def check_stl(path: Path, scale_to_metres: float) -> dict:
    return check_stl_data(path.read_bytes(), scale_to_metres)
