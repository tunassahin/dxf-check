import math
import random

import ezdxf
import pytest

from dxfcheck import FEEDS, Settings, check, feed_for, read_dxf

PI = math.pi


def dxf(build, version="R2010", units=4):
    """Build a drawing with ezdxf (an independent writer) and return its bytes."""
    doc = ezdxf.new(version)
    if units is not None:
        doc.header["$INSUNITS"] = units
    build(doc.modelspace())
    from io import StringIO
    s = StringIO()
    doc.write(s)
    return s.getvalue().encode()


def run(data, **kw):
    return check(read_dxf(data), Settings(**kw))


def kinds(rep):
    return sorted(i.kind for i in rep.issues)


def rounded_rect(msp, w, h, r, x=0.0, y=0.0):
    b = math.tan(PI / 8)                        # bulge of a 90 degree arc
    msp.add_lwpolyline([(x + r, y, 0), (x + w - r, y, b), (x + w, y + r, 0), (x + w, y + h - r, b),
                        (x + w - r, y + h, 0), (x + r, y + h, b), (x, y + h - r, 0), (x, y + r, b)],
                       format="xyb", close=True)


# ------------------------------------------------------------------ exact geometry

def test_plate_with_holes_exact_area_length_and_bbox():
    def b(m):
        m.add_lwpolyline([(0, 0), (120, 0), (120, 80), (0, 80)], close=True)
        for x in (20, 60, 100):
            m.add_circle((x, 40), 6)
    rep = run(dxf(b), thickness=3)
    assert rep.issues == []
    assert len(rep.parts) == 1 and len(rep.parts[0]["holes"]) == 3
    assert rep.parts[0]["area"] == pytest.approx(120 * 80 - 3 * PI * 36, rel=1e-12)
    assert rep.cut_length == pytest.approx(2 * (120 + 80) + 3 * 2 * PI * 6, rel=1e-12)
    assert rep.bbox == pytest.approx((0, 0, 120, 80))
    assert all(rep.contours[k].size == pytest.approx(12) for k in rep.parts[0]["holes"])


def test_bulge_arcs_rounded_rectangle():
    w, h, r = 90.0, 50.0, 8.0
    rep = run(dxf(lambda m: rounded_rect(m, w, h, r)))
    c = rep.contours[0]
    assert c.closed and len(c.edges) == 8
    assert abs(c.area) == pytest.approx(w * h - (4 - PI) * r * r, rel=1e-12)
    assert c.length == pytest.approx(2 * (w + h) - 8 * r + 2 * PI * r, rel=1e-12)
    assert rep.bbox == pytest.approx((0, 0, w, h), abs=1e-12)


def test_negative_bulge_and_semicircle_slot():
    # a stadium slot drawn clockwise with bulge -1 (half circles): area and length are known
    L, r = 40.0, 5.0
    rep = run(dxf(lambda m: m.add_lwpolyline([(0, 0, -1), (0, 2 * r, 0), (L, 2 * r, -1), (L, 0, 0)],
                                             format="xyb", close=True)))
    c = rep.contours[0]
    assert c.area < 0                                   # clockwise
    assert abs(c.area) == pytest.approx(L * 2 * r + PI * r * r, rel=1e-12)
    assert c.length == pytest.approx(2 * L + 2 * PI * r, rel=1e-12)
    assert rep.bbox == pytest.approx((-r, 0, L + r, 2 * r), abs=1e-12)


def test_lines_and_arcs_join_like_a_polyline():
    L, r = 40.0, 5.0

    def b(m):
        m.add_line((0, 0), (L, 0))
        m.add_arc((L, r), r, -90, 90)
        m.add_line((L, 2 * r), (0, 2 * r))
        m.add_arc((0, r), r, 90, 270)
    rep = run(dxf(b))
    assert len(rep.contours) == 1 and rep.contours[0].closed
    assert abs(rep.contours[0].area) == pytest.approx(L * 2 * r + PI * r * r, rel=1e-12)


