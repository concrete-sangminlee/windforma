"""Resolve an audited pressure force and moment onto their central axis."""

from math import fsum, hypot, isfinite

from .stl_pressure import cross


def pressure_axis(force: tuple, moment: tuple, reference_force_n: float) -> tuple | None:
    if len(force) != 3 or len(moment) != 3 or not all(isfinite(v) for v in (*force, *moment, reference_force_n)):
        raise ValueError("The pressure resultant requires finite XYZ force and moment components.")
    if reference_force_n <= 0:
        raise ValueError("The reference force must be positive.")
    magnitude = hypot(*force)
    if magnitude <= 1e-10 * reference_force_n:
        return None
    direction = tuple(value / magnitude for value in force)
    closest = tuple(value / magnitude for value in cross(direction, moment))
    torque = fsum(a * b for a, b in zip(direction, moment, strict=True))
    return closest, torque
