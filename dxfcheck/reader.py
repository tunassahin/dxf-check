"""Read the 2D cutting geometry out of an ASCII DXF file.

Only what a laser or CNC router follows is kept: LINE, ARC, CIRCLE, LWPOLYLINE, the older 2D
POLYLINE, ELLIPSE and SPLINE, from model space, directly or through block INSERTs. Everything is
converted to lines and arcs in millimetres. A DIMENSION is read for its number (dimensions.py) and
never cut. Entities that can't be followed (TEXT, HATCH ...) are counted and reported, not guessed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .curves import conic, similarity, spline
from .dimensions import KINDS, Dimension
from .edges import FAR, MAX_COORD, TAU, Edge, arc, bulge_edge, line

# $INSUNITS codes that turn up in cutting files, with the factor to millimetres
UNITS = {1: ("inch", 25.4), 2: ("foot", 304.8), 4: ("mm", 1.0), 5: ("cm", 10.0), 6: ("m", 1000.0)}
MAX_EXPANDED = 300_000      # entities that blocks may expand to
MAX_NESTING = 50            # blocks inside blocks


@dataclass
class Drawing:
    edges: list
    units: str
    scale: float                                  # drawing unit -> mm
    entities: dict = field(default_factory=dict)  # supported entity type -> count
    skipped: dict = field(default_factory=dict)   # reason -> count
    notes: list = field(default_factory=list)
    dimensions: list = field(default_factory=list)
    complete: bool = True                         # False: the file stops before its EOF mark


def _pairs(text: str):
    lines = text.splitlines()
    for i in range(0, len(lines) - 1, 2):
        code = lines[i].strip()
        try:
            code = int(code)
        except ValueError:
            raise ValueError(f"Not an ASCII DXF file (line {i + 1}: group code {code[:20]!r}).") from None
        yield code, lines[i + 1] if code == 1 else lines[i + 1].strip()      # a dimension of one space shows no number


def _entities(text: str):
    """The entities in model/paper space as (type, tags), the blocks by name, $INSUNITS, DIMLFAC by
    dimension style, and whether the file has its end mark."""
    seen = ended = False
    section, want_name, var, insunits = None, False, None, None
    found, cur = {"ENTITIES": [], "BLOCKS": [], "TABLES": []}, None
    for code, val in _pairs(text):
        if want_name:
            want_name = False
            if code == 2:
                section = val
                continue
        if code == 0:
            cur = None
            if val == "SECTION":
                want_name = seen = True
            elif val == "ENDSEC":
                section = None
            elif val == "EOF":
                ended = True
                break
            elif section in found:
                cur = (val, [])
                found[section].append(cur)
            continue
        if section == "HEADER":
            if code == 9:
                var = val
            elif var == "$INSUNITS" and code == 70:
                insunits = int(_num(val))
        elif cur is not None:
            cur[1].append((code, val))
    if not seen:
        raise ValueError("Not a DXF file: it has no sections.")
    blocks, block = {}, None
    for kind, tags in found["BLOCKS"]:
        if kind == "BLOCK":
            block = (tags, [])
            blocks[_text(tags, 2).upper()] = block         # block names ignore case
        elif kind == "ENDBLK":
            block = None
        elif block is not None:
            block[1].append((kind, tags))
    styles = {_text(tags, 2).upper(): _get(tags, 144, 1.0) for kind, tags in found["TABLES"] if kind == "DIMSTYLE"}
    return found["ENTITIES"], blocks, insunits, styles, ended


def _num(val: str) -> float:
    """A number from the file. Python's float() also takes "nan" and "inf", which no drawing contains."""
    try:
        x = float(val)
    except ValueError:
        x = math.nan
    if not math.isfinite(x):
        raise ValueError(f"Damaged file: {val[:20]!r} where a number should be.")
    return x


def _get(tags, code, default=0.0):
    for c, v in tags:
        if c == code:
            return _num(v)
    return default


def _text(tags, code) -> str:
    for c, v in tags:
        if c == code:
            return v
    return ""