def test_bulges_match_ezdxf_bulge_to_arc():
    # independent check of the bulge geometry: ezdxf converts the same bulges to arcs itself,
    # and the area is then integrated numerically from its arcs (ezdxf's own flattening goes
    # through cubic Beziers, about 1e-4 off for a half circle, so it can't serve as the reference)
    from ezdxf.math import bulge_to_arc
    rng = random.Random(7)
    for _ in range(20):
        n = rng.randint(3, 7)
        pts = []
        for k in range(n):
            a = 2 * PI * (k + rng.uniform(0.1, 0.4)) / n
            rr = rng.uniform(30, 60)
            pts.append((rr * math.cos(a), rr * math.sin(a), rng.choice([0, rng.uniform(-0.6, 0.6)])))
        dense = []
        for (x0, y0, bl), (x1, y1, _) in zip(pts, pts[1:] + pts[:1]):
            if bl == 0:
                dense.append((x0, y0))
                continue
            c, a0, a1, r = bulge_to_arc((x0, y0), (x1, y1), bl)      # CCW from a0 to a1
            sw = (a1 - a0) % (2 * PI)
            ts = [a0 + sw * k / 20000 for k in range(20000)]
            arc_pts = [(c.x + r * math.cos(t), c.y + r * math.sin(t)) for t in ts]
            dense += arc_pts if bl > 0 else [(x0, y0)] + arc_pts[:0:-1]
        ref = 0.5 * abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(dense, dense[1:] + dense[:1])))
        rep = run(dxf(lambda m: m.add_lwpolyline(pts, format="xyb", close=True)))
        assert abs(rep.contours[0].area) == pytest.approx(ref, rel=1e-7)


def test_arc_bounding_box_uses_the_extremes_it_passes():
    rep = run(dxf(lambda m: m.add_arc((0, 0), 10, 30, 200)))
    assert rep.bbox == pytest.approx((-10, 10 * math.sin(math.radians(200)), 10 * math.cos(math.radians(30)), 10))


def test_moving_and_rotating_changes_nothing():
    rng = random.Random(3)
    base = None
    for _ in range(10):
        a, dx, dy = rng.uniform(0, 2 * PI), rng.uniform(-500, 500), rng.uniform(-500, 500)
        c, s = math.cos(a), math.sin(a)
        T = lambda x, y: (dx + c * x - s * y, dy + s * x + c * y)

        def b(m):
            m.add_lwpolyline([T(0, 0), T(70, 0), T(70, 40), T(0, 40)], close=True)
            m.add_circle(T(20, 20), 4)
            m.add_arc(T(50, 20), 6, math.degrees(a), math.degrees(a) + 180)
            m.add_line(T(44, 20), T(56, 20))
        rep = run(dxf(b))
        key = (rep.parts[0]["area"], rep.cut_length, len(rep.contours))
        if base is None:
            base = key
        assert key == pytest.approx(base, rel=1e-9)


# ------------------------------------------------------------------ reading

def test_inch_drawing_is_scaled_to_mm():
    rep = run(dxf(lambda m: m.add_circle((0, 0), 0.5), units=1))
    assert rep.units == "inch"
    assert rep.cut_length == pytest.approx(PI * 25.4, rel=1e-12)


def test_old_polyline_reads_like_lwpolyline():
    b = math.tan(PI / 8)
    pts = [(10, 0, 0), (60, 0, b), (70, 10, 0), (70, 30, 0), (0, 30, 0), (0, 0, 0)]
    new = run(dxf(lambda m: m.add_lwpolyline(pts, format="xyb", close=True)))
    old = run(dxf(lambda m: m.add_polyline2d([p[:2] for p in pts], close=True).vertices[1].dxf.set("bulge", b),
                  version="R12"))
    assert old.entities == {"POLYLINE": 1}
    assert old.contours[0].area == pytest.approx(new.contours[0].area, rel=1e-12)
    assert old.cut_length == pytest.approx(new.cut_length, rel=1e-12)


def test_mirrored_extrusion_flips_x():
    up = run(dxf(lambda m: m.add_arc((20, 5), 10, 0, 90)))
    down = run(dxf(lambda m: m.add_arc((20, 5), 10, 0, 90, dxfattribs={"extrusion": (0, 0, -1)})))
    assert down.bbox == pytest.approx((-up.bbox[2], up.bbox[1], -up.bbox[0], up.bbox[3]))


