"""The numbers on the drawing against what is drawn. The files are written with ezdxf."""

import io
import math
import random
import time
from pathlib import Path

import ezdxf
import pytest

from dxfcheck import Settings, check, check_file, read_dxf, summary
from dxfcheck.dimensions import DIAMETER, LINEAR, RADIUS, Dimension, clean, compare, short


def plate(version="R2010", units=4):
    doc = ezdxf.new(version, setup=True)
    if units is not None:
        doc.header["$INSUNITS"] = units
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (160, 0), (160, 60), (0, 60)], close=True) if version != "R12" else m.add_polyline2d(
        [(0, 0), (160, 0), (160, 60), (0, 60)], close=True)
    return doc, m


def row(m, steps, texts=(), y=-10, dimstyle="Standard", **kw):
    x = 0
    for s, t in zip(steps, list(texts) + ["<>"] * len(steps)):
        m.add_linear_dim(base=(0, y), p1=(x, 0), p2=(x + s, 0), text=t, dimstyle=dimstyle, **kw).render()
        x += s


def report(doc, **s):
    f = io.StringIO()
    doc.write(f)
    return check(read_dxf(f.getvalue()), Settings(**s))


def found(rep):
    return [(i.kind, i.message) for i in rep.issues]


@pytest.mark.parametrize("version", ["R12", "R2000", "R2010", "R2018"])
def test_a_drawing_with_right_numbers_is_clean(version):
    doc, m = plate(version)
    row(m, [35, 45, 50, 30])
    m.add_linear_dim(base=(0, -20), p1=(0, 0), p2=(160, 0), text="160", dimstyle="Standard").render()
    rep = report(doc)
    assert rep.issues == [] and rep.skipped == {} and len(rep.parts) == 1
    assert rep.notes[-1:] == ["5 dimensions compared with the drawing; none of them is cut."]
    assert rep.cut_length == pytest.approx(440)


def test_a_number_that_was_typed_over():
    doc, m = plate()
    row(m, [35, 45, 50, 30], ["<>", "35"])
    (kind, text), = found(report(doc))
    assert kind == "dimension-text" and "says 35, but 45 mm is drawn there" in text
    x, y = report(doc).issues[0].x, report(doc).issues[0].y
    assert 35 < x < 80 and -12 < y < -5                    # where the number stands


@pytest.mark.parametrize("version", ["R12", "R2010"])
def test_a_dimension_without_a_number(version):
    doc, m = plate(version)
    row(m, [35, 45, 50, 30], ["<>", " "])
    (kind, text), = found(report(doc))
    assert kind == "dimension-blank" and "shows no number; 45 mm is drawn there" in text
    at = report(doc).issues[0]
    assert (at.x, at.y) == pytest.approx((57.5, -10))      # the middle of its dimension line


def test_the_example():
    rep = check_file(Path(__file__).parents[1] / "examples" / "numbers.dxf", thickness=5)
    assert [i.kind for i in rep.issues] == ["dimension-text", "dimension-blank"] and rep.notes == ["9 dimensions compared with the drawing; none of them is cut."]


def test_the_scale_of_the_style_and_of_one_dimension():
    doc, m = plate()
    doc.dimstyles.new("HALF", dxfattribs={"dimlfac": 2.0})
    row(m, [80, 80], dimstyle="HALF")
    (kind, text), = found(report(doc))
    assert kind == "dimension-scale" and text.startswith("2 dimensions show 2 x the length that is drawn")
    doc, m = plate()
    row(m, [80, 80], override={"dimlfac": 0.5})
    assert found(report(doc))[0][1].startswith("2 dimensions show 0.5 x")
    doc, m = plate()
    m.add_linear_dim(base=(0, -10), p1=(0, 0), p2=(80, 0), text="160", override={"dimlfac": 2.0}).render()
    m.add_linear_dim(base=(0, -20), p1=(0, 0), p2=(80, 0), text="80", override={"dimlfac": 2.0}).render()
    assert found(report(doc)) == []                        # typed by hand, and it fits one of the two readings


@pytest.mark.parametrize("units, factor, clean_", [(1, 25.4, True), (4, 1 / 25.4, True), (5, 10, True), (4, 25.4, False), (None, 25.4, False), (1, 2, False)])
def test_other_units_are_not_another_scale(units, factor, clean_):
    doc, m = plate(units=units)
    row(m, [80, 80], override={"dimlfac": factor})
    assert (found(report(doc)) == []) == clean_


def test_holes():
    doc, m = plate()
    m.add_circle((40, 30), 6)
    m.add_diameter_dim(center=(40, 30), radius=6, angle=30, text="%%c10").render()
    m.add_radius_dim(center=(40, 30), radius=6, angle=120, text="R6").render()
    m.add_radius_dim(center=(40, 30), radius=6, angle=200, text="%%c12").render()
    (kind, text), = found(report(doc))
    assert kind == "dimension-text" and "says Ø10, but 12 mm is drawn" in text


def test_what_is_not_compared_is_said():
    doc, m = plate()
    m.add_angular_dim_2l(base=(0, 40), line1=((0, 0), (10, 0)), line2=((0, 0), (0, 10))).render()
    row(m, [80, 80], ["see note", "?"])
    b = doc.blocks.new("B")
    b.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(10, 0), text="99").render()
    m.add_blockref("B", (200, 0))
    rep = report(doc)
    assert rep.skipped == {"angular or ordinate DIMENSION": 1, "DIMENSION": 1}
    assert {k for k, _ in found(rep)} == {"unsupported"}
    assert rep.notes == ["2 dimensions found, 0 compared with the drawing, 2 with a text that isn't a plain number; none of them is cut."]
    assert "Note: 2 dimensions found" in summary(rep)


