"""dxf-check as a tool that an AI assistant can call (Model Context Protocol, over stdio).

A language model that is shown a DXF guesses whether it will cut. With this server it can ask, and
the answer comes from the same geometry checks as the command line. It only reads the file it is
given, writes nothing and opens no network connection.

    pip install "dxfcheck[mcp]"
    dxfcheck mcp                      # started by the assistant, not by hand
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__, check_file, summary

MAX_BYTES = 50_000_000

NOT_CHECKED = ("Not checked: an outline that crosses itself, a line that ends in the middle of another, kerf, "
               "nesting, and whether the dimensions are the ones the customer wanted. The time comes from example "
               "speeds unless `feed` was given.")

server = MCPServer(
    "dxf-check",
    instructions="Checks 2D DXF drawings before laser or CNC cutting. Call check_dxf instead of judging a DXF by eye, "
                 "and ask for the sheet thickness if the user didn't give it: the limits for holes and webs depend on it.")


@server.tool(annotations=ToolAnnotations(title="Check a DXF before cutting", read_only_hint=True,
                                         idempotent_hint=True, open_world_hint=False), structured_output=False)
def check_dxf(
    path: Annotated[str, Field(description="Full path of the .dxf file on this computer")],
    thickness: Annotated[float, Field(gt=0, le=100, description="Sheet thickness in mm")],
    material: Annotated[Literal["mild-steel", "stainless", "aluminium"],
                        Field(description="Only used for the time estimate")] = "mild-steel",
    feed: Annotated[float | None, Field(gt=0, description="Cutting speed in mm/min, if the machine's is known")] = None,
    hole_factor: Annotated[float, Field(gt=0, description="Smallest hole, as a multiple of the thickness")] = 1.0,
    web_factor: Annotated[float, Field(gt=0, description="Narrowest web, as a multiple of the thickness")] = 1.0,
) -> str:
    """Will this DXF cut? Finds open outlines, lines drawn twice, outlines that cross, holes too small and webs too
    narrow for the sheet, and dimensions whose number isn't the length that is drawn, each with its position in mm. Also gives the size, area, cut length and estimated time."""
    p = Path(path).expanduser()
    if p.suffix.lower() != ".dxf":
        raise ToolError(f"{p.name} is not a .dxf file.")
    if not p.is_file():
        raise ToolError(f"No file at {p}. Give the full path.")
    if p.stat().st_size > MAX_BYTES:
        raise ToolError(f"{p.name} is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        rep = check_file(p, thickness=thickness, material=material, feed=feed, hole_factor=hole_factor,
                         web_factor=web_factor)
    except (OSError, ValueError) as err:
        raise ToolError(f"Could not read {p.name}: {err}") from err
    return f"{p.name}, {thickness:g} mm sheet\n{summary(rep)}\n\n{NOT_CHECKED}"


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