def test_hand_written_r12_file_without_header():
    text = "\n".join(["0", "SECTION", "2", "ENTITIES",
                      "0", "CIRCLE", "8", "0", "10", "0.0", "20", "0.0", "40", "25.0",
                      "0", "ENDSEC", "0", "EOF", ""])
    rep = run(text)
    assert "millimetres assumed" in rep.notes[0]
    assert rep.parts[0]["area"] == pytest.approx(PI * 625)


def test_unsupported_and_paper_space_entities_are_reported():
    def b(m):
        m.add_circle((0, 0), 10)
        m.add_spline([(0, 0), (10, 10), (20, 0), (30, 5)])        # fit points only: the curve isn't in the file
        m.add_text("hello")
    data = dxf(b)
    doc = ezdxf.read(__import__("io").StringIO(data.decode()))
    doc.paperspace().add_circle((0, 0), 3)
    from io import StringIO
    s = StringIO()
    doc.write(s)
    rep = run(s.getvalue().encode())
    assert rep.skipped == {"SPLINE without control points": 1, "TEXT": 1, "paper space": 1}
    assert kinds(rep).count("unsupported") == 3 and rep.entities == {"CIRCLE": 1}


def test_not_a_dxf():
    with pytest.raises(ValueError, match="ASCII DXF"):
        read_dxf(b"hello\nworld\n")
    with pytest.raises(ValueError, match="Binary"):
        read_dxf(b"AutoCAD Binary DXF\r\n\x1a\x00")


# ------------------------------------------------------------------ problems it should find

def test_open_contour_and_its_gap():
    def b(m):
        m.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30), (0, 0.4)])      # not closed: 0.4 mm gap
    rep = run(dxf(b))
    assert kinds(rep) == ["open"]
    assert "0.4 mm apart" in rep.issues[0].message and "meant to be closed" in rep.issues[0].message
    assert rep.parts == []


def test_gap_within_tolerance_is_joined():
    rep = run(dxf(lambda m: m.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30), (0, 0.004)])))
    assert rep.issues == [] and rep.contours[0].closed


def test_duplicate_line_is_dropped_and_part_still_closes():
    def b(m):
        m.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True)
        m.add_line((50, 0), (0, 0))                     # same line, reversed
        m.add_circle((25, 15), 5)
        m.add_circle((25, 15), 5)
    rep = run(dxf(b), thickness=1)
    assert kinds(rep) == ["duplicate", "duplicate"]
    assert len(rep.parts) == 1 and rep.parts[0]["area"] == pytest.approx(1500 - 25 * PI)
    assert rep.cut_length == pytest.approx(160 + 10 * PI)       # the copies are not counted


def test_partial_overlaps():
    def b(m):
        m.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True)
        m.add_line((10, 0), (30, 0))                   # 20 mm on top of the bottom edge
        m.add_arc((80, 0), 10, 0, 120)
        m.add_arc((80, 0), 10, 90, 200)                # 30 degrees in common
    rep = run(dxf(b))
    ov = [i for i in rep.issues if i.kind == "overlap"]
    assert len(ov) == 2
    assert "20 mm" in ov[0].message
    assert f"{10 * math.radians(30):.3g} mm" in ov[1].message


def test_small_hole_threshold():
    def b(m):
        m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
        m.add_circle((15, 20), 1.49)       # 2.98 mm
        m.add_circle((45, 20), 1.5)        # 3.00 mm: allowed
    rep = run(dxf(b), thickness=3)
    assert kinds(rep) == ["small-hole"] and "2.98 mm" in rep.issues[0].message
    assert kinds(run(dxf(b), thickness=3, hole_factor=0.9)) == []


def test_non_circular_hole_uses_4A_over_P():
    def b(m):
        m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
        m.add_lwpolyline([(20, 20), (22, 20), (22, 22), (20, 22)], close=True)     # 2 mm square: 4A/P = 2
    rep = run(dxf(b), thickness=2.5)
    assert rep.contours[[c.role for c in rep.contours].index("hole")].size == pytest.approx(2)
    assert kinds(rep) == ["small-hole"]


