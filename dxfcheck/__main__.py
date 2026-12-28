"""python -m dxfcheck part.dxf --thickness 3 --material stainless

`dxfcheck mcp` starts the server for an AI assistant instead (needs the extra: pip install "dxfcheck[mcp]").
"""

import argparse
import json
import sys

from . import FEEDS, __version__, check_file, summary


def serve() -> int:
    try:
        from .mcp_server import main as run
    except ImportError as err:
        print(f'error: the server needs the mcp package: pip install "dxfcheck[mcp]" ({err})', file=sys.stderr)
        return 2
    run()
    return 0


def main(argv=None) -> int:
    if (sys.argv[1:] if argv is None else list(argv)) == ["mcp"]:
        return serve()
    ap = argparse.ArgumentParser(prog="dxfcheck", description="Check a 2D DXF before cutting.",
                                 epilog="`dxfcheck mcp` starts the server for an AI assistant.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("file")
    ap.add_argument("-t", "--thickness", type=float, default=2.0, help="sheet thickness in mm (default 2)")
    ap.add_argument("-m", "--material", default="mild-steel", choices=list(FEEDS))
    ap.add_argument("--feed", type=float, help="cutting speed in mm/min (default: example table)")
    ap.add_argument("--pierce", type=float, default=0.5, help="seconds per pierce (default 0.5)")
    ap.add_argument("--rapid", type=float, default=20000.0, help="travel speed in mm/min (default 20000)")
    ap.add_argument("--hole-factor", type=float, default=1.0, help="smallest hole as a multiple of the thickness")
    ap.add_argument("--web-factor", type=float, default=1.0, help="narrowest web as a multiple of the thickness")
    ap.add_argument("--json", action="store_true", help="print the issues and totals as JSON")
    a = ap.parse_args(argv)
    try:
        rep = check_file(a.file, thickness=a.thickness, material=a.material, feed=a.feed, pierce=a.pierce,
                         rapid=a.rapid, hole_factor=a.hole_factor, web_factor=a.web_factor)
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"units": rep.units, "bbox": rep.bbox, "cut_length": rep.cut_length, "pierces": rep.pierces,
                          "travel": rep.travel, "parts": rep.parts, "time": rep.time,
                          "issues": [{**i.__dict__, "x": i.x if i.x == i.x else None, "y": i.y if i.y == i.y else None}
                                     for i in rep.issues]}, indent=2))
    else:
        print(summary(rep))
    return 1 if rep.issues else 0


if __name__ == "__main__":
    sys.exit(main())
