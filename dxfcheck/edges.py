"""The two kinds of edge everything is reduced to: straight lines and circular arcs."""

from __future__ import annotations

import math
from dataclasses import dataclass

TAU = 2 * math.pi
MAX_COORD = 1e8                                    # mm: a drawing that reaches 100 km is damaged
FAR = "Damaged file: some of the coordinates are more than 100 km away."


@dataclass
class Edge:
    """A line, or a circular arc from angle a0 through the signed angle sweep (radians, CCW > 0)."""
    kind: str
    x0: float
    y0: float
    x1: float
    y1: float
    cx: float = 0.0
    cy: float = 0.0
    r: float = 0.0
    a0: float = 0.0
    sweep: float = 0.0
    source: str = ""
    curve: int = 0           # pieces fitted to one SPLINE or ELLIPSE share a number; 0 = drawn as it is

    @property
    def length(self) -> float:
        if self.kind == "line":
            return math.hypot(self.x1 - self.x0, self.y1 - self.y0)
        return self.r * abs(self.sweep)


def line(x0, y0, x1, y1, source="LINE") -> Edge:
    return Edge("line", x0, y0, x1, y1, source=source)


def arc(cx, cy, r, a0, sweep, source="ARC") -> Edge:
    """Arc by centre, radius, start angle and signed sweep, all in radians."""
    a1 = a0 + sweep
    return Edge("arc", cx + r * math.cos(a0), cy + r * math.sin(a0), cx + r * math.cos(a1), cy + r * math.sin(a1),
                cx, cy, r, a0, sweep, source)


def bulge_edge(x0, y0, x1, y1, bulge, source) -> Edge:
    """A polyline segment: straight for bulge 0, otherwise an arc with sweep 4·atan(bulge)."""
    if bulge == 0:
        return line(x0, y0, x1, y1, source)
    sweep = 4 * math.atan(bulge)
    dx, dy = x1 - x0, y1 - y0
    c = math.hypot(dx, dy)
    if c == 0:
        return line(x0, y0, x1, y1, source)
    h = 0.5 * c / math.tan(sweep / 2)              # signed distance from the chord midpoint to the centre
    cx, cy = (x0 + x1) / 2 - dy / c * h, (y0 + y1) / 2 + dx / c * h
    r = math.hypot(x0 - cx, y0 - cy)
    # keep the vertices exact; the arc fields describe the same curve
    return Edge("arc", x0, y0, x1, y1, cx, cy, r, math.atan2(y0 - cy, x0 - cx), sweep, source)