def test_narrow_webs_between_hole_and_edge_and_between_holes():
    def b(m):
        m.add_lwpolyline([(0, 0), (100, 0), (100, 40), (0, 40)], close=True)
        m.add_circle((6.5, 20), 5)        # 1.5 mm from the left edge
        m.add_circle((50, 20), 5)
        m.add_circle((62, 20), 5)         # 2 mm from its neighbour
    rep = run(dxf(b), thickness=3)
    webs = sorted(float(i.message.split()[2]) for i in rep.issues if i.kind == "narrow-web")
    assert webs == pytest.approx([1.5, 2.0], abs=CHORD)
    assert kinds(run(dxf(b), thickness=1.4)) == []


CHORD = 0.011


def test_junction_of_three_edges():
    def b(m):
        m.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True)
        m.add_line((50, 0), (60, -10))       # a stray line hanging off a corner
    assert "junction" in kinds(run(dxf(b)))


def test_island_inside_a_hole_is_its_own_part():
    def b(m):
        m.add_lwpolyline([(0, 0), (100, 0), (100, 100), (0, 100)], close=True)
        m.add_circle((50, 50), 30)
        m.add_circle((50, 50), 10)
    rep = run(dxf(b))
    assert [c.depth for c in rep.contours] == [0, 1, 2]
    assert sorted(p["area"] for p in rep.parts) == pytest.approx(sorted([10000 - 900 * PI, 100 * PI]))


# ------------------------------------------------------------------ cutting order and time

def test_holes_are_cut_before_their_outline():
    def b(m):
        m.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True)
        m.add_lwpolyline([(120, 0), (160, 0), (160, 50), (120, 50)], close=True)
        for x in (90, 10, 50, 140):
            m.add_circle((x, 25), 4)
    rep = run(dxf(b))
    pos = {k: rep.order.index(k) for k in range(len(rep.contours))}
    for c_id, c in enumerate(rep.contours):
        if c.parent >= 0:
            assert pos[c_id] < pos[c.parent]
    # nearest first from the sheet corner: hole at x=10, then 50, then 90
    xs = [rep.contours[k].bbox[0] + 4 for k in rep.order[:3]]
    assert xs == pytest.approx([10, 50, 90])


def test_time_is_length_over_feed_plus_pierces_plus_travel():
    rep = run(dxf(lambda m: (m.add_circle((0, 0), 10), m.add_circle((100, 0), 10))), feed=3000, pierce=0.7, rapid=12000)
    # from the sheet corner (-10, -10) to the first pierce at (10, 0), then 100 mm to the next
    assert rep.travel == pytest.approx(math.sqrt(500) + 100)
    assert rep.time["cutting"] == pytest.approx(rep.cut_length / 3000 * 60)
    assert rep.time["total"] == pytest.approx(40 * PI / 50 + 2 * 0.7 + (math.sqrt(500) + 100) / 200)


def test_feed_table():
    for m, tab in FEEDS.items():
        for t, v in tab["points"]:
            assert feed_for(m, t) == pytest.approx(v * 1000)
        ts = [tab["points"][0][0] * 0.5] + [t / 10 for t in range(10, int(tab["points"][-1][0] * 10) + 1)]
        speeds = [feed_for(m, t) for t in ts]
        assert all(a >= b for a, b in zip(speeds, speeds[1:]))        # thicker is never faster
    with pytest.raises(ValueError, match="beyond"):
        feed_for("aluminium", 6)
    with pytest.raises(ValueError, match="Unknown"):
        feed_for("wood", 3)


# ------------------------------------------------------------------ contours that cross

def rect(m, x, y, w, h):
    m.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)


def crossings(rep):
    return [i for i in rep.issues if i.kind == "crossing"]


