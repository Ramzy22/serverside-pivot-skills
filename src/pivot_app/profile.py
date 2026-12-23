"""Describe a file, propose a config, and list what only the user can decide."""

from __future__ import annotations

import re
from pathlib import Path

import duckdb

from .source import CURRENCIES, ident, literal, plain_number, read_raw, text_of

DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y", "%d-%m-%Y", "%m-%d-%Y"]
TIME_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"]
IDENTIFIER = re.compile(r"(^|[_\s-])(id|code|key|zip|postcode|postal|phone|sku|ref|reference|number|no|year)$|[a-z]Id$", re.I)
RATIO = re.compile(r"rate|ratio|percent|pct|%|price|margin|share|average|avg|score", re.I)


def profile(source: dict, base: Path) -> dict:
    with duckdb.connect() as con:
        read_raw(con, source, base)
        total = con.execute("SELECT count(*) FROM raw").fetchone()[0]
        columns, questions = [], []
        for name, native, *_ in con.execute("DESCRIBE raw").fetchall():
            columns.append(_column(con, name, native, total, questions))
        return {"rows": total, "columns": columns, "questions": questions,
                "proposed_config": _propose(source, columns, total, questions)}


def _column(con, name, native, total, questions):
    text = text_of(name)
    filled, distinct = con.execute(f"SELECT count({text}), count(DISTINCT {text}) FROM raw").fetchone()
    samples = [value for (value,) in con.execute(
        f"SELECT v FROM (SELECT DISTINCT {text} AS v FROM raw) WHERE v IS NOT NULL ORDER BY v LIMIT 3").fetchall()]
    kind = _native_type(con, name, native) if native != "VARCHAR" else _text_type(con, name, text, filled, questions)
    return {"name": name, "config": kind, "blank": total - filled, "distinct": distinct, "examples": samples}


def _native_type(con, name, native):
    if native.startswith("DECIMAL"):
        scale = int(native.rstrip(")").split(",")[1])
        return {"type": "decimal", "scale": scale} if scale <= 9 else {"type": "number"}
    if native in {"DOUBLE", "FLOAT"}:
        return {"type": "number"}
    if native.lstrip("U") in {"TINYINT", "SMALLINT", "INTEGER", "BIGINT"}:
        return {"type": "text"} if IDENTIFIER.search(name) else {"type": "integer"}
    if native == "DATE":
        return {"type": "date"}
    if native.startswith("TIMESTAMP"):
        return {"type": "timestamp"}
    return {"type": "boolean"} if native == "BOOLEAN" else {"type": "text"}


def _text_type(con, name, text, filled, questions):
    def every(condition):
        return filled and con.execute(f"SELECT count(*) FROM raw WHERE {text} IS NOT NULL AND NOT coalesce({condition}, false)").fetchone()[0] == 0

    def some(condition):
        return con.execute(f"SELECT count(*) FROM raw WHERE {condition}").fetchone()[0] > 0

    if not filled:
        return {"type": "text"}
    if every(f"lower({text}) IN ('true', 'false')"):
        return {"type": "boolean"}
    dates = [form for form in DATE_FORMATS if every(f"try_strptime({text}, {literal(form)}) IS NOT NULL")]
    if dates:
        if len(dates) > 1:
            example = con.execute(f"SELECT min({text}) FROM raw").fetchone()[0]
            questions.append({"column": name, "ask": f"Is {example} written day first ({dates[0]}) or month first ({dates[1]})? The file fits both.", "options": dates})
        return {"type": "date", "date_format": dates[0]}
    for form in TIME_FORMATS:
        if every(f"try_strptime({text}, {literal(form)}) IS NOT NULL"):
            return {"type": "timestamp", "date_format": form}
    if some(f"regexp_matches({text}, '^0[0-9]+$')"):
        return {"type": "text"}
    marks = [mark for mark in ".," if every(f"{plain_number(text, mark)} IS NOT NULL")]
    if marks:
        symbols = [symbol for symbol in CURRENCIES if some(f"contains({text}, {literal(symbol)})")]
        if len(symbols) > 1:
            questions.append({"column": name, "ask": f"It mixes currencies ({' '.join(symbols)}). Which file or column gives them in one currency?"})
        scales = {}
        for mark in marks:
            scales[mark] = con.execute(
                f"SELECT max(length(regexp_extract({plain_number(text, mark)}, '[.]([0-9]*)$', 1))) FROM raw").fetchone()[0]
        mark = marks[0]
        if len(marks) > 1 and scales["."] != scales[","]:
            example = con.execute(f"SELECT min({text}) FROM raw WHERE regexp_matches({text}, '[.,]')").fetchone()[0]
            questions.append({"column": name, "ask": f"In {example}, is the mark a decimal or a thousands separator? The file fits both.", "options": [".", ","]})
        extra = {"decimal_mark": ","} if mark == "," else {}
        longest = con.execute(f"SELECT max(length(regexp_replace({plain_number(text, mark)}, '[^0-9]', '', 'g'))) FROM raw").fetchone()[0]
        if scales[mark] == 0:
            return {"type": "text"} if IDENTIFIER.search(name) or longest > 18 else {"type": "integer", **extra}
        return {"type": "decimal", "scale": scales[mark], **extra} if scales[mark] <= 9 and longest <= 18 else {"type": "number", **extra}
    if every(f"TRY_CAST({text} AS DOUBLE) IS NOT NULL AND isfinite(TRY_CAST({text} AS DOUBLE))"):
        return {"type": "number"}
    return {"type": "text"}


def _propose(source, columns, total, questions):
    config = {"version": 1, "title": Path(source["file"]).stem.replace("_", " ").replace("-", " ").strip().capitalize(),
              "source": source, "columns": {column["name"]: column["config"] for column in columns}}
    numbers = [c for c in columns if c["config"]["type"] in {"decimal", "number", "integer"}]
    groups = sorted((c for c in columns if c["config"]["type"] in {"text", "boolean"} and 1 < c["distinct"] <= 200 and c["distinct"] < total),
                    key=lambda c: c["distinct"])
    dates = [c for c in columns if c["config"]["type"] in {"date", "timestamp"}]
    keys = [c["name"] for c in columns if IDENTIFIER.search(c["name"]) and c["distinct"] == total and not c["blank"]]
    if keys:
        config["key"] = keys[:1]
    if dates:
        name = f"{dates[0]['name']}_month"
        if name not in config["columns"]:
            config["periods"] = [{"name": name, "from": dates[0]["name"], "unit": "month"}]
            config["cols"] = [name]
    config["rows"] = [c["name"] for c in groups[:2]] or [columns[0]["name"]]
    if not groups:
        questions.append({"ask": "No column looks like a category. Which column should group the rows?"})
    config["values"] = []
    for column in numbers:
        ratio = RATIO.search(column["name"])
        config["values"].append({"field": column["name"], "agg": "avg" if ratio else "sum"})
        if ratio:
            questions.append({"column": column["name"], "ask": "Adding this up is probably wrong. Is a plain average right, or should it be weighted, and by which column?"})
    if not numbers:
        config["values"] = [{"field": columns[0]["name"], "agg": "count", "label": "Rows"}]
    elif len(numbers) > 1:
        questions.append({"ask": f"Which of these numbers matter: {', '.join(c['name'] for c in numbers)}?"})
    return config
