"""The price demo: the sum by hand, the same sum in the window, and the connector called through a client."""

import asyncio
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from demo.build import window, window_document
from demo.pricing import RATES, price, quote

ROOT = Path(__file__).resolve().parent.parent
FIXED, DRAFT = (ROOT / "examples" / f"{n}.dxf" for n in ("bracket", "bracket-draft"))


def test_price_by_hand():
    # 160 x 90 with 5 mm around it is 170 x 100; 3 mm of steel at 7850 kg/m3 is 0.40035 kg
    p = price(160, 90, 20, "mild-steel", 3, 10)
    assert p["material"] == pytest.approx(0.40035 * 1.6 * 10 * 1.25, abs=0.005)
    assert p["cutting"] == pytest.approx(20 / 3600 * 90 * 10 * 1.25, abs=0.005)
    assert p["total"] == pytest.approx(p["material"] + p["cutting"] + 15)
    assert p["each"] == pytest.approx(p["total"] / 10, abs=0.005)


def test_a_drawing_that_cannot_be_cut_gets_no_price():
    q = quote(DRAFT.read_bytes(), "draft", "mild-steel", 3, 10)
    assert q["price"] is None and q["issues"][0]["stops"] and "Open contour" in q["issues"][0]["text"]
    ok = quote(FIXED.read_bytes(), "fixed", "mild-steel", 3, 10)
    assert ok["price"]["total"] > 0 and not ok["issues"]
    assert ok["path"].count("M") == ok["path"].count("Z") == ok["pierces"]


@pytest.mark.parametrize("material,thickness,quantity,says", [
    ("oak", 3, 1, "Material"), ("mild-steel", 4, 1, "1, 2, 3, 5 mm"), ("mild-steel", 3, 0, "Quantity")])
def test_wrong_inputs_are_explained(material, thickness, quantity, says):
    with pytest.raises(ValueError, match=says):
        quote(FIXED.read_bytes(), "x", material, thickness, quantity)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_window_has_the_same_sum(tmp_path):
    rnd = random.Random(1)
    cases = [[rnd.uniform(5, 2000), rnd.uniform(5, 1000), rnd.uniform(1, 900), rnd.choice(list(RATES["materials"])),
              rnd.choice(RATES["thicknesses"]), rnd.randint(1, 10000)] for _ in range(500)]
    js = tmp_path / "window.js"
    js.write_text(window().split("<script>")[1].split("</script>")[0])
    run = f"const {{price}} = require({json.dumps(str(js))}); console.log(JSON.stringify({json.dumps(cases)}.map((c) => price(...c))))"
    got = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True, check=True).stdout)
    assert got == [price(*c) for c in cases]


def test_the_connector():
    pytest.importorskip("mcp.server.apps")
    from mcp.client import Client

    from demo.server import WINDOW, server

    async def go():
        async with Client(server) as c:
            tools = {t.name: t.meta["ui"] for t in (await c.list_tools()).tools}
            page = (await c.read_resource(WINDOW)).contents[0]
            args = {"material": "stainless", "thickness": 2, "quantity": 25, "name": "part.dxf"}
            return (tools, page, await c.call_tool("price_dxf", {**args, "dxf": FIXED.read_text()}),
                    await c.call_tool("price_dxf", {**args, "sample": "bracket-draft"}),
                    await c.call_tool("price_dxf", {**args, "dxf": "not a drawing"}))
    tools, page, good, draft, bad = asyncio.run(go())
    assert tools["price_dxf"]["visibility"] == ["app"]           # the assistant opens the window, the window asks for prices
    assert {t["resourceUri"] for t in tools.values()} == {WINDOW}
    assert page.mime_type == "text/html;profile=mcp-app" and page.text == window_document()
    assert good.structured_content["price"] == quote(FIXED.read_bytes(), "", "stainless", 2, 25)["price"]
    assert "not a real price" in good.content[0].text
    assert draft.structured_content["price"] is None and not draft.is_error
    assert bad.is_error and bad.content[0].text == "Nothing to cut found in this drawing."
