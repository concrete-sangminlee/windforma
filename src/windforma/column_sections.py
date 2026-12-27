"""Strength of rectangular tied concrete columns under axial force and bending in two directions, by KDS 14 20 20."""

from math import isfinite, pi

from . import rc_sections


STEEL_RATIO = (0.01, 0.08)
SPLICE_RATIO = 0.04
BARS_RANGE = (2, 12)
AXIAL_SHARE = 0.80
AXIS_STEPS, ANGLE_STEPS, RATIO_STEPS = 240, 37, 15
AXIS_SPAN = (0.004, 0.996)
BISECTIONS = 48
START_BISECTIONS = 9
NEWTON_STEPS = 8
NEWTON_STEP = 1e-7
NEWTON_TOLERANCE = 1e-13
SHARE_EDGE = 1e-9
SOLVER_STEPS = 80
SOLVER_TOLERANCE = 1e-12
MOMENT_FLOOR_RELATIVE = 1e-9


def read_bars(value) -> int:
    low, high = BARS_RANGE
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Give the number of column bars along each face as a whole number from {low} to {high}, corner bars "
                         "included")
    return value


class Section:
    def __init__(self, width: float, depth: float, bar_centre: float, bars: int, concrete: float, rebar: float, nominal: bool = False,
                 most_ratio: float = STEEL_RATIO[1]):
        import numpy as np

        if not 0 < bar_centre < min(width, depth) / 2 or not all(map(isfinite, (width, depth))):
            raise ValueError(f"The distance from the face to the bar centre must be above 0 and below half the smaller column "
                             f"width, {min(width, depth) / 2:g} mm")
        self.width, self.depth, self.bar_centre, self.bars = width, depth, bar_centre, bars
        self.concrete, self.rebar, self.nominal, self.ratios = concrete, rebar, nominal, (STEEL_RATIO[0], most_ratio)
        self.block, self.limits = rc_sections.stress_block(concrete), rc_sections.strain_limits(rebar)
        self.gross = width * depth
        steps = np.linspace(-1.0, 1.0, bars)
        points = [(x, y) for x in steps for y in steps if abs(x) == 1.0 or abs(y) == 1.0]
        self.places = np.array(points) * (width / 2 - bar_centre, depth / 2 - bar_centre)
        self.count = len(points)
        self.stress = self.block["eta"] * 0.85 * concrete

    def compressed(self, angle, reach):
        import numpy as np

        cos, sin = np.maximum(np.cos(angle), 1e-15), np.maximum(np.sin(angle), 1e-15)
        full = np.clip((reach - self.width * cos) / sin, 0.0, self.depth)
        end = np.clip(reach / sin, 0.0, self.depth)
        first = np.clip((reach - full * sin) / cos, 0.0, self.width)
        last = np.clip((reach - end * sin) / cos, 0.0, self.width)
        rise = end - full
        area = self.width * full + (first + last) / 2 * rise
        across = self.width**2 / 2 * full + (first**2 + first * last + last**2) / 6 * rise
        along = self.width * full**2 / 2 + rise * (first * (2 * full + end) + last * (full + 2 * end)) / 6
        return area, self.width / 2 * area - across, self.depth / 2 * area - along

    def state(self, angle, axis):
        import numpy as np

        angle, axis = np.broadcast_arrays(np.asarray(angle, dtype=float), np.asarray(axis, dtype=float))
        cos, sin = np.cos(angle), np.sin(angle)
        corner = self.width / 2 * cos + self.depth / 2 * sin
        area, first_x, first_y = self.compressed(angle, self.block["beta_1"] * axis)
        below = corner[..., None] - self.places[:, 0] * cos[..., None] - self.places[:, 1] * sin[..., None]
        strain = self.block["ultimate_strain"] * (axis[..., None] - below) / axis[..., None]
        stress = np.clip(strain * rc_sections.STEEL_MODULUS_MPA, -self.rebar, self.rebar)
        stress = np.where(stress > 0, np.maximum(stress - self.stress, 0.0), stress) / self.count
        tension = -strain.min(axis=-1)
        low, high = self.limits["compression_controlled"], self.limits["tension_controlled"]
        share = np.clip((tension - low) / (high - low), 0.0, 1.0)
        factor = rc_sections.PHI_COMPRESSION + (rc_sections.PHI_TENSION - rc_sections.PHI_COMPRESSION) * share
        if self.nominal:
            factor = np.ones_like(factor)
        concrete = [self.stress * value for value in (area, first_x, first_y)]
        steel = [stress.sum(axis=-1), (stress * self.places[:, 0]).sum(axis=-1), (stress * self.places[:, 1]).sum(axis=-1)]
        return concrete, steel, factor, tension

    def forces(self, angle, axis, steel):
        concrete, unit, factor, _ = self.state(angle, axis)
        return tuple(factor * (part + steel * share) for part, share in zip(concrete, unit, strict=True))

    def axial_limit(self, steel):
        return AXIAL_SHARE * rc_sections.PHI_COMPRESSION * (0.85 * self.concrete * (self.gross - steel) + self.rebar * steel)

    def least_steel(self, axial):
        import numpy as np

        squash = (axial / (AXIAL_SHARE * rc_sections.PHI_COMPRESSION) - 0.85 * self.concrete * self.gross) / (
            self.rebar - 0.85 * self.concrete)
        return np.maximum(squash, -axial / (rc_sections.PHI_TENSION * self.rebar))

    def deepest(self, angle):
        import numpy as np

        return self.width * np.cos(angle) + self.depth * np.sin(angle)

    def axis_share(self, axial, angle, steel, steps):
        import numpy as np

        size = self.deepest(angle)
        low, high = np.full(np.shape(axial), SHARE_EDGE), np.full(np.shape(axial), 1.0 - SHARE_EDGE)
        for _ in range(steps):
            middle = (low + high) / 2
            above = self.forces(angle, size * middle / (1 - middle), steel)[0] > axial
            low, high = np.where(above, low, middle), np.where(above, middle, high)
        return (low + high) / 2

    def bisected(self, axial, direction, steel, steps):
        import numpy as np

        low, high = np.zeros(np.shape(axial)), np.full(np.shape(axial), pi / 2)
        for _ in range(steps):
            angle = (low + high) / 2
            share = self.axis_share(axial, angle, steel, steps)
            _, across, along = self.forces(angle, self.deepest(angle) * share / (1 - share), steel)
            above = np.arctan2(along, across) > direction
            low, high = np.where(above, low, angle), np.where(above, angle, high)
        angle = np.where(direction <= 0, 0.0, np.where(direction >= pi / 2, pi / 2, (low + high) / 2))
        return angle, self.axis_share(axial, angle, steel, steps)

    def moment_strength(self, axial, direction, steel):
        import numpy as np

        axial, direction, steel = (np.array(value, dtype=float) for value in np.broadcast_arrays(axial, direction, steel))
        edge = (direction <= 0) | (direction >= pi / 2)
        force, size = self.gross * self.concrete, self.gross * self.concrete * max(self.width, self.depth)

        def residual(angle, share):
            level, across, along = self.forces(angle, self.deepest(angle) * share / (1 - share), steel)
            return (level - axial) / force, (along * np.cos(direction) - across * np.sin(direction)) / size

        angle, share = self.bisected(axial, direction, steel, START_BISECTIONS)
        first, second = residual(angle, share)
        for _ in range(NEWTON_STEPS):
            turned, moved = residual(angle + NEWTON_STEP, share), residual(angle, share + NEWTON_STEP)
            a, c = ((value - base) / NEWTON_STEP for value, base in zip(turned, (first, second), strict=True))
            b, d = ((value - base) / NEWTON_STEP for value, base in zip(moved, (first, second), strict=True))
            a, c, second = np.where(edge, 0.0, a), np.where(edge, 1.0, c), np.where(edge, 0.0, second)
            d = np.where(edge, 0.0, d)
            scale = a * d - b * c
            scale = np.where(scale == 0, 1.0, scale)
            angle = np.where(edge, angle, np.clip(angle - (first * d - b * second) / scale, 0.0, pi / 2))
            share = np.clip(share - (a * second - c * first) / scale, SHARE_EDGE, 1.0 - SHARE_EDGE)
            first, second = residual(angle, share)
        missed = np.maximum(np.abs(first), np.where(edge, 0.0, np.abs(second))) > NEWTON_TOLERANCE
        if missed.any():
            angle[missed], share[missed] = self.bisected(axial[missed], direction[missed], steel[missed], BISECTIONS)
        axis = self.deepest(angle) * share / (1 - share)
        _, across, along = self.forces(angle, axis, steel)
        return np.hypot(across, along), angle, axis

    def contours(self, steel):
        import numpy as np

        angles = np.linspace(0.0, pi / 2, ANGLE_STEPS)
        steps = np.linspace(*AXIS_SPAN, AXIS_STEPS)
        axis = self.deepest(angles)[:, None] * steps / (1 - steps)
        axial, across, along = self.forces(angles[:, None], axis, steel)
        return np.maximum.accumulate(axial, axis=1), across, along

    def quick_strength(self, contour, axial, direction):
        import numpy as np

        levels, across, along = contour
        x = np.array([np.interp(axial, level, values) for level, values in zip(levels, across, strict=True)])
        y = np.array([np.interp(axial, level, values) for level, values in zip(levels, along, strict=True)])
        x[-1], y[0] = 0.0, 0.0
        cross = x * np.sin(direction) - y * np.cos(direction)
        index = np.clip((cross > 0).sum(axis=0) - 1, 0, len(levels) - 2)
        pick = np.arange(len(axial))
        first, second = cross[index, pick], cross[index + 1, pick]
        share = np.where(first > second, first / np.where(first > second, first - second, 1.0), 0.0).clip(0.0, 1.0)
        return np.hypot(x[index, pick] + share * (x[index + 1, pick] - x[index, pick]),
                        y[index, pick] + share * (y[index + 1, pick] - y[index, pick]))

    def quick_rank(self, axial, moment, direction):
        import numpy as np

        ratios = np.linspace(*self.ratios, RATIO_STEPS)
        bound = self.least_steel(axial) / self.gross
        use = []
        for ratio in ratios:
            steel = ratio * self.gross
            strength = np.maximum(self.quick_strength(self.contours(steel), axial, direction), 1e-6 * self.gross)
            share = np.maximum(moment / strength, axial / self.axial_limit(steel))
            use.append(np.where(bound > ratio, np.maximum(share, 1.0 + (bound - ratio)), share))
        use = np.array(use)
        needed = np.full(len(axial), 1.0 + use[-1])
        for index in range(RATIO_STEPS - 1, 0, -1):
            above, below = use[index - 1], use[index]
            share = np.where(above > below, (above - 1.0) / np.where(above > below, above - below, 1.0), 1.0).clip(0.0, 1.0)
            crossing = ratios[index - 1] + share * (ratios[index] - ratios[index - 1])
            needed = np.where(below <= 1.0, crossing, needed)
        return np.where(use[0] <= 1.0, use[0] - 1.0, np.maximum(needed, bound))

    def required_steel(self, axial, moment, direction):
        import numpy as np

        axial, moment, direction = (np.asarray(value, dtype=float) for value in (axial, moment, direction))
        least, most = (ratio * self.gross for ratio in self.ratios)
        bound = self.least_steel(axial)
        low = np.maximum(bound, least)
        feasible = low < most
        low = np.where(feasible, low, most)
        floor = MOMENT_FLOOR_RELATIVE * self.gross * max(self.width, self.depth)

        def margin(steel):
            strength = self.moment_strength(axial, direction, steel)[0]
            return np.where(moment <= floor, 1.0, strength / np.maximum(moment, floor) - 1.0)

        high = np.full(len(axial), most)
        below, above = margin(low), margin(high)
        settled = below >= 0
        adequate = feasible & (settled | (above >= 0))
        solving = adequate & ~settled
        steel = np.where(settled, low, high)
        for _ in range(SOLVER_STEPS):
            if not solving.any():
                break
            trial = np.where(solving, high - above * (high - low) / np.where(above > below, above - below, 1.0), high)
            value = margin(trial)
            up = value >= 0
            below, above = (np.where(up, np.where(solving, below / 2, below), value), np.where(up, value, above / 2))
            low, high = np.where(up, low, trial), np.where(up, trial, high)
            steel = np.where(solving, trial, steel)
            solving = solving & (np.abs(value) > SOLVER_TOLERANCE) & (high - low > SOLVER_TOLERANCE * most)
        return {"adequate": adequate, "steel": steel, "minimum": settled & (bound <= least), "axial": settled & (bound > least)}