def _override(tags, var):
    """A setting that this one dimension has instead of its style's, or None. The extended data holds
    them as number, value, number, value between braces, under ACAD and DSTYLE."""
    app, reading, name = "", False, None
    for c, v in tags:
        if c == 1001:
            app, reading = v.upper(), False
        elif app == "ACAD" and c == 1000 and v.upper() == "DSTYLE":
            reading, name = True, None
        elif reading and c == 1002:
            reading, name = v == "{", None
        elif reading and name is None:
            name = v
        elif reading:
            if name == str(var):
                return _num(v)
            name = None
    return None


# An affine map (a, b, c, d, e, f) takes (x, y) to (a x + c y + e, b x + d y + f).

def _apply(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _compose(m, n):
    """The map that does n first, then m."""
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1], m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


FLIP = (-1.0, 0.0, 0.0, 1.0, 0.0, 0.0)         # an extrusion of (0, 0, -1): the plane seen from below


class _Reader:
    def __init__(self, blocks, styles):
        self.styles, self.dimensions = styles, []
        self.blocks, self.edges, self.counts, self.skipped = blocks, [], {}, {}
        self.curves = self.expanded = 0

    def skip(self, reason):
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def count(self, kind):
        self.counts[kind] = self.counts.get(kind, 0) + 1

    def expand(self):
        self.expanded += 1
        if self.expanded > MAX_EXPANDED:
            raise ValueError(f"The blocks in this file expand to more than {MAX_EXPANDED} entities.")

    def add_curve(self, edges):
        """Edges fitted to one curve. A single edge is as good as one that was drawn that way."""
        if len(edges) > 1:
            self.curves += 1
            for e in edges:
                e.curve = self.curves
        self.edges.extend(edges)

    def walk(self, ents, m, stack=()):
        """Convert entities, with m from their coordinates to mm. stack: the blocks we are inside."""
        i = 0
        while i < len(ents):
            kind, tags = ents[i]
            i += 1
            if stack:
                self.expand()
            if kind in ("VERTEX", "SEQEND") or (stack and kind == "ATTDEF"):    # a template, never drawn
                continue
            verts = []
            if kind == "POLYLINE":                 # old style: the vertices follow as separate entities
                while i < len(ents) and ents[i][0] == "VERTEX":
                    vt = ents[i][1]
                    verts.append((_get(vt, 10), _get(vt, 20), _get(vt, 42), int(_get(vt, 70))))
                    i += 1
            self.entity(kind, tags, verts, m, stack)

    def entity(self, kind, tags, verts, m, stack):
        if kind == "POLYLINE" and int(_get(tags, 70)) & (8 | 16 | 64):   # 3D polyline, polygon mesh, polyface mesh
            return self.skip("3D POLYLINE")
        if kind == "DIMENSION" and not stack:
            return self.dimension(tags, m)
        if kind not in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "ELLIPSE", "SPLINE", "INSERT"):
            return self.skip(kind)
        if int(_get(tags, 67)) == 1:
            return self.skip("paper space")
        if int(_get(tags, 60)) == 1:               # e.g. the unused states of a dynamic block
            return self.skip("invisible")
        # LINE, ELLIPSE and SPLINE are in world coordinates; the others in the plane of their extrusion
        if kind not in ("LINE", "SPLINE") and (abs(_get(tags, 210)) > 1e-9 or abs(_get(tags, 220)) > 1e-9):
            return self.skip("not in the XY plane")
        below = _get(tags, 230, 1.0) < 0
        if below and kind not in ("LINE", "ELLIPSE", "SPLINE"):
            m = _compose(m, FLIP)

        if kind == "INSERT":
            return self.insert(tags, m, stack)
        if kind == "SPLINE":
            return self.spline(tags, m)
        if kind == "ELLIPSE":
            return self.ellipse(tags, m, below)
        if kind in ("ARC", "CIRCLE") and _get(tags, 40) < 0:
            return self.skip(f"{kind} with a negative radius")
        self.count(kind)
        if kind == "LINE":
            self.edges.append(line(*_apply(m, _get(tags, 10), _get(tags, 20)), *_apply(m, _get(tags, 11), _get(tags, 21))))
        elif kind in ("ARC", "CIRCLE"):
            if kind == "CIRCLE":
                a0, sw = 0.0, TAU
            else:
                d0, d1 = _get(tags, 50), _get(tags, 51)
                sw_deg = (d1 - d0) % 360.0
                if sw_deg == 0 or (sw_deg < 1e-6 and abs(d1 - d0) > 1):      # a full turn, give or take the digits
                    sw_deg = 360.0
                a0, sw = math.radians(d0 % 360.0), math.radians(sw_deg)
            r = _get(tags, 40)
            self.add_curve(conic(_compose(m, (r, 0.0, 0.0, r, _get(tags, 10), _get(tags, 20))), a0, sw, kind))
        elif kind == "LWPOLYLINE":
            pts = []
            for c, v in tags:
                if c == 10:
                    pts.append([_num(v), 0.0, 0.0])
                elif c == 20 and pts:
                    pts[-1][1] = _num(v)
                elif c == 42 and pts:
                    pts[-1][2] = _num(v)
            self.polyline(pts, bool(int(_get(tags, 70)) & 1), m, kind)
        else:
            pts = [(x, y, b) for x, y, b, f in verts if not f & 16]          # drop spline frame points
            self.polyline(pts, bool(int(_get(tags, 70)) & 1), m, kind)

    def dimension(self, tags, m):
        if int(_get(tags, 67)) == 1:
            return self.skip("paper space")
        if int(_get(tags, 60)) == 1:
            return self.skip("invisible")
        kind = int(_get(tags, 70)) & 7
        if kind not in KINDS:
            return self.skip("angular or ordinate DIMENSION")
        if abs(_get(tags, 210)) > 1e-9 or abs(_get(tags, 220)) > 1e-9:
            return self.skip("not in the XY plane")
        a, b = (13, 14) if kind < 2 else (10, 15)
        if not {a, a + 10, b, b + 10} <= {c for c, _ in tags}:
            return self.skip("DIMENSION without its points")
        dx, dy = _get(tags, b) - _get(tags, a), _get(tags, b + 10) - _get(tags, a + 10)
        turn = math.radians(_get(tags, 50))
        length = abs(dx * math.cos(turn) + dy * math.sin(turn)) if kind == 0 else math.hypot(dx, dy)
        x, y = _get(tags, 10), _get(tags, 20)
        if any(c == 11 for c, _ in tags):              # the middle of the text, in the plane of the extrusion
            x, y = _get(tags, 11) * (-1 if _get(tags, 230, 1.0) < 0 else 1), _get(tags, 21)
        elif kind < 2 and length > 0:                  # no text: the middle of the dimension line
            ux, uy = (math.cos(turn), math.sin(turn)) if kind == 0 else (dx / length, dy / length)
            t = (_get(tags, a) + dx / 2 - x) * ux + (_get(tags, a + 10) + dy / 2 - y) * uy
            x, y = x + t * ux, y + t * uy
        x, y = _apply(m, x, y)
        if not max(length, abs(x), abs(y)) <= MAX_COORD:
            raise ValueError(FAR)
        factor = _override(tags, 144)
        if factor is None:
            factor = self.styles.get(_text(tags, 3).upper(), 1.0)
        if not 1e-6 <= factor <= 1e6:                  # a negative factor only counts in paper space
            factor = 1.0
        text = next((v for c, v in tags if c == 1), "")
        self.dimensions.append(Dimension(KINDS[kind], length, factor, text, x, y))

    def polyline(self, pts, closed, m, kind):
        n, sim = len(pts), similarity(m)
        for k in range(n if closed else n - 1):
            (x0, y0, b), (x1, y1, _) = pts[k], pts[(k + 1) % n]
            if b == 0 or sim or (x0 == x1 and y0 == y1):
                self.edges.append(bulge_edge(*_apply(m, x0, y0), *_apply(m, x1, y1), b * (sim or 1), kind))
            else:                                  # an arc stretched into a piece of an ellipse
                e = bulge_edge(x0, y0, x1, y1, b, kind)
                self.add_curve(conic(_compose(m, (e.r, 0.0, 0.0, e.r, e.cx, e.cy)), e.a0, e.sweep, kind))

    def ellipse(self, tags, m, below):
        ux, uy, ratio = _get(tags, 11), _get(tags, 21), _get(tags, 40, 1.0)
        if abs(_get(tags, 31)) > 1e-9 * math.hypot(ux, uy):
            return self.skip("not in the XY plane")
        self.count("ELLIPSE")
        t0, t1 = _get(tags, 41, 0.0), _get(tags, 42, TAU)
        sw = (t1 - t0) % TAU
        if sw == 0 or (sw < 1e-5 and abs(t1 - t0) > 1):      # 0 to 2 pi, give or take the digits in the file
            sw = TAU
        k = -ratio if below else ratio             # minor axis = extrusion x major axis x ratio
        self.add_curve(conic(_compose(m, (ux, uy, -uy * k, ux * k, _get(tags, 10), _get(tags, 20))), t0 % TAU, sw, "ELLIPSE"))

    def spline(self, tags, m):
        pts, zs = [], []
        for c, v in tags:
            if c == 10:
                pts.append([_num(v), 0.0])
            elif c == 20 and pts:
                pts[-1][1] = _num(v)
            elif c == 30:
                zs.append(_num(v))
        if not pts:                                # only fit points: the curve between them is up to the CAD program
            return self.skip("SPLINE without control points")
        if zs and max(zs) - min(zs) > 1e-6:
            return self.skip("not in the XY plane")
        knots, weights = [_num(v) for c, v in tags if c == 40], [_num(v) for c, v in tags if c == 41]
        edges = spline([_apply(m, x, y) for x, y in pts], int(_get(tags, 71)), knots, weights)
        if edges is None:
            return self.skip("damaged SPLINE")
        self.count("SPLINE")
        self.add_curve(edges)

    def insert(self, tags, m, stack):
        name = _text(tags, 2).upper()
        if name not in self.blocks:
            return self.skip("INSERT without its block")
        head, ents = self.blocks[name]
        if int(_get(head, 70)) & (4 | 8):
            return self.skip("external reference")
        if name in stack or len(stack) >= MAX_NESTING:
            return self.skip("INSERT of a block inside itself")
        sx, sy = _get(tags, 41, 1.0), _get(tags, 42, 1.0)
        if sx == 0 or sy == 0:
            return self.skip("INSERT with zero scale")
        self.count("INSERT")
        a = math.radians(_get(tags, 50))
        c, s = math.cos(a), math.sin(a)
        place = _compose(m, (c, s, -s, c, _get(tags, 10), _get(tags, 20)))
        bx, by = _get(head, 10), _get(head, 20)
        for row in range(max(1, int(_get(tags, 71, 1)))):                    # an array turns with the block
            for col in range(max(1, int(_get(tags, 70, 1)))):                # but its spacing isn't scaled
                self.expand()
                self.walk(ents, _compose(place, (sx, 0.0, 0.0, sy, col * _get(tags, 44) - sx * bx, row * _get(tags, 45) - sy * by)),
                          stack + (name,))