def test_a_hole_over_the_edge_is_reported():
    """It used to pass without a word and count as a second part."""
    rep = run(dxf(lambda m: (rect(m, 0, 0, 100, 50), m.add_circle((100, 25), 10))))
    (i,) = crossings(rep)
    assert (i.x, abs(i.y - 25)) == pytest.approx((100, 10), abs=0.02)


def test_overlapping_parts_and_a_plus_sign_are_reported():
    assert len(crossings(run(dxf(lambda m: (rect(m, 0, 0, 100, 50), rect(m, 80, 20, 100, 50)))))) == 1
    # no corner of either rectangle lies inside the other one
    assert len(crossings(run(dxf(lambda m: (rect(m, 0, 40, 100, 20), rect(m, 40, 0, 20, 100)))))) == 1


def test_contours_that_only_touch_do_not_cross():
    touching = [
        lambda m: (rect(m, 0, 0, 100, 50), rect(m, 0, 10, 20, 20)),                 # shares an edge, inside
        lambda m: (rect(m, 0, 0, 100, 50), rect(m, 100, 0, 50, 50)),                # common cut line, side by side
        lambda m: (rect(m, 0, 0, 100, 50), m.add_circle((90, 25), 10)),             # tangent from inside
        lambda m: (rect(m, 0, 0, 100, 50), m.add_circle((112, 25), 12)),            # tangent from outside
        lambda m: (m.add_circle((0, 0), 30), m.add_circle((20, 0), 10)),            # circle in a circle, tangent
        lambda m: (m.add_circle((0, 0), 30), m.add_circle((50, 0), 20)),
        lambda m: (rect(m, 0, 0, 100, 50), m.add_circle((50, 25), 10)),
    ]
    for b in touching:
        assert crossings(run(dxf(b))) == []


def test_random_circles_cross_exactly_when_geometry_says_so():
    """600 pairs, half of them within 0.05 mm of touching. That half used to be left out here, and there
    the check was wrong: circles that overlapped by up to 0.04 mm passed."""
    rng = random.Random(8)
    seen = [0, 0]
    for k in range(600):
        r0, r1, d = rng.uniform(2, 40), rng.uniform(2, 40), rng.uniform(0, 80)
        if k % 2:
            near = rng.choice([rng.uniform(0.0101, 0.05), rng.uniform(-0.05, 0.0099)])
            d = r0 + r1 - near if rng.random() < 0.5 or abs(r0 - r1) < 0.1 else abs(r0 - r1) + near
        a, ox, oy = rng.uniform(0, 2 * PI), rng.uniform(-50, 50), rng.uniform(-50, 50)
        depth = min(r0 + r1 - d, d - abs(r0 - r1)) - 0.01    # > 0 when they overlap by more than 0.01 mm
        rep = run(dxf(lambda m: (m.add_circle((ox, oy), r0), m.add_circle((ox + d * math.cos(a), oy + d * math.sin(a)), r1))))
        assert len(crossings(rep)) == (depth > 0), (r0, r1, d)
        seen[depth > 0] += 1
        for i in crossings(rep):
            assert math.hypot(i.x - ox, i.y - oy) == pytest.approx(r0, abs=1e-6)
    assert min(seen) > 200


def test_a_corner_that_pokes_out_crosses():
    for deep, n in ((0.03, 1), (0.005, 0)):
        rep = run(dxf(lambda m: (m.add_circle((0, 0), 20), m.add_lwpolyline(
            [(20 + deep, 0), (10, 5), (10, -5)], close=True))))
        assert len(crossings(rep)) == n


@pytest.mark.parametrize("side", ["left", "right", "bottom", "top"])
def test_a_hole_that_touches_the_edge_is_a_hole(side):
    """A circle starts at its right-hand end. When that point lay on the outline it counted as outside,
    and the hole became a second part with no warning."""
    x, y = {"left": (5, 10), "right": (15, 10), "bottom": (10, 5), "top": (10, 15)}[side]
    for ox, oy in ((0, 0), (-3127.3, 881.7)):
        rep = run(dxf(lambda m: (rect(m, ox, oy, 20, 20), m.add_circle((ox + x, oy + y), 5))), thickness=3)
        assert len(rep.parts) == 1 and len(rep.parts[0]["holes"]) == 1
        assert rep.parts[0]["area"] == pytest.approx(400 - 25 * PI, abs=1e-6)
        assert kinds(rep) == ["narrow-web"]


