"""Turn a drawing into contours and parts, and check it the way a laser operator would.

The steps, in order:

1. Join edge ends that lie within `tol` of each other into nodes.
2. Drop zero-length edges and exact duplicates (the same line or arc drawn twice), and report
   partial overlaps between the rest: the head would cut those stretches twice.
3. Trace contours through nodes where exactly two edges meet. A contour that returns to its start
   is closed; the others are open and can't produce a part.
4. Nest the closed contours. Even depth = the outline of a part, odd depth = a hole in it.
5. Check holes against the sheet thickness (a hole smaller than about the thickness doesn't cut
   cleanly) and the webs between holes and edges.
6. Look for closed contours that cross each other, such as a hole that runs over the edge.
7. Order the cuts (holes before the outline around them, nearest first) and estimate the time.

Every length is in mm. The polygon versions of arcs, used for nesting and web widths only, stay
within CHORD_TOL of the true curve; lengths, areas and bounding boxes are exact. Ellipses and
splines arrive here as arcs already, within 0.001 mm of the curve (see curves.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .dimensions import compare, in_other_units, short
from .reader import TAU, Drawing, Edge

CHORD_TOL = 0.01          # mm, polygon approximation of arcs

# Cutting speed in m/min against thickness in mm, for a 1.5 kW fibre laser: the LOW end of the
# 1.5 kW columns of published vendor cut charts. Starting values only; replace them with your
# machine's own chart. Between the points the speed is interpolated as a power law.
FEEDS = {
    "mild-steel": {"gas": "O2", "points": [(1, 12.0), (3, 3.6), (6, 1.5), (8, 1.0), (14, 0.5)]},
    "stainless": {"gas": "N2", "points": [(1, 16.0), (2, 5.5), (4, 1.5), (8, 0.3)]},
    "aluminium": {"gas": "N2", "points": [(1, 12.0), (2, 6.0), (5, 0.4)]},
}


@dataclass
class Settings:
    thickness: float = 2.0            # sheet thickness, mm
    material: str = "mild-steel"
    feed: float | None = None         # cutting speed, mm/min; None = from FEEDS
    pierce: float = 0.5               # s per pierce
    rapid: float = 20000.0            # travel speed between cuts, mm/min
    hole_factor: float = 1.0          # smallest hole = hole_factor x thickness
    web_factor: float = 1.0           # narrowest web = web_factor x thickness
    tol: float = 0.01                 # mm, edge ends closer than this are joined


@dataclass
class Contour:
    edges: list                       # [(Edge, reversed)]
    closed: bool
    length: float
    area: float                       # signed, CCW > 0 (closed contours only)
    poly: list                        # [(x, y)], first point = pierce point
    bbox: tuple                       # (xmin, ymin, xmax, ymax)
    depth: int = 0
    parent: int = -1
    role: str = "open"                # "outline", "hole" or "open"
    size: float = 0.0                 # hole diameter (equivalent 4A/P unless a circle)


@dataclass
class Issue:
    kind: str
    message: str
    x: float
    y: float


@dataclass
class Report:
    units: str
    entities: dict
    skipped: dict
    notes: list
    bbox: tuple
    cut_length: float
    contours: list
    parts: list                        # [{"outline": i, "holes": [...], "area": mm2}]
    issues: list
    order: list                        # contour indices in cutting order
    travel: float
    feed: float                        # mm/min
    time: dict = field(default_factory=dict)

    @property
    def pierces(self) -> int:
        return len(self.contours)


# ---------------------------------------------------------------- edge geometry

def start(e: Edge, rev: bool):
    return (e.x1, e.y1) if rev else (e.x0, e.y0)


def end(e: Edge, rev: bool):
    return (e.x0, e.y0) if rev else (e.x1, e.y1)


def area_term(e: Edge, rev: bool) -> float:
    """This edge's share of the contour integral (x dy - y dx) / 2."""
    if e.kind == "line":
        a = 0.5 * (e.x0 * e.y1 - e.x1 * e.y0)
    else:
        a = 0.5 * (e.cx * (e.y1 - e.y0) - e.cy * (e.x1 - e.x0) + e.r * e.r * e.sweep)
    return -a if rev else a


