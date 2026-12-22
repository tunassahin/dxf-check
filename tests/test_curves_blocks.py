"""Ellipses, splines and blocks. The references are closed formulas, ezdxf's own B-spline
evaluation, and ezdxf's own explosion of the same blocks."""

import io
import math
import random

import ezdxf
import pytest
from ezdxf.math import BSpline

from dxfcheck import Settings, check, read_dxf
from dxfcheck.check import _pt_seg

PI = math.pi


def text(doc, units=4):
    doc.header["$INSUNITS"] = units
    s = io.StringIO()
    doc.write(s)
    return s.getvalue()


def new(build=None, version="R2010"):
    doc = ezdxf.new(version)
    if build:
        build(doc.modelspace())
    return doc


def run(doc, units=4, **kw):
    return check(read_dxf(text(doc, units)), Settings(**{"thickness": 1, **kw}))


def rect(m, x, y, w, h):
    m.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)


def to_edges(edges, x, y):
    """Distance from a point to the nearest line or arc."""
    best = math.inf
    for e in edges:
        d = _pt_seg(x, y, e.x0, e.y0, e.x1, e.y1)[0]
        if e.kind == "arc":
            t = ((math.atan2(y - e.cy, x - e.cx) - e.a0) * math.copysign(1, e.sweep)) % (2 * PI)
            ends = min(math.hypot(x - e.x0, y - e.y0), math.hypot(x - e.x1, y - e.y1))
            d = min(ends, abs(math.hypot(x - e.cx, y - e.cy) - e.r)) if t <= abs(e.sweep) else ends
        best = min(best, d)
    return best


def no_kinks(edges, tol=1e-5):
    """Neighbouring edges join end to start and leave in the direction they arrive in."""
    def direction(e, end):
        if e.kind == "line":
            return math.atan2(e.y1 - e.y0, e.x1 - e.x0)
        return e.a0 + (e.sweep if end else 0) + math.copysign(PI / 2, e.sweep)
    for e, f in zip(edges, edges[1:]):
        assert (e.x1, e.y1) == pytest.approx((f.x0, f.y0), abs=1e-9)
        assert abs(math.remainder(direction(e, True) - direction(f, False), 2 * PI)) < tol


# ------------------------------------------------------------------ ellipses

@pytest.mark.parametrize("a,ratio", [(40, 0.5), (3, 0.9), (200, 0.1), (25, 0.02)])
def test_ellipse_area_perimeter_and_bbox(a, ratio):
    t = 0.7
    rep = run(new(lambda m: m.add_ellipse((5, -3), (a * math.cos(t), a * math.sin(t)), ratio)))
    b = a * ratio
    n = 20000                                       # the trapezoidal rule converges very fast on a closed curve
    perimeter = 2 * PI / n * sum(math.hypot(a * math.sin(2 * PI * k / n), b * math.cos(2 * PI * k / n)) for k in range(n))
    c = rep.contours[0]
    assert rep.entities == {"ELLIPSE": 1} and c.closed and rep.parts and len(rep.contours) == 1
    assert abs(c.area) == pytest.approx(PI * a * b, abs=0.001 * perimeter)
    assert c.length == pytest.approx(perimeter, rel=1e-5)
    ex, ey = math.hypot(a * math.cos(t), b * math.sin(t)), math.hypot(a * math.sin(t), b * math.cos(t))
    assert c.bbox == pytest.approx((5 - ex, -3 - ey, 5 + ex, -3 + ey), abs=0.0011)


def test_ellipse_with_ratio_one_is_a_circle():
    c = run(new(lambda m: m.add_ellipse((0, 0), (10, 0), 1)), thickness=1).contours[0]
    assert len(c.edges) == 1 and c.length == pytest.approx(20 * PI, rel=1e-12)


def test_elliptical_arc_ends_and_direction():
    for ez in (1, -1):
        doc = new(lambda m: m.add_ellipse((1, 2), (30, 10), 0.4, 0.5, 4.0, dxfattribs={"extrusion": (0, 0, ez)}))
        e = doc.modelspace()[0]
        edges = read_dxf(text(doc)).edges
        p, q = e.start_point, e.end_point
        assert (edges[0].x0, edges[0].y0, edges[-1].x1, edges[-1].y1) == pytest.approx((p.x, p.y, q.x, q.y))
        for v in e.vertices([0.5 + 3.5 * k / 400 for k in range(401)]):
            assert to_edges(edges, v.x, v.y) < 0.0011
        no_kinks(edges)


