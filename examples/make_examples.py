"""Write the two example drawings with ezdxf: a mounting bracket, and the same bracket as a
first draft with the kind of mistakes that reach a laser shop.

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


if __name__ == "__main__":
    bracket(False).saveas(HERE / "bracket.dxf")
    bracket(True).saveas(HERE / "bracket-draft.dxf")
    print("wrote", HERE / "bracket.dxf", "and", HERE / "bracket-draft.dxf")
