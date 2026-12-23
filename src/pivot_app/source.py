"""Read a file as text, then type its columns without ever guessing or rounding."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import duckdb
import pyarrow as pa

from .spec import PivotAppError

SUFFIXES = {".csv", ".tsv", ".parquet", ".xlsx"}
CURRENCIES = "$€£¥"
SPACES = " \u00a0\u202f'"


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def resolve(source: dict, base: Path) -> Path:
    text = source["file"]
    if "://" in text or any(mark in text for mark in "*?["):
        raise PivotAppError(f"{text!r} must be one local file, not an address or a pattern.")
    path = (Path(base) / text).resolve()
    if path.suffix.lower() not in SUFFIXES:
        raise PivotAppError(f"{path.name}: use a .csv, .tsv, .parquet or .xlsx file.")
    if not path.is_file():
        raise PivotAppError(f"File not found: {path}")
    if "sheet" in source and path.suffix.lower() != ".xlsx":
        raise PivotAppError("sheet only applies to an Excel file.")
    return path


def read_raw(con: duckdb.DuckDBPyConnection, source: dict, base: Path) -> None:
    """Create the view or table ``raw``. Every column is text, except in Parquet files, which have types."""
    path = resolve(source, base)
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        con.register("workbook", _read_sheet(path, source.get("sheet")))
        con.execute("CREATE TABLE raw AS SELECT * FROM workbook")
        return
    try:
        if suffix == ".parquet":
            con.execute(f"CREATE TABLE raw AS SELECT * FROM read_parquet({literal(str(path))})")
        else:
            options = "header = true, all_varchar = true, sample_size = -1, strict_mode = true"
            options += f", encoding = {literal(source.get('encoding', 'utf-8'))}"
            delimiter = source.get("delimiter") or ("\t" if suffix == ".tsv" else None)
            if delimiter:
                options += f", delim = {literal(delimiter)}"
            con.execute(f"CREATE TABLE raw AS SELECT * FROM read_csv({literal(str(path))}, {options})")
    except duckdb.Error as exc:
        hint = " If it was saved by Excel, set source.encoding to latin-1." if "utf" in str(exc).lower() else ""
        raise PivotAppError(f"Cannot read {path.name}: {str(exc).splitlines()[0]}{hint}") from exc
    if not con.execute("SELECT count(*) FROM raw").fetchone()[0]:
        raise PivotAppError(f"{path.name} has no data rows.")


def _read_sheet(path: Path, sheet: str | None) -> pa.Table:
    import openpyxl

    try:
        values = openpyxl.load_workbook(path, read_only=True, data_only=True)
        formulas = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except Exception as exc:  # openpyxl raises many types for a damaged workbook
        raise PivotAppError(f"Cannot read {path.name}: {exc}") from exc
    try:
        names = [name for name in values.sheetnames if values[name].sheet_state == "visible"]
        if sheet is None and len(names) != 1:
            raise PivotAppError(f"{path.name} has several sheets. Ask the user which one to use, then set source.sheet: {', '.join(names)}.")
        sheet = sheet or names[0]
        if sheet not in values.sheetnames:
            raise PivotAppError(f"{path.name} has no sheet {sheet!r}. It has: {', '.join(names)}.")
        rows = []
        for number, (cells, written) in enumerate(
            zip(values[sheet].iter_rows(values_only=True), formulas[sheet].iter_rows(values_only=True)), 1
        ):
            for value, formula in zip(cells, written):
                if value is None and isinstance(formula, str) and formula.startswith("="):
                    raise PivotAppError(f"Row {number} has a formula with no saved result. Open the file in Excel, save it and retry.")
                if isinstance(value, str) and value.startswith("#") and isinstance(formula, str) and formula.startswith("="):
                    raise PivotAppError(f"Row {number} has a formula error ({value}).")
            if any(value is not None for value in cells):
                rows.append(cells)
    finally:
        values.close()
        formulas.close()
    if len(rows) < 2:
        raise PivotAppError(f"{path.name}, sheet {sheet!r}: a header row and data rows are needed.")
    header = ["" if name is None else str(name).strip() for name in rows[0]]
    while header and not header[-1] and all(len(row) < len(header) or row[len(header) - 1] is None for row in rows[1:]):
        header.pop()
    if not all(header) or len({name.lower() for name in header}) != len(header):
        raise PivotAppError(f"{path.name}, sheet {sheet!r}: the first row must hold one distinct name per column.")
    columns = {}
    for place, name in enumerate(header):
        cells = [row[place] if place < len(row) else None for row in rows[1:]]
        dates = [cell for cell in cells if isinstance(cell, datetime)]
        midnight = all(cell.time() == time(0) for cell in dates)
        columns[name] = pa.array([_cell_text(cell, midnight) for cell in cells], pa.string())
    return pa.table(columns)


def _cell_text(cell, midnight: bool) -> str | None:
    if cell is None:
        return None
    if isinstance(cell, bool):
        return "true" if cell else "false"
    if isinstance(cell, datetime):
        return cell.date().isoformat() if midnight else cell.isoformat(sep=" ")
    if isinstance(cell, date):
        return cell.isoformat()
    if isinstance(cell, float):
        return str(int(cell)) if cell.is_integer() and abs(cell) < 2**53 else repr(cell)
    return str(cell)


def text_of(name: str) -> str:
    """The trimmed text of a raw column, with blanks as NULL."""
    return f"nullif(trim(CAST({ident(name)} AS VARCHAR)), '')"


def plain_number(text: str, mark: str) -> str:
    """SQL for a number written plainly, as 1234.5, or NULL when ``text`` is not one in this notation."""
    group = ("," if mark == "." else ".") + SPACES
    point = "[.]" if mark == "." else ","
    bare = f"trim(translate({text}, {literal(CURRENCIES)}, ''))"
    signed = f"regexp_replace({bare}, '^\\((.*)\\)$', '-\\1')"
    signed = f"regexp_replace({signed}, '^([-+])\\s+', '\\1')"
    shape = f"^[-+]?(([0-9]+|[0-9]{{1,3}}([{group}][0-9]{{3}})+)({point}[0-9]*)?|{point}[0-9]+)$"
    return (f"CASE WHEN regexp_full_match({signed}, {literal(shape)}) "
            f"THEN replace(translate({signed}, {literal(group)}, ''), ',', '.') END")


def typed(name: str, column: dict, native: str) -> str:
    """SQL that types a raw column. It yields NULL for a value it cannot represent exactly."""
    kind, text = column["type"], text_of(name)
    if kind == "text":
        return text
    if kind == "boolean":
        return f"CASE lower({text}) WHEN 'true' THEN true WHEN 'false' THEN false END"
    if kind in {"date", "timestamp"}:
        target = "DATE" if kind == "date" else "TIMESTAMP"
        if native != "VARCHAR":
            value = f"TRY_CAST({ident(name)} AS {target})"
            # A time of day is not dropped silently.
            return f"CASE WHEN CAST({value} AS TIMESTAMP) = TRY_CAST({ident(name)} AS TIMESTAMP) THEN {value} END"
        if "date_format" in column:
            return f"CAST(try_strptime({text}, {literal(column['date_format'])}) AS {target})"
        return f"CASE WHEN regexp_matches({text}, '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') THEN TRY_CAST({text} AS {target}) END"
    if kind == "number":
        if native != "VARCHAR":
            return f"TRY_CAST({ident(name)} AS DOUBLE)"
        plain = plain_number(text, column.get("decimal_mark", "."))
        return f"TRY_CAST(coalesce({plain}, CASE WHEN regexp_full_match({text}, '[-+]?[0-9.]+[eE][-+]?[0-9]+') THEN {text} END) AS DOUBLE)"
    scale = column.get("scale", 0)
    plain = text if native != "VARCHAR" else plain_number(text, column.get("decimal_mark", "."))
    # Digits beyond the scale would be rounded away, so they make the value invalid.
    exact = f"CASE WHEN length(rtrim(regexp_extract({plain}, '[.]([0-9]*)$', 1), '0')) <= {scale} THEN {plain} END"
    target = "BIGINT" if kind == "integer" else f"DECIMAL(18, {scale})"
    whole = f"regexp_replace({exact}, '[.]0*$', '')" if kind == "integer" else exact
    return f"TRY_CAST({whole} AS {target})"


def load(con: duckdb.DuckDBPyConnection, spec: dict, base: Path) -> int:
    """Create the typed table ``data`` from the config's file. Returns its row count."""
    read_raw(con, spec["source"], base)
    native = {name: kind for name, kind, *_ in con.execute("DESCRIBE raw").fetchall()}
    missing = [name for name in spec["columns"] if name not in native]
    if missing:
        raise PivotAppError(f"Not in the file: {', '.join(missing)}. It has: {', '.join(native)}.")
    problems = []
    for name, column in spec["columns"].items():
        value, text = typed(name, column, native[name]), text_of(name)
        bad, example = con.execute(
            f"SELECT count(*), min({text}) FROM raw WHERE {text} IS NOT NULL AND ({value}) IS NULL").fetchone()
        if bad:
            what = f"decimal with {column['scale']} digits" if column["type"] == "decimal" else column["type"]
            problems.append(f"{name}: {bad} value(s) are not a valid {what}, for example {example!r}")
        if column["type"] in {"decimal", "number", "integer"}:
            symbols = [symbol for symbol in CURRENCIES if con.execute(
                f"SELECT count(*) FROM raw WHERE contains({text}, {literal(symbol)})").fetchone()[0]]
            if len(symbols) > 1:
                problems.append(f"{name}: it mixes currencies ({' '.join(symbols)}), which cannot be added up")
    if problems:
        raise PivotAppError("The file does not match the config.\n- " + "\n- ".join(problems))
    fields = [f"{typed(name, column, native[name])} AS {ident(name)}" for name, column in spec["columns"].items()]
    con.execute(f"CREATE TABLE typed AS SELECT {', '.join(fields)} FROM raw")
    periods = "".join(f", {_period(period)} AS {ident(period['name'])}" for period in spec.get("periods", []))
    con.execute(f"CREATE TABLE data AS SELECT *{periods} FROM typed")
    if spec.get("key"):
        keys = ", ".join(map(ident, spec["key"]))
        empty = con.execute(f"SELECT count(*) FROM data WHERE {' OR '.join(ident(k) + ' IS NULL' for k in spec['key'])}").fetchone()[0]
        if empty:
            raise PivotAppError(f"{empty} row(s) have no key ({', '.join(spec['key'])}).")
        repeated = con.execute(f"SELECT {keys}, count(*) FROM data GROUP BY ALL HAVING count(*) > 1 ORDER BY ALL LIMIT 1").fetchone()
        if repeated:
            raise PivotAppError(f"The key {', '.join(spec['key'])} is repeated: {', '.join(map(str, repeated[:-1]))} is on {repeated[-1]} rows.")
    return con.execute("SELECT count(*) FROM data").fetchone()[0]


def _period(period: dict) -> str:
    value = ident(period["from"])
    if period["unit"] == "quarter":
        return f"strftime({value}, '%Y') || '-Q' || quarter({value})"
    return f"strftime({value}, {literal('%Y' if period['unit'] == 'year' else '%Y-%m')})"
