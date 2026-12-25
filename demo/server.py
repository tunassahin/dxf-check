"""A demo connector: price a laser-cut part from inside Claude or another AI chat.

Claude doesn't pass a file that is attached to the chat on to a connector added by its address. So the tool opens a
small window in the chat (MCP Apps), the user chooses the DXF there, and the window sends it to this server.

    pip install "dxfcheck[mcp]" uvicorn
    python -m demo.server             # http://127.0.0.1:8000/mcp
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from .build import window_document
from .pricing import RATES, quote

WINDOW = "ui://dxf-price/window-1.html"
PAGE = "https://tunasahin.com/demo/dxf-price/"
SAMPLES = Path(__file__).resolve().parent.parent / "examples"
MAX_BYTES = 3_000_000

Material = Literal["mild-steel", "stainless", "aluminium"]
Quantity = Annotated[int, Field(ge=1, le=10_000)]

apps = Apps()
apps.add_html_resource(WINDOW, window_document(), title="Price a DXF", prefers_border=False)


@apps.tool(resource_uri=WINDOW, title="Price a DXF for laser cutting",
           annotations=ToolAnnotations(title="Price a DXF for laser cutting", read_only_hint=True, open_world_hint=False))
def open_price_window(material: Material = "mild-steel", thickness: Annotated[float, Field(description="mm")] = 3,
                      quantity: Quantity = 10) -> str:
    """Opens a window in the chat where the user chooses a DXF and gets a price for laser cutting it. Use it when
    someone asks what a DXF would cost. The rates are made up: this is a demo, not a real shop."""
    return ("The window is open. Ask the user to choose the DXF in the window: a file attached to the chat doesn't "
            f"reach this tool. The price will show there. If no window appears, the same demo is at {PAGE}")


@apps.tool(resource_uri=WINDOW, visibility=["app"], title="Price the chosen file",
           annotations=ToolAnnotations(title="Price the chosen file", read_only_hint=True, open_world_hint=False))
def price_dxf(dxf: str = "", sample: Literal["", "bracket", "bracket-draft"] = "", name: str = "part.dxf",
              material: Material = "mild-steel", thickness: float = 3, quantity: Quantity = 10) -> CallToolResult:
    """Called by the window with the text of the chosen file. Nothing is stored."""
    data = (SAMPLES / f"{sample}.dxf").read_bytes() if sample else dxf.encode()
    try:
        if len(data) > MAX_BYTES:
            raise ValueError(f"This demo takes files up to {MAX_BYTES // 1_000_000} MB.")
        q = quote(data, name[:120], material, thickness, quantity)
    except ValueError as err:           # shown in the window as it is
        return CallToolResult(content=[TextContent(type="text", text=str(err))], is_error=True)
    return CallToolResult(content=[TextContent(type="text", text=as_text(q, material, thickness, quantity))],
                          structured_content=q)


def as_text(q: dict[str, Any], material: str, thickness: float, quantity: int) -> str:
    """What the assistant gets to know about the price, so it can answer the next question."""
    p, notes = q["price"], "".join(f"\n- {i['text']}" for i in q["issues"])
    head = (f"{q['name']}, {q['width']:.1f} x {q['height']:.1f} mm, {RATES['materials'][material]['name'].lower()} "
            f"{thickness:g} mm, quantity {quantity}. Demo rates, not a real price. ")
    if p is None:
        return head + "No price: the drawing can't be cut as it is." + notes
    return (head + f"Total EUR {p['total']:.2f}, EUR {p['each']:.2f} each (material {p['material']:.2f}, cutting "
            f"{p['cutting']:.2f}, setup {p['setup']:.2f})." + (f"\nCheck before cutting:{notes}" if notes else ""))


server = MCPServer("dxf-price-demo", title="DXF price demo", website_url=PAGE, extensions=[apps],
                   instructions="A demo that prices laser-cut parts from a DXF with made-up rates. Call open_price_window; "
                                "the user chooses the file in the window it opens.")


@server.custom_route("/", methods=["GET"])
async def home(_: Request) -> Response:
    return RedirectResponse(PAGE)


def app():
    """The web app. The address is public and has no accounts, so only the Host header is checked."""
    hosts = ["127.0.0.1:*", "localhost:*", *filter(None, [os.environ.get("RENDER_EXTERNAL_HOSTNAME")])]
    return server.streamable_http_app(stateless_http=True, json_response=True, transport_security=TransportSecuritySettings(
        allowed_hosts=hosts, validate_origin=False))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app(), host="0.0.0.0" if "RENDER" in os.environ else "127.0.0.1", port=int(os.environ.get("PORT", 8000)))
