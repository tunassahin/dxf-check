"""Ellipses and splines as chains of circular arcs.

A cutting head follows lines and arcs, so a curve is replaced by arcs that join without a kink
and stay within FIT_TOL of it. Everything first becomes rational Bezier pieces: a spline by
inserting knots, an ellipse (or an arc stretched by a block) as one conic piece per quarter turn.
Each piece is then fitted with a biarc, two arcs that share a tangent where they meet and match
the curve's position and direction at both ends, and halved until the biarc is close enough.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right

from .edges import FAR, MAX_COORD, TAU, Edge, arc, bulge_edge, line

FIT_TOL = 0.001           # mm, largest distance between a curve and its arcs
SHORTEST = 0.011          # mm; shorter pieces are merged, just above the 0.01 mm that joins edge ends
STRAIGHT = 1e-6           # mm, an arc with less sagitta than this is a line


def similarity(m) -> int:
    """1 if the affine map keeps circles round, -1 if it also mirrors them, 0 if it stretches them."""
    a, b, c, d = m[:4]
    tol = 1e-9 * (abs(a) + abs(b) + abs(c) + abs(d))
    if abs(a - d) <= tol and abs(b + c) <= tol:
        return 1
    if abs(a + d) <= tol and abs(b - c) <= tol:
        return -1
    return 0


def conic(m, a0, sweep, source) -> list[Edge]:
    """The unit circle from angle a0 through sweep, after the affine map m = (a, b, c, d, e, f)."""
    sim = similarity(m)
    if sim:
        turn = math.atan2(m[1], m[0])
        # mirrored: start from the other end, so that the direction of turning stays the same
        return [arc(m[4], m[5], math.hypot(m[0], m[1]), turn + a0 if sim > 0 else turn - a0 - sweep, sweep, source)]
    n = max(1, math.ceil(abs(sweep) / (math.pi / 2) - 1e-9))
    h = sweep / n / 2
    w = math.cos(h)
    pieces = []
    for k in range(n):
        t = a0 + (2 * k + 1) * h
        # end points on the circle; the middle point is where their tangents meet, times its weight w
        piece = []
        for x, y, q in ((math.cos(t - h), math.sin(t - h), 1.0), (math.cos(t), math.sin(t), w),
                        (math.cos(t + h), math.sin(t + h), 1.0)):
            piece.append((m[0] * x + m[2] * y + m[4] * q, m[1] * x + m[3] * y + m[5] * q, q))
        pieces.append(piece)
    return fit(pieces, source)


def spline(points, degree, knots, weights) -> list[Edge] | None:
    """A (rational) B-spline from its control points in mm; None if the data doesn't fit together."""
    n, p = len(points), degree
    if p < 1 or n < p + 1 or len(knots) != n + p + 1 or (weights and len(weights) != n):
        return None
    if any(b < a for a, b in zip(knots, knots[1:])) or not knots[n] > knots[p] or any(not w > 0 for w in weights):
        return None
    ws = weights or [1.0] * n
    return fit(bezier_pieces([(x * w, y * w, w) for (x, y), w in zip(points, ws)], p, knots), "SPLINE")


def bezier_pieces(ctrl, p, knots) -> list:
    """Split a B-spline in homogeneous coordinates at its knots, by Boehm's knot insertion."""
    P, U = list(ctrl), [knots[0]]
    same = 1e-9 * (knots[-1] - knots[0])
    for u in knots[1:]:                            # knots that differ by round-off are one knot
        U.append(U[-1] if u - U[-1] <= same else u)
    lo, hi = U[p], U[len(P)]
    breaks = sorted({u for u in U if lo <= u <= hi})
    for u in breaks:
        s = bisect_right(U, u) - bisect_left(U, u)
        while s < p:
            k = bisect_right(U, u) - 1
            new = P[:k - p + 1]
            for i in range(k - p + 1, k - s + 1):
                a = (u - U[i]) / (U[i + p] - U[i])
                new.append(tuple(a * v + (1 - a) * q for v, q in zip(P[i], P[i - 1])))
            P = new + P[k - s:]
            U.insert(k + 1, u)
            s += 1
    out = []
    for u in breaks[:-1]:
        k = bisect_right(U, u) - 1
        out.append(P[k - p:k + 1])
    return out


def _split(piece, t):
    """de Casteljau: the two halves of a Bezier piece at t; they share the point on the curve."""
    left, right, row = [piece[0]], [piece[-1]], piece
    while len(row) > 1:
        row = [tuple((1 - t) * v + t * q for v, q in zip(a, b)) for a, b in zip(row, row[1:])]
        left.append(row[0])
        right.append(row[-1])
    return left, right[::-1]


def _legs(piece):
    """The control polygon in the plane, and its legs that have a length."""
    pts = [(x / w, y / w) for x, y, w in piece]
    legs = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
    return pts, [v for v in legs if math.hypot(*v) > 1e-9]


def _angle(u, v) -> float:
    return math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])