def read_dxf(data: bytes | str) -> Drawing:
    """Parse DXF content (bytes or text) into a Drawing with all coordinates in mm."""
    if isinstance(data, bytes):
        if data.startswith(b"AutoCAD Binary DXF"):
            raise ValueError("Binary DXF is not supported; save the file as ASCII DXF.")
        text = data.decode("utf-8", errors="replace")
    else:
        text = data
    if not text.strip():
        raise ValueError("Not a DXF file: it is empty.")
    ents, blocks, insunits, styles, ended = _entities(text)
    notes = []
    if insunits in UNITS:
        units, scale = UNITS[insunits]
    else:
        units, scale = "mm", 1.0
        notes.append("The file doesn't say which units it uses ($INSUNITS); millimetres assumed."
                     if insunits in (None, 0) else f"Unusual units code $INSUNITS = {insunits}; millimetres assumed.")
    r = _Reader(blocks, styles)
    r.walk(ents, (scale, 0.0, 0.0, scale, 0.0, 0.0))
    # an arc between two near points can still go a long way round, so its length counts too
    if any(not abs(v) <= MAX_COORD for e in r.edges for v in (e.x0, e.y0, e.x1, e.y1, e.length / 10)):
        raise ValueError(FAR)
    return Drawing(r.edges, units, scale, r.counts, r.skipped, notes, r.dimensions, ended)
