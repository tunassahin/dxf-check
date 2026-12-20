"""Read the 2D cutting geometry out of an ASCII DXF file.

Only what a laser or CNC router follows is kept: LINE, ARC, CIRCLE, LWPOLYLINE and the older
2D POLYLINE, from model space. Everything is converted to edges in millimetres. Entities that
can't be followed (SPLINE, ELLIPSE, TEXT, block INSERTs ...) are counted and reported, not guessed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# $INSUNITS codes that turn up in cutting files, with the factor to millimetres
UNITS = {1: ("inch", 25.4), 2: ("foot", 304.8), 4: ("mm", 1.0), 5: ("cm", 10.0), 6: ("m", 1000.0)}
TAU = 2 * math.pi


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

    @property
    def length(self) -> float:
        if self.kind == "line":
            return math.hypot(self.x1 - self.x0, self.y1 - self.y0)
        return self.r * abs(self.sweep)


@dataclass
class Drawing:
    edges: list
    units: str
    scale: float                                  # drawing unit -> mm
    entities: dict = field(default_factory=dict)  # supported entity type -> count
    skipped: dict = field(default_factory=dict)   # reason -> count
    notes: list = field(default_factory=list)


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


def _pairs(text: str):
    lines = text.splitlines()
    for i in range(0, len(lines) - 1, 2):
        code = lines[i].strip()
        try:
            yield int(code), lines[i + 1].strip()
        except ValueError:
            raise ValueError(f"Not an ASCII DXF file (line {i + 1}: group code {code[:20]!r}).") from None


def _entities(text: str):
    """Yield (type, tags) for each entity in the ENTITIES section, and return $INSUNITS."""
    section, want_name, var, insunits = None, False, None, None
    ents, cur = [], None
    for code, val in _pairs(text):
        if want_name:
            want_name = False
            if code == 2:
                section = val
                continue
        if code == 0:
            if cur is not None:
                ents.append(cur)
                cur = None
            if val == "SECTION":
                want_name = True
            elif val == "ENDSEC":
                section = None
            elif val == "EOF":
                break
            elif section == "ENTITIES":
                cur = (val, [])
            continue
        if section == "HEADER":
            if code == 9:
                var = val
            elif var == "$INSUNITS" and code == 70:
                insunits = int(val)
        elif cur is not None:
            cur[1].append((code, val))
    if cur is not None:
        ents.append(cur)
    return ents, insunits


def _get(tags, code, default=0.0):
    for c, v in tags:
        if c == code:
            return float(v)
    return default


def read_dxf(data: bytes | str) -> Drawing:
    """Parse DXF content (bytes or text) into a Drawing with all coordinates in mm."""
    if isinstance(data, bytes):
        if data.startswith(b"AutoCAD Binary DXF"):
            raise ValueError("Binary DXF is not supported; save the file as ASCII DXF.")
        text = data.decode("utf-8", errors="replace")
    else:
        text = data
    ents, insunits = _entities(text)
    notes = []
    if insunits in UNITS:
        units, scale = UNITS[insunits]
    else:
        units, scale = "mm", 1.0
        notes.append("The file doesn't say which units it uses ($INSUNITS); millimetres assumed."
                     if insunits in (None, 0) else f"Unusual units code $INSUNITS = {insunits}; millimetres assumed.")

    edges, counts, skipped = [], {}, {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    i = 0
    while i < len(ents):
        kind, tags = ents[i]
        i += 1
        if kind in ("VERTEX", "SEQEND"):
            continue
        if kind == "POLYLINE":                     # old style: the vertices follow as separate entities
            verts = []
            while i < len(ents) and ents[i][0] == "VERTEX":
                vt = ents[i][1]
                verts.append((_get(vt, 10), _get(vt, 20), _get(vt, 42), int(_get(vt, 70))))
                i += 1
            flags = int(_get(tags, 70))
            if flags & (8 | 16 | 64):              # 3D polyline, polygon mesh, polyface mesh
                skip("3D POLYLINE")
                continue
            verts = [(x, y, b) for x, y, b, f in verts if not f & 16]   # drop spline frame points
            ents_tags, pts, closed = tags, verts, bool(flags & 1)
        elif kind == "LWPOLYLINE":
            pts = []
            for c, v in tags:
                if c == 10:
                    pts.append([float(v), 0.0, 0.0])
                elif c == 20 and pts:
                    pts[-1][1] = float(v)
                elif c == 42 and pts:
                    pts[-1][2] = float(v)
            ents_tags, closed = tags, bool(int(_get(tags, 70)) & 1)
        elif kind not in ("LINE", "ARC", "CIRCLE"):
            skip(kind)
            continue
        else:
            ents_tags = tags

        if int(_get(ents_tags, 67)) == 1:
            skip("paper space")
            continue
        ex, ey, ez = _get(ents_tags, 210), _get(ents_tags, 220), _get(ents_tags, 230, 1.0)
        if kind != "LINE" and (abs(ex) > 1e-9 or abs(ey) > 1e-9):
            skip("not in the XY plane")
            continue
        flip = kind != "LINE" and ez < 0           # OCS seen from below: mirror x
        counts[kind] = counts.get(kind, 0) + 1
        s = scale

        if kind == "LINE":
            edges.append(line(_get(tags, 10) * s, _get(tags, 20) * s, _get(tags, 11) * s, _get(tags, 21) * s))
        elif kind in ("ARC", "CIRCLE"):
            cx, cy, r = _get(tags, 10) * s, _get(tags, 20) * s, _get(tags, 40) * s
            if kind == "CIRCLE":
                a0, sw = 0.0, TAU
            else:
                d0, d1 = _get(tags, 50), _get(tags, 51)
                sw_deg = (d1 - d0) % 360.0
                if sw_deg == 0:
                    sw_deg = 360.0
                a0, sw = math.radians(d0), math.radians(sw_deg)
            if flip:
                cx, a0 = -cx, math.pi - a0 - sw     # mirrored arc, still CCW
            edges.append(arc(cx, cy, r, a0, sw, kind))
        else:
            pts = [((-x if flip else x) * s, y * s, -b if flip else b) for x, y, b in pts]
            n = len(pts)
            for k in range(n if closed else n - 1):
                (x0, y0, b), (x1, y1, _) = pts[k], pts[(k + 1) % n]
                edges.append(bulge_edge(x0, y0, x1, y1, b, kind))
    return Drawing(edges, units, scale, counts, skipped, notes)