def _tangent_arc(p, q, half, source) -> Edge:
    """From p to q, turning by 2 x half on the way."""
    b = math.tan(half / 2)
    if math.hypot(q[0] - p[0], q[1] - p[1]) * abs(b) / 2 < STRAIGHT:
        return line(*p, *q, source)
    return bulge_edge(*p, *q, b, source)


def _off(e: Edge, x, y) -> float:
    if e.kind == "arc":
        return abs(math.hypot(x - e.cx, y - e.cy) - e.r)
    dx, dy = e.x1 - e.x0, e.y1 - e.y0
    c = math.hypot(dx, dy)
    return math.hypot(x - e.x0, y - e.y0) if c == 0 else abs((x - e.x0) * dy - (y - e.y0) * dx) / c


def _biarc(piece, source) -> list[Edge] | None:
    """Two arcs for one Bezier piece, or None if it turns too much or they end up too far from it."""
    pts, legs = _legs(piece)
    p, q = pts[0], pts[-1]
    if sum(math.hypot(*v) for v in legs) <= SHORTEST:
        return [line(*p, *q, source)]
    if sum(abs(_angle(u, v)) for u, v in zip(legs, legs[1:])) > 1.6:         # just over a quarter turn
        return None
    vx, vy = q[0] - p[0], q[1] - p[1]
    vv = vx * vx + vy * vy
    chord = math.sqrt(vv)
    if all(abs((x - p[0]) * vy - (y - p[1]) * vx) <= STRAIGHT * chord for x, y in pts):
        return [line(*p, *q, source)]
    (ax, ay), (bx, by) = legs[0], legs[-1]         # directions at the two ends
    la, lb = math.hypot(ax, ay), math.hypot(bx, by)
    ax, ay, bx, by = ax / la, ay / la, bx / lb, by / lb
    vt = vx * (ax + bx) + vy * (ay + by)
    d = vv / (vt + math.sqrt(vt * vt + 2 * (1 - ax * bx - ay * by) * vv))    # equal tangent lengths
    j = ((p[0] + q[0] + d * (ax - bx)) / 2, (p[1] + q[1] + d * (ay - by)) / 2)
    jx, jy = vx - d * (ax + bx), vy - d * (ay + by)                          # direction where they meet
    e = _tangent_arc(p, j, _angle((ax, ay), (j[0] - p[0], j[1] - p[1])), source)
    f = _tangent_arc(j, q, _angle((q[0] - j[0], q[1] - j[1]), (bx, by)), source)
    for k in range(1, 8):
        x, y, w = _split(piece, k / 8)[0][-1]
        x, y = x / w, y / w
        if _off(e if (x - j[0]) * jx + (y - j[1]) * jy <= 0 else f, x, y) > FIT_TOL:
            return None
    return [e, f]


def fit(pieces, source) -> list[Edge]:
    # Far from zero, a double can't hold 0.001 mm any more: the pieces would be halved until the memory is full.
    if any(not (abs(x) <= MAX_COORD * w and abs(y) <= MAX_COORD * w) for piece in pieces for x, y, w in piece):
        raise ValueError(FAR)
    out = []
    todo = [(piece, 0) for piece in reversed(pieces)]
    while todo:
        piece, depth = todo.pop()
        edges = _biarc(piece, source)
        if edges is None and depth < 30:
            left, right = _split(piece, 0.5)
            todo += [(right, depth + 1), (left, depth + 1)]
        else:
            out += edges or [line(*_legs(piece)[0][0], *_legs(piece)[0][-1], source)]
    return _tidy(out, source)


def _bulge(e: Edge) -> float:
    return math.tan(e.sweep / 4) if e.kind == "arc" else 0.0


def _tidy(edges, source) -> list[Edge]:
    """Merge pieces too short to tell from a point, and neighbours on one circle: circles are often
    exported as splines, and come back as one arc here."""
    out, start = [], None
    for e in edges:
        x, y = start or (e.x0, e.y0)
        if math.hypot(e.x1 - x, e.y1 - y) < SHORTEST and e.length < 2 * SHORTEST:
            start = (x, y)                         # wait for the next piece
            continue
        if start:
            e = bulge_edge(x, y, e.x1, e.y1, _bulge(e), source)
            start = None
        f = out[-1] if out else None
        if (f and f.kind == e.kind == "arc" and f.sweep * e.sweep > 0 and abs(f.sweep + e.sweep) <= TAU + 1e-6
                and math.hypot(f.cx - e.cx, f.cy - e.cy) <= 1e-5 and abs(f.r - e.r) <= 1e-5):
            total = f.sweep + e.sweep
            if abs(abs(total) - TAU) <= 1e-6:
                total = math.copysign(TAU, total)
            e = Edge("arc", f.x0, f.y0, e.x1, e.y1, f.cx, f.cy, f.r, f.a0, total, source)
            out.pop()
        out.append(e)
    if start:                                      # a short piece is left over at the end
        x, y = edges[-1].x1, edges[-1].y1
        if out:
            f = out.pop()
            out.append(bulge_edge(f.x0, f.y0, x, y, _bulge(f), source) if abs(f.sweep) < 5 else f)
        else:
            out.append(line(*start, x, y, source))
    return out
