"""The pivot-app command."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .spec import PivotAppError, load_spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot-app", description="Turn a file into a checked pivot dashboard.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("inspect", help="describe a file and propose a config")
    command.add_argument("file")
    command.add_argument("--sheet")
    command.add_argument("--delimiter")
    command.add_argument("--encoding", choices=["utf-8", "utf-16", "latin-1"])
    command = commands.add_parser("validate", help="check a config, without reading its data")
    command.add_argument("config", type=Path)
    command = commands.add_parser("build", help="write the dashboard, then check its totals")
    command.add_argument("config", type=Path)
    command.add_argument("output", type=Path)
    command.add_argument("--replace", action="store_true", help="update a dashboard this command made")
    command = commands.add_parser("check", help="compare a dashboard's totals with its file")
    command.add_argument("project", type=Path)
    command = commands.add_parser("serve", help="open a dashboard on this computer")
    command.add_argument("project", type=Path)
    command.add_argument("--port", type=int, default=8501)
    options = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        return _run(options)
    except PivotAppError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(options) -> int:
    if options.command == "inspect":
        from .profile import profile

        source = {"file": str(Path(options.file).resolve()) if "://" not in options.file else options.file}
        source.update({name: getattr(options, name) for name in ("sheet", "delimiter", "encoding") if getattr(options, name)})
        print(json.dumps(profile(source, Path.cwd()), indent=2, ensure_ascii=False))
    elif options.command == "validate":
        load_spec(options.config)
        print("The config is valid.")
    elif options.command == "build":
        from .build import build

        build(load_spec(options.config), options.config.resolve().parent, options.output, options.replace)
        _report(options.output)
    elif options.command == "check":
        _report(options.project)
    else:
        if not (options.project / "app.py").is_file():
            raise PivotAppError(f"{options.project} holds no dashboard.")
        # Headless: otherwise Streamlit's first run on a computer waits for an email address.
        return subprocess.call(
            [sys.executable, "-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1",
             "--server.port", str(options.port), "--server.headless", "true", "--browser.gatherUsageStats", "false"], cwd=options.project)
    return 0


def _report(project: Path) -> None:
    from .check import check

    print(json.dumps({"project": str(project.resolve()), "check": "passed", **check(project)}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