def arc_steps(r: float, sweep: float) -> int:
    c = 1 - CHORD_TOL / r if r > 0 else -1
    dth = 2 * math.acos(max(-1.0, min(1.0, c)))
    return max(1, math.ceil(abs(sweep) / dth - 1e-9)) if dth > 0 else 1      # so flat that it is a line


def points(e: Edge, rev: bool) -> list:
    """Polygon points from the start of the (oriented) edge, without its end point."""
    if e.kind == "line":
        return [start(e, rev)]
    n = arc_steps(e.r, e.sweep)
    pts = [(e.x0, e.y0)] + [(e.cx + e.r * math.cos(e.a0 + e.sweep * k / n), e.cy + e.r * math.sin(e.a0 + e.sweep * k / n))
                            for k in range(1, n)] + [(e.x1, e.y1)]
    if rev:
        pts.reverse()
    return pts[:-1]


def edge_bbox(e: Edge) -> tuple:
    xs, ys = [e.x0, e.x1], [e.y0, e.y1]
    if e.kind == "arc":
        lo = e.a0 + min(0.0, e.sweep)
        hi = lo + abs(e.sweep)
        k = math.ceil(lo / (math.pi / 2) - 1e-12)
        while k * math.pi / 2 <= hi + 1e-12:
            q = k % 4
            xs.append(e.cx + e.r * (1, 0, -1, 0)[q])
            ys.append(e.cy + e.r * (0, 1, 0, -1)[q])
            k += 1
    return min(xs), min(ys), max(xs), max(ys)


def merge_bbox(boxes) -> tuple:
    boxes = list(boxes)
    if not boxes:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def inside(pt, poly) -> bool:
    x, y = pt
    c = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


def _pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy), qx, qy


