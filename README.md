# dxf-check

<!-- mcp-name: io.github.tunassahin/dxf-check -->

![tests](https://github.com/tunassahin/dxf-check/actions/workflows/tests.yml/badge.svg)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25667456.svg)](https://doi.org/10.5281/zenodo.25667456)
[![dxf-check on Glama](https://glama.ai/mcp/servers/tunassahin/dxf-check/badges/score.svg)](https://glama.ai/mcp/servers/tunassahin/dxf-check)

Will this DXF cut? It reads a 2D DXF and looks for the things that go wrong on a laser or a CNC: outlines that aren't closed, lines drawn twice, holes too small for the sheet, webs too narrow and numbers that don't match the drawing. It also estimates how long the cut takes. There are no dependencies; the DXF reader is written from the format reference.

Try it in the browser: [tunasahin.com/projects/dxf-check](https://tunasahin.com/projects/dxf-check/). Drop a DXF on the page; it is read in the browser and never uploaded.

![a draft bracket with four issues, and the fixed bracket with its cutting order](https://raw.githubusercontent.com/tunassahin/dxf-check/main/docs/check.png)

*Left: a bracket's first draft in 3 mm steel. Right: the fixed drawing, with holes cut before the outline around them and the head moving to the nearest pierce point next.*

```bash
pip install dxfcheck
dxfcheck part.dxf --thickness 3
```

## The worked example

`python example.py` checks [`examples/bracket-draft.dxf`](https://github.com/tunassahin/dxf-check/blob/main/examples/bracket-draft.dxf) for 3 mm mild steel:

```
Parts: 1, holes: 6, open contours: 1
Cut length: 879.0 mm, pierces: 8, travel: 492.9 mm
Time at 3.60 m/min: 20.1 s (cutting 14.6, piercing 4.0, travel 1.5)

4 issues:
  [open] Open contour, 177 mm long, ends 0.2 mm apart near (45, 24): it cuts, but no part drops out. Probably meant to be closed.
  [duplicate] LINE near (80, 90) is drawn twice (144 mm); the copy was ignored, but a CAM program would cut it twice.
  [small-hole] Hole of 2.5 mm diameter near (80, 75) is smaller than 3 mm (1 x the 3 mm sheet): it may not cut cleanly.
  [narrow-web] Web of 2 mm near (1, 75), narrower than 3 mm (1 x the sheet): it may warp or burn through.
```

None of these stop a file from opening, which is why they reach the machine. A 0.2 mm gap in a slot can leave the slug attached, depending on the kerf; a line exported twice is cut twice by many CAM programs, which burns the edge. [`examples/bracket.dxf`](https://github.com/tunassahin/dxf-check/blob/main/examples/bracket.dxf) is the fixed drawing: no issues, 884 mm of cutting, about 20 s per part.

## What it does

1. Reads LINE, ARC, CIRCLE, LWPOLYLINE (with bulges), the older 2D POLYLINE, ELLIPSE and SPLINE from model space, in any of the common units (`$INSUNITS`), including arcs written with a flipped extrusion (mirrored). Blocks are exploded: turned, mirrored, stretched, in arrays and inside other blocks. Anything else (TEXT, HATCH, paper space) is counted, reported and left out. A file without anything to cut, or one that stops before its end mark, is reported too.
   - Curves become arcs. An ellipse, a spline (rational and uneven knots included) or an arc stretched by its block is cut into Bézier pieces, and each piece is fitted with a biarc: two arcs with a common tangent. Pieces are halved until the arcs are within 0.001 mm of the curve, so the outline stays smooth and the file stays small. A circle that was exported as a spline comes back as one circle.
2. Joins edge ends that are within 0.01 mm into nodes, drops zero-length edges and exact duplicates, and reports partial overlaps of lines and of arcs on the same circle.
3. Traces contours through nodes where exactly two edges meet. Three or more edges at one point are reported as a junction.
4. Nests the closed contours: even depth is a part's outline, odd depth a hole, so a disc inside a ring is a part of its own. Two outlines that cross by more than 0.01 mm (a hole that runs over an edge, parts that overlap) are reported with the point where they meet; outlines that only touch are not.
5. Compares the numbers with the drawing (below).
6. Checks holes against the sheet thickness (circles by diameter, other shapes by 4A/P) and the webs between a part's holes and its edge. Both limits default to 1 × the thickness, a common rule of thumb; change them for your machine and material.
7. Orders the cuts (everything inside a contour before the contour, then the nearest pierce point) and estimates the time as cutting + piercing + travel.

### Numbers that don't match the drawing

The machine follows the lines, and people read the numbers. A dimension in a DXF normally shows the length it measures, but the number can be typed over or left out, and a dimension style can multiply it. [`examples/numbers.dxf`](https://github.com/tunassahin/dxf-check/blob/main/examples/numbers.dxf) is a plate with clean outlines and two such dimensions:

```
[dimension-text] A dimension near (115, -14) says 50, but 60 mm is drawn there: the machine follows the drawing, not the number.
[dimension-blank] A dimension near (215, -14) shows no number; 70 mm is drawn there. Whoever reads the drawing has to work it out or guess.
```

A third kind, `dimension-scale`, is a drawing that isn't at full size: its dimensions show, say, twice the length that is drawn, and it would be cut at half the size. A style that only converts between inches and millimetres is fine.

Linear, aligned, radius and diameter dimensions in model space are compared, to the decimals that are written: 45 fits 45.3 mm, 45.0 doesn't. Tolerances, fits, `Ø`, `R`, `2x` and brackets around the number are understood. Any other text ("see note", "2 x 45°") is counted and left alone, and so are angles, ordinates and dimensions inside blocks.

Lengths, areas and bounding boxes are calculated from the lines and arcs themselves, without polygons. For ellipses and splines the arcs are within that 0.001 mm of the curve. Gaps of up to 0.01 mm that were joined count as closed with a straight line. Arcs become polygons (within 0.01 mm) only for the nesting and the web widths, so a web that is within 0.02 mm of its limit can fall on either side.

## Cutting speeds

The material presets are example speeds for a 1.5 kW fibre laser, taken from the low end of the 1.5 kW columns of published vendor cut charts (mild steel with O₂, stainless and aluminium with N₂) and interpolated as a power law between the listed thicknesses. Your machine will be different: pass `--feed` (mm/min) from your own cut chart for real estimates.

| Material | Thicknesses in the table | 3 mm |
|---|---|---|
| mild-steel (O₂) | 1–14 mm | 3.6 m/min |
| stainless (N₂) | 1–8 mm | 2.6 m/min |
| aluminium (N₂) | 1–5 mm | 1.8 m/min |

## Verification (tests)

- A plate with three holes, a rounded rectangle (bulge arcs), a clockwise slot with negative bulges and the same slot drawn as lines and arcs all give their exact area, perimeter and bounding box.
- On 20 random polylines with bulges, the area matches arcs built independently by ezdxf's `bulge_to_arc` to 1e-7.
- Moving and rotating a part changes nothing, also 100 km from the origin (the area to 10⁻⁵ mm²) and with a joined gap in the outline; an inch drawing is scaled by 25.4; an R12 `POLYLINE` reads the same as an `LWPOLYLINE`; a mirrored arc lands mirrored; a hand-written R12 file with no header is read in mm with a note.
- Each issue is triggered on purpose, just above and just below its limit: a 0.4 mm gap is open while 0.004 mm is joined, a 2.98 mm hole in 3 mm sheet is flagged while 3.00 mm is not, webs of 1.5 and 2 mm are measured within the polygon tolerance.
- On 600 random pairs of circles, "crossing" is reported exactly when they overlap by more than 0.01 mm. Half of the pairs are within 0.05 mm of touching. Until version 1.6.0 this test left out everything within 0.1 mm, and overlaps of up to 0.04 mm passed without a word.
- A hole that touches the edge stays a hole, on every side and on 200 random turned plates. Until 1.6.0 one that touched the right-hand edge became a second part, with no warning.
- 60 random splines (degree 2 to 5, rational, uneven and double knots) stay within 0.001 mm of ezdxf's own evaluation of the curve at 301 points each; ellipses match πab and their numerically integrated perimeter; fitted arcs meet without a kink.
- 40 blocks inserted with random turns, mirrors and scales, half of them stretched, give the same contours as ezdxf's own explode; so does a 3 × 2 array of nested blocks. A block that contains itself is reported, and one that expands without end is refused.
- Holes are always cut before their outline, the travel and time add up by hand, and the feed table is never faster for thicker sheet.
- Dimensions: 150 random ones have the length that ezdxf measures. On 43 public test drawings from five projects, 497 dimensions were read; for the 477 that could be paired with ezdxf the lengths agree, except where the two points lie at different heights and this tool takes the flat length. One number was wrong: 5.35 where 53.5 mm is drawn.
- 1000 damaged copies of the example files give a report or a clear error, never a crash. Until version 1.4.1 one damaged number, such as a coordinate of 10¹² mm in an ellipse, could keep the program busy until the memory was full. An empty file, a file that was cut short and a setting that isn't a number don't pass either.
- The Claude tool is called through a real client, in memory and as a separate process: it gives the same report as the library, passes the limits on, refuses a missing thickness and explains why a file can't be read.

The drawings in the tests are written with [ezdxf](https://ezdxf.mozman.at/), an independent DXF library, so the reader is checked against files it didn't write itself.

## Usage

```bash
dxfcheck part.dxf --thickness 3 --material stainless
dxfcheck part.dxf -t 2 --feed 5000 --pierce 0.3 --json
pip install -r requirements-dev.txt     # only for the tests, the examples and the figure
pytest                                   # 167 tests, ~20 s
python example.py
```

```python
from dxfcheck import check_file, summary

rep = check_file("part.dxf", thickness=3, material="mild-steel")
print(summary(rep))
for issue in rep.issues:
    print(issue.kind, issue.x, issue.y)
print(rep.cut_length, rep.parts, rep.time["total"])
```

The command exits with 0 when the drawing is clean, 1 when it found issues and 2 when it couldn't read the file, so it can sit in a script before files go to the machine. A clean report means that none of the mistakes above were found, not that the part is right.

## Use it from Claude

A language model that is shown a DXF guesses whether it will cut. `dxfcheck mcp` lets it ask this library. It is a [Model Context Protocol](https://modelcontextprotocol.io) server with one tool, `check_dxf`. It runs on your computer, reads only the file it is given and sends nothing anywhere itself; the report goes back to the assistant that asked.

In Claude Code, with [uv](https://docs.astral.sh/uv/) installed:

```bash
claude mcp add dxf-check -- uvx --python 3.12 "dxfcheck[mcp]" mcp
```

In Claude Desktop, open Settings → Developer → Edit Config and add:

```json
{
  "mcpServers": {
    "dxf-check": {
      "command": "uvx",
      "args": ["--python", "3.12", "dxfcheck[mcp]", "mcp"]
    }
  }
}
```

If it doesn't start, write the full path of `uvx` (`which uvx`) as the command. Then ask, for example, "Will ~/Desktop/bracket.dxf cut from 3 mm steel?" The tool has no default thickness, so the assistant has to ask you for it.

The server is also listed on [Glama](https://glama.ai/mcp/servers/tunassahin/dxf-check), a directory of MCP servers, where you can look at it before installing.

## Demo: a price inside the chat

`demo/` is a small connector for a laser-cutting shop. The assistant opens a window in the chat, the user chooses a DXF there, and the server checks it and answers with a price. The rates are made up. The same window runs in the browser at [tunasahin.com/demo/dxf-price](https://tunasahin.com/demo/dxf-price/).

The window is needed because Claude doesn't pass a file attached to the chat on to a connector added by its address ([Anthropic's help page](https://support.claude.com/en/articles/18534325-send-files-to-connected-apps-and-save-files-from-them), read on 25 December 2026). It follows the MCP Apps extension and was tested with that project's own host library. On 25 December 2026 it also ran inside Claude from Render's free plan: the window opened in the chat and priced both the sample part and a DXF chosen from the computer.

```bash
pip install -e ".[mcp]" uvicorn
python -m demo.server          # http://127.0.0.1:8000/mcp
```

`render.yaml` starts it on Render's free plan. The demo is not part of the PyPI package.

## Limitations and roadmap

- It doesn't find an outline that crosses itself, or a line that ends in the middle of another (only at its end points).
- A spline saved with fit points only is reported, not cut: the curve between the points is up to the CAD program. So are splines and blocks that leave the XY plane, and external references.
- Two different curves that run on top of each other are only found when they are copies.
- The time leaves out acceleration in corners, so small parts with many short segments take longer than the estimate.
- A dimension is compared with the two points it holds. If a hole moves and the dimension stays behind, the number still looks right.
- A length that has no dimension at all isn't reported: leaving out the one that follows from the others is normal practice.
- Next: kerf compensation for parts that must fit together.

## License

MIT