def test_a_full_ellipse_written_with_few_digits_stays_closed():
    for end in ("6.283185", "6.283186", "6.28318530718"):
        doc = text(new(lambda m: m.add_ellipse((0, 0), (20, 0), 0.5)))
        assert "6.283185307179586" in doc
        rep = check(read_dxf(doc.replace("6.283185307179586", end)))
        assert len(rep.parts) == 1 and rep.issues == []


# ------------------------------------------------------------------ splines

def random_spline(rng):
    n, p = rng.randint(4, 12), rng.randint(2, 5)
    n = max(n, p + 1)
    pts = [(rng.uniform(0, 200), rng.uniform(0, 200)) for _ in range(n)]
    weights = [rng.uniform(0.3, 3) for _ in range(n)] if rng.random() < 0.5 else None
    knots = None
    if rng.random() < 0.5:                         # uneven knots, some of them double
        inner = sorted(rng.uniform(0, 10) for _ in range(n - p - 1))
        if p > 2 and len(inner) > 1 and rng.random() < 0.5:
            inner[1] = inner[0]
        knots = [0.0] * (p + 1) + inner + [10.0] * (p + 1)
    return BSpline(pts, order=p + 1, knots=knots, weights=weights)


def add(m, s):
    m.add_spline(dxfattribs={}).apply_construction_tool(s)


def test_random_splines_stay_within_a_thousandth_of_ezdxf():
    rng = random.Random(11)
    for _ in range(60):
        s = random_spline(rng)
        d = read_dxf(text(new(lambda m: add(m, s))))
        assert d.entities == {"SPLINE": 1}
        for v in s.points([s.max_t * k / 300 for k in range(301)]):
            assert to_edges(d.edges, v.x, v.y) < 0.00105
        assert len(d.edges) < 600


def test_smooth_spline_has_no_kinks():
    s = BSpline([(0, 0), (30, 60), (80, -40), (120, 50), (160, 0)], order=4)
    edges = read_dxf(text(new(lambda m: add(m, s)))).edges
    no_kinks(edges)
    assert {e.kind for e in edges} == {"arc"} and len(edges) < 120


def test_closed_periodic_spline_is_a_part():
    pts = [(50 * math.cos(2 * PI * k / 8) * (1 + 0.3 * (k % 2)), 50 * math.sin(2 * PI * k / 8)) for k in range(8)]
    doc = new(lambda m: m.add_spline().set_closed([(x, y, 0) for x, y in pts]))
    s = doc.modelspace()[0].construction_tool()
    k0, k1 = s.knots()[3], s.knots()[len(s.control_points)]
    P = [s.point(k0 + (k1 - k0) * k / 20000) for k in range(20000)]
    area = 0.5 * abs(sum(p.x * q.y - q.x * p.y for p, q in zip(P, P[1:] + P[:1])))
    rep = run(doc)
    assert rep.issues == [] and len(rep.parts) == 1
    assert rep.parts[0]["area"] == pytest.approx(area, rel=1e-5)


def test_circle_exported_as_a_spline_is_one_circle_again():
    w = math.sqrt(0.5)
    pts = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0)]
    s = BSpline([(20 + 1.4 * x, 20 + 1.4 * y) for x, y in pts], order=3, knots=[0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 4],
                weights=[1, w] * 4 + [1])
    rep = run(new(lambda m: (rect(m, 0, 0, 40, 40), add(m, s))), thickness=3)
    (hole,) = [c for c in rep.contours if c.role == "hole"]
    assert len(hole.edges) == 1 and hole.size == pytest.approx(2.8, abs=1e-6)
    assert "2.8 mm diameter" in rep.issues[0].message


def test_corners_cusps_and_straight_splines():
    # degree 1 is a polygon; a cubic with collinear points is one line; a cusp and a loop still come out
    tri = run(new(lambda m: add(m, BSpline([(0, 0), (30, 0), (0, 40), (0, 0)], order=2))))
    assert tri.parts[0]["area"] == pytest.approx(600) and tri.cut_length == pytest.approx(120)
    straight = read_dxf(text(new(lambda m: add(m, BSpline([(0, 0), (5, 5), (20, 20), (30, 30)], order=4))))).edges
    assert [e.kind for e in straight] == ["line"]
    for pts in ([(0, 0), (40, 40), (0, 40), (40, 0)], [(0, 0), (60, 40), (-20, 40), (40, 0)], [(0, 0), (0, 0), (30, 30), (30, 30)]):
        s = BSpline(pts, order=4)
        edges = read_dxf(text(new(lambda m: add(m, s)))).edges
        for v in s.points([s.max_t * k / 300 for k in range(301)]):
            assert to_edges(edges, v.x, v.y) < 0.006
        assert all(e.length > 0.01 for e in edges)