def clipped(corners, normal, offset):
    result = []
    for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]):
        first, second = x0 * normal[0] + y0 * normal[1] - offset, x1 * normal[0] + y1 * normal[1] - offset
        if first >= 0:
            result.append((x0, y0))
        if (first >= 0) != (second >= 0):
            share = first / (first - second)
            result.append((x0 + share * (x1 - x0), y0 + share * (y1 - y0)))
    return result


def polygon_strength(section: Section, angle: float, axis: float, steel: float):
    from math import cos, sin

    normal = (cos(angle), sin(angle))
    half_x, half_y = section.width / 2, section.depth / 2
    corner = half_x * normal[0] + half_y * normal[1]
    shape = clipped([(half_x, half_y), (-half_x, half_y), (-half_x, -half_y), (half_x, -half_y)], normal,
                    corner - section.block["beta_1"] * axis)
    pieces = [(x0 * y1 - x1 * y0, x0 + x1, y0 + y1) for (x0, y0), (x1, y1) in zip(shape, shape[1:] + shape[:1])]
    totals = [section.stress * value for value in (sum(cross for cross, _, _ in pieces) / 2,
                                                   sum(cross * x for cross, x, _ in pieces) / 6,
                                                   sum(cross * y for cross, _, y in pieces) / 6)]
    largest = 0.0
    for x, y in section.places.tolist():
        strain = section.block["ultimate_strain"] * (1 - (corner - x * normal[0] - y * normal[1]) / axis)
        stress = max(-section.rebar, min(section.rebar, strain * rc_sections.STEEL_MODULUS_MPA))
        force = (max(stress - section.stress, 0.0) if stress > 0 else stress) * steel / section.count
        largest = max(largest, -strain)
        totals = [totals[0] + force, totals[1] + force * x, totals[2] + force * y]
    factor = 1.0 if section.nominal else rc_sections.reduction_factor(largest, section.limits)
    return tuple(factor * value for value in totals)
