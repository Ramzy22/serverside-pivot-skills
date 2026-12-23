"""Write a standalone Streamlit project from a config."""

from __future__ import annotations

import json
import shutil
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

import duckdb

from .source import literal, load, resolve
from .spec import PivotAppError

MARKER = "pivot.json"
TEMPLATES = ("app.py", "dashboard.py")


def build(spec: dict, base: Path, output: Path, replace: bool = False) -> int:
    """Build into ``output``. Only a folder this command made can be replaced. Returns the row count."""
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        if not (output / MARKER).is_file():
            raise PivotAppError(f"{output} is not empty and was not made by pivot-app. Choose another folder.")
        if not replace:
            raise PivotAppError(f"{output} already holds a dashboard. Pass --replace to update it.")
    with duckdb.connect() as con:
        rows = load(con, spec, base)  # Nothing is written if the data is refused.
        output.mkdir(parents=True, exist_ok=True)
        con.execute(f"COPY data TO {literal(str(output / 'data.parquet'))} (FORMAT parquet)")
    saved = {**spec, "source": {**spec["source"], "file": str(resolve(spec["source"], base))}}
    (output / MARKER).write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name in TEMPLATES:
        with files("pivot_app").joinpath("templates", name).open("rb") as source, (output / name).open("wb") as target:
            shutil.copyfileobj(source, target)
    (output / "requirements.txt").write_text(f"serverside-pivot[streamlit]=={version('serverside-pivot')}\n", encoding="utf-8")
    # The page takes the pivot's theme, not the browser's.
    (output / ".streamlit").mkdir(exist_ok=True)
    (output / ".streamlit" / "config.toml").write_text(
        f'[theme]\nbase = "{spec.get("theme", "light")}"\n\n[browser]\ngatherUsageStats = false\n', encoding="utf-8")
    return rows