def test_dense_spline_leaves_no_gap():
    """Hundreds of control points a few microns apart: the pieces are merged, not dropped."""
    pts = [(10 * math.cos(2 * PI * k / 12000), 10 * math.sin(2 * PI * k / 12000)) for k in range(3001)]
    rep = run(new(lambda m: (add(m, BSpline(pts, order=4)), m.add_line((0, 10), (0, 0)), m.add_line((0, 0), (10, 0)))))
    assert rep.issues == [] and rep.parts[0]["area"] == pytest.approx(25 * PI, rel=1e-3)


def test_a_curve_drawn_twice_is_one_issue():
    s = BSpline([(0, 0), (30, 60), (80, -40), (120, 50)], order=4)
    rep = run(new(lambda m: (add(m, s), add(m, s), add(m, s.reverse()), m.add_ellipse((60, 200), (30, 0), 0.5),
                             m.add_ellipse((60, 200), (30, 0), 0.5))))
    assert [i.kind for i in rep.issues] == ["open", "duplicate", "duplicate", "duplicate"]
    once = run(new(lambda m: (add(m, s), m.add_ellipse((60, 200), (30, 0), 0.5))))
    assert rep.cut_length == pytest.approx(once.cut_length)
    assert f"({once.contours[0].length:.0f} mm)" in rep.issues[1].message


def test_spline_data_that_does_not_fit_is_reported():
    good = text(new(lambda m: add(m, BSpline([(0, 0), (30, 60), (80, -40), (120, 50)], order=4))))
    assert read_dxf(good).entities == {"SPLINE": 1}
    head, tail = good.split("\nSPLINE\n")
    bad = head + "\nSPLINE\n" + tail.replace(" 71\n3\n", " 71\n4\n", 1)
    assert bad != head + "\nSPLINE\n" + tail
    assert read_dxf(bad).skipped == {"damaged SPLINE": 1}
    d = read_dxf(text(new(lambda m: add(m, BSpline([(0, 0, 0), (30, 60, 5), (80, -40, 9), (120, 50, 0)], order=4)))))
    assert d.skipped == {"not in the XY plane": 1} and d.edges == []


# ------------------------------------------------------------------ blocks

def bracket_block(doc, name="PART", base=(3, 2)):
    b = doc.blocks.new(name, base_point=base)
    k = math.tan(PI / 8)
    b.add_lwpolyline([(5, 0, 0), (55, 0, k), (60, 5, 0), (60, 30, 0), (0, 30, 0), (0, 5, k)], format="xyb", close=True)
    b.add_circle((15, 15), 4)
    b.add_line((30, 11), (45, 11))
    b.add_arc((45, 15), 4, -90, 90)
    b.add_line((45, 19), (30, 19))
    b.add_arc((30, 15), 4, 90, 270)
    b.add_ellipse((22, 24), (3, 1), 0.5)
    return b


def exploded(doc):
    """The same drawing with every INSERT exploded by ezdxf."""
    msp = doc.modelspace()
    while inserts := msp.query("INSERT"):
        for i in inserts:
            i.explode()
    return doc


def same(a, b, rel=1e-6):
    assert len(a.contours) == len(b.contours) and len(a.parts) == len(b.parts)
    assert a.cut_length == pytest.approx(b.cut_length, rel=rel)
    assert sorted(p["area"] for p in a.parts) == pytest.approx(sorted(p["area"] for p in b.parts), rel=rel)
    assert a.bbox == pytest.approx(b.bbox, abs=0.002)
    key = lambda c: (round(c.bbox[0], 1), round(c.bbox[1], 1), c.length)
    for c, d in zip(sorted(a.contours, key=key), sorted(b.contours, key=key)):
        assert c.bbox == pytest.approx(d.bbox, abs=0.002) and c.role == d.role


def test_inserts_match_ezdxf_explode():
    rng = random.Random(5)
    for n in range(40):
        doc = new()
        bracket_block(doc)
        sx, sy = rng.uniform(0.5, 2), rng.uniform(0.5, 2)
        if n % 2:                                  # half of them keep circles round
            sy = sx
        attr = {"xscale": sx * rng.choice([1, -1]), "yscale": sy * rng.choice([1, -1]), "rotation": rng.uniform(0, 360)}
        if n % 5 == 0:
            attr["extrusion"] = (0, 0, -1)
        doc.modelspace().add_blockref("PART", (rng.uniform(-99, 99), rng.uniform(-99, 99)), dxfattribs=attr)
        got = run(doc)
        assert got.entities["INSERT"] == 1 and got.skipped == {}
        same(got, run(exploded(doc)), 1e-5)