def test_touching_holes_on_random_plates():
    rng = random.Random(3)
    for _ in range(200):
        w, h, r, a = rng.uniform(30, 90), rng.uniform(30, 90), rng.uniform(2, 9), rng.uniform(0, 2 * PI)
        ox, oy, y = rng.uniform(-1e4, 1e4), rng.uniform(-1e4, 1e4), rng.uniform(10, 20)
        c, s = math.cos(a), math.sin(a)
        put = lambda x, y: (ox + c * x - s * y, oy + s * x + c * y)
        rep = run(dxf(lambda m: (m.add_lwpolyline([put(0, 0), put(w, 0), put(w, h), put(0, h)], close=True),
                                 m.add_circle(put(w - r, y), r))), thickness=1)
        assert len(rep.parts) == 1 and rep.parts[0]["area"] == pytest.approx(w * h - PI * r * r, abs=1e-3)


# ---------------------------------------------------------------- area away from the origin

@pytest.mark.parametrize("x", [0, 1e5, -4e6])
def test_a_joined_gap_does_not_change_the_area_with_the_place(x):
    """The joined gap used to be left out of the sum: 100 mm2 at the origin, 300 mm2 at x = 100 m."""
    rep = run(dxf(lambda m: [m.add_line(p, q) for p, q in (((x, 0), (x + 10, 0)), ((x + 10, 0), (x + 10, 10)),
                                                          ((x + 10, 10), (x, 10)), ((x, 10), (x, 0.004)))]))
    assert rep.issues == [] and rep.parts[0]["area"] == pytest.approx(100, abs=1e-6)


def test_area_far_from_the_origin():
    rep = run(dxf(lambda m: (rect(m, 99e6, 99e6, 5.1, 5.1))), thickness=1)
    assert rep.parts[0]["area"] == pytest.approx(5.1 ** 2, abs=1e-5)
    rep = run(dxf(lambda m: rounded_rect(m, 90, 50, 8, 5e6, -5e6)))
    assert rep.parts[0]["area"] == pytest.approx(90 * 50 - (4 - PI) * 64, abs=1e-5)


def test_two_holes_that_cross_are_one_issue_not_also_a_web_of_zero():
    rep = run(dxf(lambda m: (rect(m, 0, 0, 100, 60), m.add_circle((50, 30), 10), m.add_circle((62, 30), 6))))
    assert [i.kind for i in rep.issues] == ["crossing"]


def test_impossible_settings_are_rejected():
    data = dxf(lambda m: rect(m, 0, 0, 10, 10))
    for kw in ({"feed": -5}, {"thickness": 0, "feed": 1000}, {"rapid": 0}, {"pierce": -1}, {"hole_factor": -1}, {"tol": 0},
               *({"feed": 1000, k: v} for k in ("thickness", "feed", "pierce", "rapid", "hole_factor", "web_factor")
                 for v in (math.nan, math.inf))):
        with pytest.raises(ValueError):
            run(data, **kw)


# ---------------------------------------------------------------- damaged files

def raw(*entity):
    """A minimal DXF in mm around one entity, given as (code, value) pairs."""
    tags = [(0, "SECTION"), (2, "HEADER"), (9, "$INSUNITS"), (70, 4), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES"),
            *entity, (0, "ENDSEC"), (0, "EOF")]
    return "\n".join(f"{c}\n{v}" for c, v in tags) + "\n"


@pytest.mark.parametrize("data", [b"", b"\n \n", b"0\nLINE\n"])
def test_an_empty_file_is_refused(data):
    with pytest.raises(ValueError, match="Not a DXF file"):
        read_dxf(data)


def test_a_drawing_with_nothing_to_cut_does_not_pass():
    assert kinds(run(dxf(lambda m: None))) == ["empty"]
    assert kinds(run(dxf(lambda m: m.add_text("ISO 2768")))) == ["empty", "unsupported"]


