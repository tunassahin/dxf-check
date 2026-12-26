"""Write the example drawings with ezdxf: a mounting bracket, the same bracket as a first draft
with the kind of mistakes that reach a laser shop, a cover plate made of a closed spline, an ellipse
and blocks, and a plate whose dimensions don't all say what is drawn.

    pip install ezdxf && python examples/make_examples.py
"""

import math
import pathlib

import ezdxf

HERE = pathlib.Path(__file__).parent
B = math.tan(math.pi / 8)          # bulge of a 90 degree corner


def outline(m, w=160, h=90, r=8):
    m.add_lwpolyline([(r, 0, 0), (w - r, 0, B), (w, r, 0), (w, h - r, B), (w - r, h, 0), (r, h, B), (0, h - r, 0),
                      (0, r, B)], format="xyb", close=True)


def slot(m, x0, x1, y, r, gap=0.0):
    """A slot drawn the way many CAD exports write it: two lines and two arcs."""
    m.add_line((x0, y - r), (x1, y - r))
    m.add_arc((x1, y), r, -90, 90)
    m.add_line((x1, y + r), (x0 + gap, y + r))
    m.add_arc((x0, y), r, 90, 270)


def bracket(draft: bool):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    m = doc.modelspace()
    outline(m)
    for x, y in ((15, 15), (145, 15), (15, 75), (145, 75)):
        m.add_circle((6.5 if draft and (x, y) == (15, 75) else x, y), 4.5)     # M8 clearance
    m.add_circle((80, 45), 15)                                                  # lightening hole
    slot(m, 45, 115, 18, 6, gap=0.2 if draft else 0.0)
    m.add_circle((80, 75), 1.25 if draft else 2.0)                              # marking / drill-pilot hole
    if draft:
        m.add_line((8, 90), (152, 90))                                          # top edge exported twice
    return doc


def cover():
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    slot_block = doc.blocks.new("VENT")
    slot(slot_block, -10, 10, 0, 2)
    screw = doc.blocks.new("SCREW")
    screw.add_circle((0, 0), 2.25)
    m = doc.modelspace()
    ring = [(75 * math.cos(math.pi * k / 6), 50 * math.sin(math.pi * k / 6), 0) for k in range(12)]
    ring = [(x * (1.18 if k % 3 == 1 else 1), y * (1.18 if k % 3 == 1 else 1), 0) for k, (x, y, _) in enumerate(ring)]
    m.add_spline().set_closed(ring)                                             # wavy outline
    m.add_ellipse((-28, 0), (0, 22), 0.6)                                       # window
    m.add_blockref("VENT", (22, -14), dxfattribs={"row_count": 5, "row_spacing": 7, "rotation": 0})
    for x, y, k in ((-58, 0, 1), (55, 0, 1), (0, 38, 1.4), (0, -38, 1.4)):
        m.add_blockref("SCREW", (x, y), dxfattribs={"xscale": k, "yscale": k})
    return doc



def numbers():
    """Clean outlines, but one number was typed over (60 is drawn, 50 is written) and one was left out."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    m, steps, x = doc.modelspace(), [40, 45, 60, 35, 70, 40], 0
    look = {"dimstyle": "Standard", "override": {"dimtxt": 6, "dimasz": 5, "dimexe": 2, "dimexo": 2, "dimdec": 0}}
    w = sum(steps)
    m.add_lwpolyline([(0, 0), (w, 0), (w, 70), (0, 70)], close=True)
    for k, s in enumerate(steps):
        m.add_linear_dim(base=(0, -14), p1=(x, 0), p2=(x + s, 0), text={2: "50", 4: " "}.get(k, "<>"), **look).render()
        x += s
        if k < 5:
            m.add_circle((x, 35), 5)
    m.add_linear_dim(base=(0, -30), p1=(0, 0), p2=(w, 0), **look).render()
    m.add_linear_dim(base=(-14, 0), p1=(0, 0), p2=(0, 70), angle=90, **look).render()
    m.add_diameter_dim(center=(x - steps[-1], 35), radius=5, angle=60, text="5x %%c10", **look).render()
    return doc


if __name__ == "__main__":
    bracket(False).saveas(HERE / "bracket.dxf")
    bracket(True).saveas(HERE / "bracket-draft.dxf")
    cover().saveas(HERE / "cover.dxf")
    numbers().saveas(HERE / "numbers.dxf")
    print("wrote bracket.dxf, bracket-draft.dxf, cover.dxf and numbers.dxf in", HERE)