def test_scaled_block_areas_follow_the_scale():
    doc = new()
    bracket_block(doc)
    a1 = run_block(doc, 1, 1)
    assert run_block(doc, 2, 2) == pytest.approx(4 * a1, rel=1e-5)
    assert run_block(doc, 3, 0.5) == pytest.approx(1.5 * a1, rel=1e-5)
    assert run_block(doc, -1, 1) == pytest.approx(a1, rel=1e-9)


def run_block(doc, sx, sy):
    m = doc.modelspace()
    m.delete_all_entities()
    m.add_blockref("PART", (7, 9), dxfattribs={"xscale": sx, "yscale": sy, "rotation": 33})
    return run(doc).parts[0]["area"]


def test_nested_blocks_and_arrays():
    doc = new()
    bracket_block(doc)
    outer = doc.blocks.new("PAIR")
    outer.add_blockref("PART", (0, 0))
    outer.add_blockref("part", (0, 80), dxfattribs={"rotation": 20, "xscale": -1})      # names ignore case
    doc.modelspace().add_blockref("PAIR", (10, 10), dxfattribs={"rotation": 30, "xscale": 1.5, "yscale": 1.5, "row_count": 2,
                                  "column_count": 3, "row_spacing": 300, "column_spacing": 200})
    rep = run(doc)
    assert rep.entities["INSERT"] == 1 + 6 * 2 and len(rep.parts) == 12 and rep.issues == []
    ref = new()
    bracket_block(ref)
    outer = ref.blocks.new("PAIR")
    outer.add_blockref("PART", (0, 0))
    outer.add_blockref("PART", (0, 80), dxfattribs={"rotation": 20, "xscale": -1})
    c, s = math.cos(PI / 6), math.sin(PI / 6)
    for i in range(3):
        for j in range(2):
            x, y = 200 * i, 300 * j
            ref.modelspace().add_blockref("PAIR", (10 + c * x - s * y, 10 + s * x + c * y),
                                          dxfattribs={"rotation": 30, "xscale": 1.5, "yscale": 1.5})
    same(rep, run(exploded(ref)), 1e-5)


@pytest.mark.parametrize("version,units,mm", [("R12", 4, 1), ("R2000", 1, 25.4), ("R2010", 5, 10)])
def test_blocks_in_other_versions_and_units(version, units, mm):
    doc = new(version=version)
    b = doc.blocks.new("HOLE")
    b.add_circle((0, 0), 0.25)
    b.add_polyline2d([(1, 0), (2, 0), (2, 1), (1, 1)], close=True)
    doc.modelspace().add_blockref("HOLE", (1, 1), dxfattribs={"xscale": 2, "yscale": 2})
    rep = run(doc, units)
    assert sorted(p["area"] for p in rep.parts) == pytest.approx(sorted([PI * 0.25 * mm**2, 4 * mm**2]))


def test_what_a_block_cannot_give_is_reported():
    doc = new()
    b = doc.blocks.new("A")
    b.add_circle((0, 0), 5)
    b.add_circle((0, 0), 9, dxfattribs={"invisible": 1})
    b.add_text("note")
    b.add_attdef("TAG", (0, 0))
    b.add_blockref("A", (20, 0))                    # itself
    m = doc.modelspace()
    m.add_blockref("A", (0, 0))
    m.add_blockref("MISSING", (0, 0))
    m.add_blockref("A", (50, 0), dxfattribs={"extrusion": (0, 1, 0)})
    rep = run(doc)
    assert rep.entities == {"INSERT": 1, "CIRCLE": 1}
    assert rep.skipped == {"invisible": 1, "TEXT": 1, "INSERT of a block inside itself": 1, "INSERT without its block": 1,
                           "not in the XY plane": 1}


def test_blocks_that_explode_without_end_are_refused():
    doc = new()
    doc.blocks.new("B0").add_point((0, 0))
    for k in range(1, 12):
        b = doc.blocks.new(f"B{k}")
        for j in range(10):
            b.add_blockref(f"B{k - 1}", (j, 0))
    doc.modelspace().add_blockref("B11", (0, 0))
    with pytest.raises(ValueError, match="expand"):
        run(doc)


def test_cover_plate_example():
    from pathlib import Path
    data = (Path(__file__).parents[1] / "examples" / "cover.dxf").read_bytes()
    rep = check(read_dxf(data), Settings(thickness=2))
    assert rep.entities["INSERT"] == 5 and rep.entities["SPLINE"] == rep.entities["ELLIPSE"] == 1
    assert rep.issues == [] and len(rep.parts) == 1 and len(rep.parts[0]["holes"]) == 1 + 5 + 4
