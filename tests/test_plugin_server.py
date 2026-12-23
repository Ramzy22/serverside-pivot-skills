"""The plugin's MCP server, started as .mcp.json starts it."""

import asyncio
import json
import shutil
import socket
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PLUGIN = Path(__file__).parents[1] / "plugin"
pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")


def run(steps):
    declared = json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]["pivot"]
    arguments = [value.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)) for value in declared["args"]]

    async def session():
        async with stdio_client(StdioServerParameters(command=declared["command"], args=arguments)) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                await steps(client)

    asyncio.run(session())


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_tools_are_annotated():
    async def steps(client):
        tools = {tool.name: tool.annotations for tool in (await client.list_tools()).tools}
        assert set(tools) == {"inspect_file", "build_dashboard", "open_dashboard", "stop_dashboard"}
        assert all(hints.title and hints.readOnlyHint is not None and hints.destructiveHint is not None for hints in tools.values())

    run(steps)


def test_file_to_open_dashboard(tmp_path):
    data = tmp_path / "commandes été.csv"
    data.write_text("order_id,region,amount\n001,Nord,10.10\n002,Süd,5.05\n", encoding="utf-8")
    config, folder, port = tmp_path / "orders.json", tmp_path / "dashboard", free_port()

    async def call(client, name, **arguments):
        result = await client.call_tool(name, arguments)
        return result.isError, result.content[0].text

    async def steps(client):
        failed, text = await call(client, "inspect_file", file=str(data))
        assert not failed, text
        proposed = json.loads(text)["proposed_config"]
        config.write_text(json.dumps(proposed, ensure_ascii=False), encoding="utf-8")
        failed, text = await call(client, "build_dashboard", config=str(config), folder=str(folder))
        assert not failed and '"check": "passed"' in text and "15.15" in text, text
        failed, text = await call(client, "build_dashboard", config=str(config), folder=str(folder))
        assert failed and "error:" in text  # An existing folder is never overwritten unasked.
        failed, address = await call(client, "open_dashboard", folder=str(folder), port=port)
        assert not failed, address
        assert urllib.request.urlopen(f"{address}/_stcore/health", timeout=20).read() == b"ok"
        assert await call(client, "stop_dashboard", folder=str(folder)) == (False, "Stopped.")
        with pytest.raises(OSError):
            urllib.request.urlopen(address, timeout=2)
        failed, text = await call(client, "inspect_file", file="orders.csv")
        assert failed and "absolute path" in text
        assert not (await call(client, "open_dashboard", folder=str(folder), port=port))[0]  # Left open: the exit must end it.

    run(steps)
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=2)
