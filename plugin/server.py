"""The plugin's local MCP server: everything the plugin runs, it runs from here."""

from __future__ import annotations

import atexit
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

ROOT = Path(__file__).resolve().parent
# The same locked project as this server, plus the pivot engine. The user's own uv or Python settings do not apply.
ENGINE = ["uv", "run", "--project", str(ROOT), "--frozen", "--isolated", "--no-dev", "--no-build", "--no-config",
          "--no-python-downloads", "--group", "engine", "pivot-app"]

server = FastMCP("serverside-pivot")
dashboards: dict[Path, tuple[subprocess.Popen, int]] = {}


def _absolute(path: str) -> Path:
    folder = Path(path)
    if not folder.is_absolute():
        raise ToolError(f"{path} is not an absolute path.")
    return folder.resolve()


def _pivot_app(*arguments: str) -> str:
    done = subprocess.run([*ENGINE, *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if done.returncode:
        raise ToolError(done.stderr.strip() or f"pivot-app stopped with code {done.returncode}.")
    return done.stdout


def _tool(title: str, *, reads: bool = False, destroys: bool = False):
    return server.tool(annotations=ToolAnnotations(
        title=title, readOnlyHint=reads, destructiveHint=destroys, openWorldHint=False), structured_output=False)


@_tool("Inspect a data file", reads=True)
def inspect_file(
    file: Annotated[str, Field(description="Absolute path of a CSV, TSV, Parquet or Excel file.")],
    sheet: Annotated[str | None, Field(description="Excel sheet name.")] = None,
    delimiter: str | None = None,
    encoding: Literal["utf-8", "utf-16", "latin-1"] | None = None,
) -> str:
    """Describe a data file: its columns, the questions to ask the user, and a proposed dashboard config.

    The first call downloads the pivot engine from PyPI, which can take a few minutes.
    """
    options = {"--sheet": sheet, "--delimiter": delimiter, "--encoding": encoding}
    return _pivot_app("inspect", str(_absolute(file)), *(f"{name}={value}" for name, value in options.items() if value))


@_tool("Build a pivot dashboard", destroys=True)
def build_dashboard(
    config: Annotated[str, Field(description="Absolute path of the JSON config.")],
    folder: Annotated[str, Field(description="Absolute path of the folder to create for the dashboard.")],
    replace: Annotated[bool, Field(description="Update a dashboard that this tool made before.")] = False,
) -> str:
    """Write the dashboard, then compare its totals with the data file. Returns the row count and grand totals."""
    project = _absolute(folder)
    if replace:
        _stop(project)
    return _pivot_app("build", str(_absolute(config)), str(project), *(["--replace"] if replace else []))


@_tool("Open a pivot dashboard")
def open_dashboard(
    folder: Annotated[str, Field(description="Absolute path of the dashboard's folder.")],
    port: Annotated[int, Field(ge=1024, le=65535)] = 8501,
) -> str:
    """Start a dashboard on this computer and return its address. It runs until it is stopped or the session ends."""
    project = _absolute(folder)
    if project in dashboards and dashboards[project][0].poll() is None:
        return f"http://127.0.0.1:{dashboards[project][1]}"
    if _answers(port):
        raise ToolError(f"Port {port} is taken. Choose another one.")
    process = subprocess.Popen([*ENGINE, "serve", str(project), "--port", str(port)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                               start_new_session=os.name != "nt")
    dashboards[project] = process, port
    deadline = time.monotonic() + 300  # The first start may still have to download the engine.
    while time.monotonic() < deadline:
        if process.poll() is not None:
            del dashboards[project]
            raise ToolError(process.stderr.read().strip() or "The dashboard stopped as it started.")
        if _answers(port):
            return f"http://127.0.0.1:{port}"
        time.sleep(0.3)
    _stop(project)
    raise ToolError("The dashboard did not start.")


@_tool("Stop a pivot dashboard")
def stop_dashboard(folder: Annotated[str, Field(description="Absolute path of the dashboard's folder.")]) -> str:
    """Stop a dashboard opened in this session. Its folder is kept."""
    return "Stopped." if _stop(_absolute(folder)) else "This dashboard was not running."


def _answers(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _stop(project: Path) -> bool:
    process, _ = dashboards.pop(project, (None, 0))
    if process is None or process.poll() is not None:
        return False
    # uv, pivot-app and Streamlit are three processes: end them together.
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], stdin=subprocess.DEVNULL, capture_output=True)
    else:
        os.killpg(process.pid, 15)
    process.wait(20)
    return True


@atexit.register
def _stop_all() -> None:
    for project in list(dashboards):
        _stop(project)


if __name__ == "__main__":
    server.run()
