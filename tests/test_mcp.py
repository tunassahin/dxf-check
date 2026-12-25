"""The MCP server, called the way an assistant calls it: through a client."""

import asyncio
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp.server.mcpserver")

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from dxfcheck import FEEDS, check_file, summary
from dxfcheck.mcp_server import server

ROOT = Path(__file__).resolve().parent.parent
DRAFT, FIXED = ROOT / "examples" / "bracket-draft.dxf", ROOT / "examples" / "bracket.dxf"


def call(to=server, **arguments):
    async def go():
        async with Client(to) as client:
            r = await client.call_tool("check_dxf", arguments)
            return r.is_error, r.content[0].text
    return asyncio.run(go())


def test_same_answer_as_the_library():
    for path in (DRAFT, FIXED):
        error, text = call(path=str(path), thickness=3)
        assert not error
        assert summary(check_file(path, thickness=3)) in text
    assert "No issues found" in text


def test_limits_reach_the_check():
    assert "[small-hole]" in call(path=str(FIXED), thickness=3, hole_factor=5)[1]
    assert "[small-hole]" not in call(path=str(FIXED), thickness=3)[1]


@pytest.mark.parametrize("name,content,says", [
    ("part.txt", "0\nEOF\n", "not a .dxf"),
    ("binary.dxf", "AutoCAD Binary DXF\r\n\x1a\x00", "ASCII"),
    ("missing.dxf", None, "No file at"),
])
def test_errors_are_explained(tmp_path, name, content, says):
    f = tmp_path / name
    if content is not None:
        f.write_text(content)
    error, text = call(path=str(f), thickness=2)
    assert error and says in text


def test_bad_arguments_are_refused():
    assert call(path=str(FIXED), thickness=0)[0]
    assert call(path=str(FIXED))[0]                        # the thickness has no default on purpose
    assert call(path=str(FIXED), thickness=3, material="wood")[0]


def test_tool_is_read_only_and_lists_every_material():
    async def go():
        async with Client(server) as client:
            return (await client.list_tools()).tools
    tool, = asyncio.run(go())
    assert tool.annotations.read_only_hint
    assert set(tool.input_schema["properties"]["material"]["enum"]) == set(FEEDS)


def test_over_stdio():
    """A real process, as Claude Desktop starts it."""
    error, text = call(StdioServerParameters(command=sys.executable, args=["-m", "dxfcheck.mcp_server"], cwd=str(ROOT)),
                       path=str(DRAFT), thickness=3)
    assert not error and "4 issues" in text


def test_the_command_that_the_registry_starts():
    """`dxfcheck mcp`, and one version everywhere."""
    import json
    import dxfcheck
    error, text = call(StdioServerParameters(command=sys.executable, args=["-m", "dxfcheck", "mcp"], cwd=str(ROOT)),
                       path=str(DRAFT), thickness=3)
    assert not error and "4 issues" in text
    entry = json.loads((ROOT / "server.json").read_text())
    package, = entry["packages"]
    assert entry["version"] == package["version"] == dxfcheck.__version__
    assert len(entry["description"]) <= 100
    assert f"<!-- mcp-name: {entry['name']} -->" in (ROOT / "README.md").read_text()