def _cross(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _seg_seg(a, b, c, d):
    """Distance between segments ab and cd, with the midpoint of the closest pair."""
    d1, d2 = _cross(*a, *b, *c), _cross(*a, *b, *d)
    d3, d4 = _cross(*c, *d, *a), _cross(*c, *d, *b)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 != 0 and d2 != 0 and d3 != 0 and d4 != 0:
        t = d1 / (d1 - d2)
        return 0.0, c[0] + t * (d[0] - c[0]), c[1] + t * (d[1] - c[1])
    best = None
    for p, s0, s1 in ((a, c, d), (b, c, d), (c, a, b), (d, a, b)):
        dist, qx, qy = _pt_seg(*p, *s0, *s1)
        if best is None or dist < best[0] - 1e-9:              # on a tie the first pair stays
            best = (dist, (p[0] + qx) / 2, (p[1] + qy) / 2)
    return best


def _segments_near(poly, box, w):
    xmin, ymin, xmax, ymax = box[0] - w, box[1] - w, box[2] + w, box[3] + w
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if max(a[0], b[0]) >= xmin and min(a[0], b[0]) <= xmax and max(a[1], b[1]) >= ymin and min(a[1], b[1]) <= ymax:
            out.append((a, b))
    return out


def gap(p: Contour, q: Contour, w: float):
    """Smallest distance between two contours' boundaries, if it is below w; else None."""
    if p.bbox[0] - q.bbox[2] > w or q.bbox[0] - p.bbox[2] > w or p.bbox[1] - q.bbox[3] > w or q.bbox[1] - p.bbox[3] > w:
        return None
    sp, sq = _segments_near(p.poly, q.bbox, w), _segments_near(q.poly, p.bbox, w)
    best = None
    for a, b in sp:
        for c, d in sq:
            r = _seg_seg(a, b, c, d)
            if best is None or r[0] < best[0] - 1e-9:
                best = r
    if best is None or best[0] >= w:
        return None
    return best if best[0] > 1e-9 else (0.0, *best[1:])


def crossing(p: Contour, q: Contour, tol: float):
    """Where closed contour q passes from inside p to outside it (or back), or None.

    q is walked piece by piece, cut at every point where it meets p, and each piece is
    inside or outside p. Pieces that stay within `clear` of p's edge don't count: arcs are
    polygons here, up to CHORD_TOL off the true curve, and contours that only touch or
    share an edge are not crossing.
    """
    if p.bbox[0] > q.bbox[2] or q.bbox[0] > p.bbox[2] or p.bbox[1] > q.bbox[3] or q.bbox[1] > p.bbox[3]:
        return None
    clear = 2 * (tol + CHORD_TOL)
    near = _segments_near(p.poly, q.bbox, clear)
    if not near:
        return None
    n = len(q.poly)
    cuts = {}                                      # segment of q -> parameters where it meets p
    for k in range(n):
        c, d = q.poly[k], q.poly[(k + 1) % n]
        dx, dy = d[0] - c[0], d[1] - c[1]
        x0, x1, y0, y1 = min(c[0], d[0]) - tol, max(c[0], d[0]) + tol, min(c[1], d[1]) - tol, max(c[1], d[1]) + tol
        for a, b in near:
            if (a[0] < x0 and b[0] < x0) or (a[0] > x1 and b[0] > x1) or (a[1] < y0 and b[1] < y0) or (a[1] > y1 and b[1] > y1):
                continue
            ex, ey = b[0] - a[0], b[1] - a[1]
            den = dx * ey - dy * ex
            if abs(den) <= 1e-9 * math.hypot(dx, dy) * math.hypot(ex, ey):       # parallel
                continue
            t = ((a[0] - c[0]) * ey - (a[1] - c[1]) * ex) / den
            u = ((a[0] - c[0]) * dy - (a[1] - c[1]) * dx) / den
            if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
                cuts.setdefault(k, []).append(t)
    if not cuts:
        return None

    state, meet = None, None
    for k in range(n):
        c, d = q.poly[k], q.poly[(k + 1) % n]
        dx, dy = d[0] - c[0], d[1] - c[1]
        t0 = 0.0
        for t1, met in [(t, True) for t in sorted(cuts.get(k, ()))] + [(1.0, False)]:
            if t1 - t0 > 1e-9:
                tm = (t0 + t1) / 2
                x, y = c[0] + tm * dx, c[1] + tm * dy
                now = inside((x, y), p.poly)
                if now != state and all(_pt_seg(x, y, *a, *b)[0] > clear for a, b in near):
                    if state is not None:
                        return meet if meet is not None else (x, y)
                    state = now
            if met:
                meet = (c[0] + t1 * dx, c[1] + t1 * dy)
                t0 = t1
    return None


# ---------------------------------------------------------------- nodes and clean-up

class Nodes:
    """Edge ends within tol of each other share one node (grid hashing, nearest wins)."""

    def __init__(self, tol):
        self.tol, self.cells, self.xy = tol, {}, []

    def id(self, x, y) -> int:
        cx, cy = math.floor(x / self.tol), math.floor(y / self.tol)
        best, bd = -1, self.tol
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for n in self.cells.get((cx + i, cy + j), ()):
                    d = math.hypot(self.xy[n][0] - x, self.xy[n][1] - y)
                    if d <= bd and (best < 0 or d < bd or n < best):
                        best, bd = n, d
        if best >= 0:
            return best
        self.xy.append((x, y))
        self.cells.setdefault((cx, cy), []).append(len(self.xy) - 1)
        return len(self.xy) - 1


def _interval(e: Edge):
    lo = (e.a0 + min(0.0, e.sweep)) % TAU
    return lo, lo + abs(e.sweep)


def _arc_overlap(e: Edge, f: Edge) -> float:
    """Common angle of two arcs on the same circle."""
    a0, a1 = _interval(e)
    b0, b1 = _interval(f)
    tot = 0.0
    for k in (-1, 0, 1):
        tot += max(0.0, min(a1, b1 + k * TAU) - max(a0, b0 + k * TAU))
    return min(tot, abs(e.sweep), abs(f.sweep))


def _line_overlap(e: Edge, f: Edge, tol: float) -> float:
    dx, dy = e.x1 - e.x0, e.y1 - e.y0
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    for x, y in ((f.x0, f.y0), (f.x1, f.y1)):
        if abs((x - e.x0) * uy - (y - e.y0) * ux) > tol:
            return 0.0
    t0 = (f.x0 - e.x0) * ux + (f.y0 - e.y0) * uy
    t1 = (f.x1 - e.x0) * ux + (f.y1 - e.y0) * uy
    return max(0.0, min(L, max(t0, t1)) - max(0.0, min(t0, t1)))


def _micron(x: float) -> int:
    """For sorting: holes in a row share an x up to round-off, which must not decide their order."""
    return math.floor(x * 1000 + 0.5)


def _fmt(v: float) -> str:
    return f"{v:.3g}" if abs(v) < 100 else f"{v:.0f}"


def _at(x, y) -> str:
    return f"near ({_fmt(x)}, {_fmt(y)})"


def _twice(source, x, y, length) -> str:
    return (f"{source} {_at(x, y)} is drawn twice ({_fmt(length)} mm); "
            "the copy was ignored, but a CAM program would cut it twice.")


def feed_for(material: str, thickness: float) -> float:
    """Example cutting speed in mm/min from FEEDS (power-law interpolation)."""
    if material not in FEEDS:
        raise ValueError(f"Unknown material {material!r}; choose one of {', '.join(FEEDS)} or give a feed.")
    pts = FEEDS[material]["points"]
    if thickness <= 0:
        raise ValueError("Thickness must be positive.")
    if thickness > pts[-1][0]:
        raise ValueError(f"{thickness:g} mm is beyond the example table for {material} (up to {pts[-1][0]} mm); give a feed.")
    if thickness <= pts[0][0]:
        return pts[0][1] * 1000
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if thickness <= t1:
            k = math.log(v1 / v0) / math.log(t1 / t0)
            return v0 * (thickness / t0) ** k * 1000
    raise AssertionError


def compare_dimensions(dwg: Drawing, issues: list) -> str:
    """Adds an issue for every dimension whose number isn't the length that is drawn. Returns the note for the report."""
    unread, scaled = 0, {}
    for d in dwg.dimensions:
        got = compare(d, dwg.units)
        if got == "unread":
            unread += 1
        elif got == "blank":
            issues.append(Issue("dimension-blank", f"A dimension {_at(d.x, d.y)} shows no number; {short(d.length, 2)} {dwg.units} is drawn there. "
                                "Whoever reads the drawing has to work it out or guess.", d.x, d.y))
        elif got != "same":
            issues.append(Issue("dimension-text", f"A dimension {_at(d.x, d.y)} says {got[0]}, but {got[1]} {dwg.units} is drawn there: "
                                "the machine follows the drawing, not the number.", d.x, d.y))
        elif (d.text == "" or "<>" in d.text) and abs(d.factor - 1) > 1e-6 and not in_other_units(d.factor, dwg.scale):
            scaled.setdefault(d.factor, []).append(d)
    for factor, ds in scaled.items():
        n = len(ds)
        issues.append(Issue("dimension-scale", f"{n} dimension{'s show' if n > 1 else ' shows'} {short(factor, 6)} x the length that is drawn: "
                            "the drawing isn't at full size and would be cut as drawn, unless this is an enlarged detail.", ds[0].x, ds[0].y))
    n = len(dwg.dimensions)
    return (f"{n} dimension{'s' if n > 1 else ''} compared with the drawing" if not unread else
            f"{n} dimension{'s' if n > 1 else ''} found, {n - unread} compared with the drawing, {unread} with a text that isn't a plain number") + "; none of them is cut."


# ---------------------------------------------------------------- the check

def check(dwg: Drawing, s: Settings | None = None) -> Report:
    s = s or Settings()
    if s.thickness <= 0:
        raise ValueError("Thickness must be positive.")
    if s.feed is not None and s.feed <= 0:
        raise ValueError("The cutting speed must be positive.")
    if s.rapid <= 0 or s.pierce < 0:
        raise ValueError("The travel speed must be positive and the pierce time not negative.")
    tol = s.tol
    feed = s.feed if s.feed else feed_for(s.material, s.thickness)
    issues = []

    for reason, n in dwg.skipped.items():
        issues.append(Issue("unsupported", f"{n} {reason} {'entity' if n == 1 else 'entities'} ignored: "
                            "the check only follows lines, arcs, circles, polylines, ellipses and splines.", math.nan, math.nan))

    notes = list(dwg.notes)
    if dwg.dimensions:
        notes.append(compare_dimensions(dwg, issues))

    nodes = Nodes(tol)
    ends, active = [], []
    for e in dwg.edges:
        ends.append((nodes.id(e.x0, e.y0), nodes.id(e.x1, e.y1)))

    # zero-length edges and exact duplicates
    seen, copied = {}, {}                          # copied: curve number -> [its issue, length drawn twice]
    for i, e in enumerate(dwg.edges):
        n0, n1 = ends[i]
        if e.length <= tol or (e.kind == "arc" and e.r <= tol):
            issues.append(Issue("zero-length", f"A zero-length {e.source} {_at(e.x0, e.y0)} was ignored.", e.x0, e.y0))
            continue
        key = (min(n0, n1), max(n0, n1), e.kind)
        dup = False
        for j in seen.get(key, ()):
            f = dwg.edges[j]
            if e.kind == "line" or (math.hypot(e.cx - f.cx, e.cy - f.cy) <= tol and abs(e.r - f.r) <= tol
                                    and _arc_overlap(e, f) * e.r >= e.length - tol):
                dup = True
                break
        if dup:
            if e.kind == "line":
                mx, my = (e.x0 + e.x1) / 2, (e.y0 + e.y1) / 2
            else:
                mx, my = e.cx + e.r * math.cos(e.a0 + e.sweep / 2), e.cy + e.r * math.sin(e.a0 + e.sweep / 2)
            if e.curve in copied:                  # one issue for a curve, not one per piece
                issue, length = copied[e.curve]
                copied[e.curve][1] = length + e.length
                issue.message = _twice(e.source, issue.x, issue.y, length + e.length)
                continue
            issues.append(Issue("duplicate", _twice(e.source, mx, my, e.length), mx, my))
            if e.curve:
                copied[e.curve] = [issues[-1], e.length]
            continue
        seen.setdefault(key, []).append(i)
        active.append(i)

    # partial overlaps among what is left
    lines = sorted((i for i in active if dwg.edges[i].kind == "line"),
                   key=lambda i: (_micron(min(dwg.edges[i].x0, dwg.edges[i].x1)), i))
    for a, i in enumerate(lines):
        e = dwg.edges[i]
        xmax = max(e.x0, e.x1) + tol
        for j in lines[a + 1:]:
            f = dwg.edges[j]
            if min(f.x0, f.x1) > xmax + 0.001:
                break
            if e.curve and e.curve == f.curve:     # neighbours in one fitted curve
                continue
            if min(f.y0, f.y1) > max(e.y0, e.y1) + tol or max(f.y0, f.y1) < min(e.y0, e.y1) - tol:
                continue
            ov = _line_overlap(e, f, tol)
            if ov > tol:
                x, y = (f.x0 + f.x1) / 2, (f.y0 + f.y1) / 2
                issues.append(Issue("overlap", f"Two lines overlap for {_fmt(ov)} mm {_at(x, y)}: "
                                    "that stretch would be cut twice.", x, y))
    arcs = sorted((i for i in active if dwg.edges[i].kind == "arc"), key=lambda i: (_micron(dwg.edges[i].cx), i))
    for a, i in enumerate(arcs):
        e = dwg.edges[i]
        for j in arcs[a + 1:]:
            f = dwg.edges[j]
            if f.cx - e.cx > tol + 0.001:
                break
            if math.hypot(e.cx - f.cx, e.cy - f.cy) > tol or abs(e.r - f.r) > tol or (e.curve and e.curve == f.curve):
                continue
            ov = _arc_overlap(e, f) * e.r
            if ov > tol:
                issues.append(Issue("overlap", f"Two arcs of radius {_fmt(e.r)} mm overlap for {_fmt(ov)} mm "
                                    f"{_at(e.cx, e.cy)} (centre): that stretch would be cut twice.", e.cx, e.cy))

    # trace contours
    adj = {}
    for i in active:
        n0, n1 = ends[i]
        if n0 != n1:
            adj.setdefault(n0, []).append(i)
            adj.setdefault(n1, []).append(i)
    used, chains = set(), []
    for i in active:
        if i in used:
            continue
        used.add(i)
        n0, n1 = ends[i]
        chain = [(i, False)]
        if n0 == n1:
            chains.append((chain, True))
            continue
        first, last = n0, n1
        while last != first and len(adj[last]) == 2:
            j = adj[last][0] if adj[last][0] != chain[-1][0] else adj[last][1]
            if j in used:
                break
            used.add(j)
            rev = ends[j][1] == last
            chain.append((j, rev))
            last = ends[j][0] if rev else ends[j][1]
        while last != first and len(adj[first]) == 2:
            j = adj[first][0] if adj[first][0] != chain[0][0] else adj[first][1]
            if j in used:
                break
            used.add(j)
            rev = ends[j][0] == first           # oriented so that it ends at `first`
            chain.insert(0, (j, rev))
            first = ends[j][1] if rev else ends[j][0]
        chains.append((chain, first == last))

    for n, lst in adj.items():
        if len(lst) > 2:
            x, y = nodes.xy[n]
            issues.append(Issue("junction", f"{len(lst)} edges meet at one point {_at(x, y)}, so the outline there is "
                                "ambiguous; check for a stray or double line.", x, y))

    contours = []
    for chain, closed in chains:
        oriented = [(dwg.edges[i], rev) for i, rev in chain]
        poly = []
        for e, rev in oriented:
            poly.extend(points(e, rev))
        if not closed:
            poly.append(end(*oriented[-1]))
        contours.append(Contour(
            oriented, closed, sum(e.length for e, _ in oriented),
            sum(area_term(e, rev) for e, rev in oriented) if closed else 0.0,
            poly, merge_bbox(edge_bbox(e) for e, _ in oriented)))

    # nesting
    closed_ids = [k for k, c in enumerate(contours) if c.closed]
    for k, c in enumerate(contours):
        best, depth = -1, 0
        for m in closed_ids:
            if m == k:
                continue
            o = contours[m]
            if c.closed and abs(o.area) <= abs(c.area):
                continue
            b, cb = o.bbox, c.bbox
            if cb[0] < b[0] - tol or cb[1] < b[1] - tol or cb[2] > b[2] + tol or cb[3] > b[3] + tol:
                continue
            if inside(c.poly[0], o.poly):
                depth += 1
                if best < 0 or abs(o.area) < abs(contours[best].area) * (1 - 1e-9):
                    best = m
        c.depth, c.parent = depth, best
        if c.closed:
            c.role = "outline" if depth % 2 == 0 else "hole"

    parts = []
    for k, c in enumerate(contours):
        if c.role == "outline":
            holes = [m for m, h in enumerate(contours) if h.role == "hole" and h.parent == k]
            parts.append({"outline": k, "holes": holes,
                          "area": abs(c.area) - sum(abs(contours[m].area) for m in holes)})

    for k, c in enumerate(contours):
        if not c.closed:
            (x0, y0), (x1, y1) = c.poly[0], c.poly[-1]
            g = math.hypot(x1 - x0, y1 - y0)
            hint = " Probably meant to be closed." if g < 1.0 else ""
            issues.append(Issue("open", f"Open contour, {_fmt(c.length)} mm long, ends {_fmt(g)} mm apart {_at(x0, y0)}: "
                                f"it cuts, but no part drops out.{hint}", x0, y0))

    # closed contours that cross: neither part nor hole comes out as drawn
    by_x = sorted(closed_ids, key=lambda k: (_micron(contours[k].bbox[0]), k))
    crossed = set()
    for a, i in enumerate(by_x):
        for j in by_x[a + 1:]:
            if contours[j].bbox[0] > contours[i].bbox[2] + 0.001:
                break
            x = crossing(contours[i], contours[j], tol)
            if x is not None:
                crossed.add((min(i, j), max(i, j)))
                issues.append(Issue("crossing", f"Two closed outlines cross {_at(*x)}: a hole that runs over an edge, "
                                    "or parts that overlap. Neither comes out as drawn.", x[0], x[1]))

    # holes and webs against the thickness
    t = s.thickness
    for k, c in enumerate(contours):
        if c.role != "hole":
            continue
        single = len(c.edges) == 1 and c.edges[0][0].kind == "arc" and abs(abs(c.edges[0][0].sweep) - TAU) < 1e-9
        c.size = 2 * c.edges[0][0].r if single else 4 * abs(c.area) / c.length
        if c.size < s.hole_factor * t - 1e-9:
            e = c.edges[0][0]
            x, y = (e.cx, e.cy) if single else ((c.bbox[0] + c.bbox[2]) / 2, (c.bbox[1] + c.bbox[3]) / 2)
            what = f"Hole of {_fmt(c.size)} mm diameter" if single else f"Hole of about {_fmt(c.size)} mm (4A/P)"
            issues.append(Issue("small-hole", f"{what} {_at(x, y)} is smaller than {_fmt(s.hole_factor * t)} mm "
                                f"({s.hole_factor:g} x the {t:g} mm sheet): it may not cut cleanly.", x, y))
    w = s.web_factor * t
    for p in parts:
        group = sorted([p["outline"]] + p["holes"], key=lambda k: (_micron(contours[k].bbox[0]), k))
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                if contours[group[b]].bbox[0] - contours[group[a]].bbox[2] > w + 0.001:
                    break
                if (min(group[a], group[b]), max(group[a], group[b])) in crossed:
                    continue                                       # said already; not "a web of 0 mm" as well
                r = gap(contours[group[a]], contours[group[b]], w)
                if r is not None:
                    issues.append(Issue("narrow-web", f"Web of {_fmt(r[0])} mm {_at(r[1], r[2])}, narrower than "
                                        f"{_fmt(w)} mm ({s.web_factor:g} x the sheet): it may warp or burn through.",
                                        r[1], r[2]))

    # cutting order: everything inside a contour first, then nearest neighbour
    bbox = merge_bbox(c.bbox for c in contours)
    waiting = [0] * len(contours)
    for c in contours:
        if c.parent >= 0:
            waiting[c.parent] += 1
    todo, order, travel = list(range(len(contours))), [], 0.0
    px, py = bbox[0], bbox[1]
    while todo:
        best, bd = -1, math.inf
        for k in todo:
            if waiting[k]:
                continue
            d = math.hypot(contours[k].poly[0][0] - px, contours[k].poly[0][1] - py)
            if d < bd:
                best, bd = k, d
        todo.remove(best)
        order.append(best)
        travel += bd
        c = contours[best]
        px, py = c.poly[0]                    # closed contours end where they start
        if not c.closed:
            px, py = c.poly[-1]
        if c.parent >= 0:
            waiting[c.parent] -= 1

    cut = sum(c.length for c in contours)
    time = {"cutting": cut / feed * 60, "piercing": len(contours) * s.pierce, "travel": travel / s.rapid * 60}
    time["total"] = time["cutting"] + time["piercing"] + time["travel"]
    order_rank = {"unsupported": 0, "dimension-scale": 1, "dimension-text": 2, "dimension-blank": 3, "open": 4, "crossing": 5,
                  "duplicate": 6, "overlap": 7, "junction": 8, "small-hole": 9, "narrow-web": 10, "zero-length": 11}
    issues.sort(key=lambda i: order_rank[i.kind])
    return Report(dwg.units, dict(dwg.entities), dict(dwg.skipped), notes, bbox, cut, contours, parts,
                  issues, order, travel, feed, time)