def test_a_file_that_was_cut_short_does_not_pass():
    whole = dxf(lambda m: (m.add_circle((0, 0), 10), m.add_circle((50, 0), 10)))
    assert run(whole).issues == []
    half = whole[:whole.rindex(b"CIRCLE") - 5]
    rep = run(half)
    assert len(rep.parts) == 1 and "incomplete" in kinds(rep)


def test_a_very_short_ellipse_arc_is_not_a_whole_ellipse():
    """0.000009 radians of a 2 m ellipse is 0.0144 mm. It used to be cut as 11 metres."""
    rep = run(raw((0, "ELLIPSE"), (10, 0), (20, 0), (11, 2000), (21, 0), (40, 0.8), (41, 0), (42, 0.000009)))
    assert rep.cut_length == pytest.approx(0.0144, rel=1e-3) and kinds(rep) == ["open"]
    whole = run(raw((0, "ELLIPSE"), (10, 0), (20, 0), (11, 20), (21, 0), (40, 0.8), (41, 0), (42, 6.283186)))
    assert len(whole.parts) == 1 and whole.issues == []


def test_a_full_turn_with_a_digit_too_many():
    rep = run(raw((0, "ARC"), (10, 0), (20, 0), (40, 10), (50, 0), (51, 360.0000001)))
    assert rep.issues == [] and rep.cut_length == pytest.approx(20 * PI)


@pytest.mark.parametrize("kind", ["CIRCLE", "ARC"])
def test_a_negative_radius_is_reported(kind):
    rep = run(raw((0, kind), (10, 0), (20, 0), (40, -5), (50, 0), (51, 90)))
    assert kinds(rep) == ["empty", "unsupported"]


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "1,5", "", "SPLINE"])
def test_a_value_that_is_no_number_is_refused(bad):
    with pytest.raises(ValueError, match="Damaged file"):
        read_dxf(raw((0, "LINE"), (10, 0), (20, 0), (11, bad), (21, 0)))


@pytest.mark.parametrize("entity", [
    [(0, "LINE"), (10, 0), (20, 0), (11, 1e300), (21, 0)],
    # one large number in a curve used to fill the memory: the pieces were halved for ever
    [(0, "ELLIPSE"), (10, 0), (20, 0), (11, 7e12), (21, 0), (40, 0.5)],
    # the ends are 10 mm apart, but the arc between them goes round a circle of 10^12 mm
    [(0, "LWPOLYLINE"), (70, 0), (10, 0), (20, 0), (42, 1e12), (10, 10), (20, 0)],
])
def test_a_drawing_as_big_as_a_country_is_refused(entity):
    with pytest.raises(ValueError, match="100 km"):
        read_dxf(raw(*entity))


def test_an_arc_with_a_huge_start_angle_ends():
    run(raw((0, "ARC"), (10, 0), (20, 0), (40, 5), (50, 1e17), (51, 90)))      # used to loop for ever


def test_an_arc_that_is_nearly_a_line():
    run(raw((0, "LWPOLYLINE"), (70, 0), (10, 0), (20, 0), (42, 1e-14), (10, 10), (20, 0)))


def test_damaged_files_are_read_or_refused(tmp_path):
    """1000 damaged copies of the examples: a report or a ValueError, never another error."""
    from pathlib import Path
    samples = [p.read_text().splitlines() for p in sorted((Path(__file__).parents[1] / "examples").glob("*.dxf"))]
    rng, bad = random.Random(1), ["nan", "inf", "1e308", "-1e15", "1e17", "1e-320", "0", "-1", "", "x", "SPLINE", "INSERT"]
    seen = {"read": 0, "refused": 0}
    for _ in range(1000):
        s = list(rng.choice(samples))
        for _ in range(rng.choice([1, 1, 2, 5, 20])):
            s[2 * rng.randrange(len(s) // 2) + 1] = rng.choice(bad)
        try:
            rep = run("\n".join(s))
        except ValueError:
            seen["refused"] += 1
        else:
            assert math.isfinite(rep.cut_length)
            seen["read"] += 1
    assert min(seen.values()) > 100