def test_paper_space_and_mirrored_dimensions():
    doc, m = plate()
    d = m.add_linear_dim(base=(0, -10), p1=(0, 0), p2=(50, 0), text="40")
    d.render()
    d.dimension.dxf.extrusion = (0, 0, -1)
    d.dimension.dxf.text_midpoint = (-25, -8)
    assert report(doc).issues[0].x == pytest.approx(25)
    d.dimension.dxf.paperspace = 1
    assert report(doc).skipped == {"paper space": 1}


def test_lengths_match_ezdxf():
    rng = random.Random(5)
    doc, m = plate()
    for _ in range(150):
        p = [rng.uniform(-200, 200) for _ in range(6)]
        k = rng.randrange(4)
        if k == 0:
            d = m.add_linear_dim(base=p[4:], p1=p[:2], p2=p[2:4], angle=rng.uniform(0, 360))
        elif k == 1:
            d = m.add_aligned_dim(p1=p[:2], p2=p[2:4], distance=5)
        elif k == 2:
            d = m.add_radius_dim(center=p[:2], radius=abs(p[2]) + 1, angle=p[3])
        else:
            d = m.add_diameter_dim(center=p[:2], radius=abs(p[2]) + 1, angle=p[3])
        d.render()
    f = io.StringIO()
    doc.write(f)
    got = read_dxf(f.getvalue()).dimensions
    want = [d.get_measurement() for d in m.query("DIMENSION")]
    assert len(got) == 150 and all(math.isclose(a.length, b, abs_tol=1e-6) for a, b in zip(got, want))


def says(text, length, kind=LINEAR, factor=1.0, units="mm"):
    return compare(Dimension(kind, length, factor, text, 0, 0), units)


@pytest.mark.parametrize("text, length", [
    ("", 45), ("<>", 45), ("2x <>", 45), ("45", 45.3), ("45.0", 45.04), ("45,5", 45.5), (".5", 0.5), ("(45)", 45), ("45 mm", 45), ("45H7", 45), ("45±0.1", 45),
    ("45 +0.1/-0.2", 45), ("%%p45".replace("%%p", ""), 45), (r"\A1;45", 45), (r"{\fArial|b0|i0;45}", 45), (r"45{\H0.7x;\S+0.1^-0.1;}", 45), ("4x25", 100), ("4 x 25", 25),
    ("1,250", 1250), ("1.250", 1.25), ("d1=45.0000", 45), ("d1 = 45", 45)])
def test_plain_numbers_that_fit(text, length):
    assert says(text, length) == "same"


@pytest.mark.parametrize("text, length, shown", [
    ("35", 45, ("35", "45")), ("45", 45.6, ("45", "45.6")), ("45.0", 45.06, ("45.0", "45.06")), ("5.35", 53.5, ("5.35", "53.5")), ("45H7", 40, ("45H7", "40")),
    (r"\A1;35", 45, ("35", "45")), ("45", 45.501, ("45", "45.5"))])
def test_plain_numbers_that_do_not(text, length, shown):
    assert says(text, length) == shown


@pytest.mark.parametrize("text", ["see note", "2 x 45°", "M8", "33.2/2", "4x25", "?", "45 cm", '45"', "R45", "10 max", "1 2", "x" * 500, "45" * 100])
def test_other_texts_are_left_alone(text):
    assert says(text, 7) == "unread"


def test_radius_and_diameter():
    assert says("%%c12", 6, RADIUS) == says("R6", 6, RADIUS) == says("R6", 12, DIAMETER) == says("2x Ø12", 12, DIAMETER) == "same"
    assert says("Ø6", 6, RADIUS) == ("Ø6", "12") and says("2x Ø10", 12, DIAMETER) == ("2x Ø10", "12")
    assert says('1.5"', 1.5, units="inch") == "same" and says('1.5"', 1.5) == "unread"


def test_short_and_clean():
    assert [short(*x) for x in ((45, 2), (45.678, 2), (0.05, 1), (0.004, 2), (1234.5, 2), (2, 6))] == ["45", "45.68", "0.1", "0", "1234.5", "2"]
    assert clean(r"{\C1;\LØ 12\l}\P%%p0.1") == "Ø 12 ±0.1"


def test_a_text_cannot_keep_the_program_busy():
    t = time.time()
    for text in ("1" + " " * 190 + "?", "(" * 199, "1 +" * 60, "\\S" * 99, "\\A" * 99, "a =" * 60, "1x" * 99):
        for _ in range(200):
            says(text, 5)
    assert time.time() - t < 3


def test_damaged_dimensions():
    doc, m = plate()
    row(m, [35, 45, 50, 30], ["<>", "35", " "], override={"dimlfac": 2.0})
    f = io.StringIO()
    doc.write(f)
    lines = f.getvalue().splitlines()
    start = [i for i, x in enumerate(lines) if x == "DIMENSION"]
    rng = random.Random(9)
    for _ in range(400):
        x = list(lines)
        for _ in range(rng.randint(1, 3)):
            i = rng.choice(start) + rng.randrange(120)
            x[i] = rng.choice(["", "nan", "1e308", "-1e308", "0", "-1", "1001", "1070", "144", "DSTYLE", "{", "ACAD", "x" * 999, "1", "13"])
        try:
            summary(check(read_dxf("\n".join(x)), Settings()))
        except ValueError as e:
            assert "Damaged" in str(e) or "Not an ASCII" in str(e)
