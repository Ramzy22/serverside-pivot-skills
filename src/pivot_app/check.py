"""Compare what the pivot engine returns with separate SQL over the original file."""

from __future__ import annotations

import asyncio
import math
import uuid
from decimal import Decimal
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from .source import ident, load
from .spec import PivotAppError, load_spec

PAGE, MOST = 1_000, 20_000
SQL = {"sum": "sum({x})", "count": "count({x})", "count_distinct": "count(DISTINCT {x})", "avg": "avg({x})",
       "min": "min({x})", "max": "max({x})", # On decimals, DuckDB rounds the median to the column's own scale.
       "median": "median(CAST({x} AS DOUBLE))",
       "weighted_avg": "sum(CAST({x} AS DOUBLE) * {w}) FILTER ({x} IS NOT NULL AND {w} IS NOT NULL)"
                       " / nullif(sum({w}) FILTER ({x} IS NOT NULL AND {w} IS NOT NULL), 0)"}


def check(project: Path) -> dict:
    """Check every total of the project's rows, then of its columns. Raises on the first difference."""
    project = Path(project)
    spec = load_spec(project / "pivot.json")
    table = pq.read_table(project / "data.parquet")
    with duckdb.connect() as con:
        rows = load(con, spec, project)
        if rows != table.num_rows:
            raise PivotAppError(f"The file now has {rows:,} rows and the dashboard {table.num_rows:,}. Build it again.")
        adapter = _adapter(table)
        result = {"rows": rows, "values_checked": 0, "groups_checked": 0, "groups_skipped": 0, "totals": {}}
        for axis in filter(None, (spec["rows"], spec.get("cols", []))):
            expected = _expected(con, axis, spec["values"])
            seen = _engine_rows(adapter, axis, spec["values"], len(expected))
            _compare(axis, spec["values"], expected, seen, result)
    return result


def _adapter(table):
    from pivot_engine import create_tanstack_adapter

    adapter = create_tanstack_adapter(backend_uri=f":memory:check_{uuid.uuid4().hex}")
    adapter.load_data(table, "data")
    return adapter


def _expected(con, axis, values):
    """Every group of every depth, keyed by its path. The grand total has the path ()."""
    measures = ", ".join(SQL[v["agg"]].format(x=ident(v["field"]), w=ident(v.get("weight", v["field"]))) for v in values)
    expected = {}
    for depth in range(len(axis) + 1):
        path = "".join(f"{ident(name)}, " for name in axis[:depth])
        group = f" GROUP BY {', '.join(map(ident, axis[:depth]))}" if depth else ""
        for row in con.execute(f"SELECT {path}{measures} FROM data{group}").fetchall():
            expected[row[:depth]] = row[depth:]
    return expected


def _engine_rows(adapter, axis, values, count):
    from pivot_engine import PivotRequestContext, PivotRuntimeService, PivotViewState

    service = PivotRuntimeService(adapter_getter=lambda: adapter)
    view = PivotViewState(row_fields=axis, col_fields=[], expanded=True, val_configs=[
        {"field": v["field"], "agg": v["agg"], **({"weightField": v["weight"]} if "weight" in v else {})} for v in values])

    async def read():
        found = {}
        for start in range(0, min(count, MOST), PAGE):
            context = PivotRequestContext(
                table="data", trigger_prop="pivot.viewport", start_row=start, end_row=start + PAGE - 1,
                viewport_active=True, needs_col_schema=True, include_grand_total=True)
            response = await service.process_async(view, context)
            if response.status != "data":
                raise PivotAppError(f"The pivot engine refused the view: {response.status} {getattr(response, 'message', '')}")
            for row in response.data:
                path = () if row.get("_isTotal") else tuple(row.get(name) for name in axis[: row["depth"] + 1])
                found[path] = row
        return found

    return asyncio.run(read())


def _compare(axis, values, expected, seen, result):
    if () not in seen:
        raise PivotAppError("The pivot engine returned no grand total.")
    unknown = [path for path in seen if path not in expected]
    if unknown or (len(expected) <= MOST and len(seen) != len(expected)):
        raise PivotAppError(f"Groups differ on {' > '.join(axis)}: {len(expected)} in the file, {len(seen)} in the pivot.")
    for path, row in seen.items():
        for value, wanted in zip(values, expected[path]):
            name = f"{value['field']}_{value['agg']}"
            if name not in row:
                raise PivotAppError(f"The pivot engine returned no {name}.")
            if not _same(row[name], wanted, exact=value["agg"] in {"sum", "count", "count_distinct", "min", "max"}):
                where = " > ".join(map(str, path)) or "Grand total"
                raise PivotAppError(f"Wrong total. {where}, {name}: the pivot shows {row[name]} and the file gives {wanted}.")
            result["values_checked"] += 1
            if not path:
                result["totals"][name] = None if wanted is None else str(wanted)
    result["groups_checked"] += len(seen)
    result["groups_skipped"] += len(expected) - len(seen)


def _same(got, wanted, exact):
    if got is None or wanted is None:
        return got is None and wanted is None
    if exact and not isinstance(wanted, float):
        if isinstance(wanted, (int, Decimal)) and not isinstance(wanted, bool):
            return not isinstance(got, float) and Decimal(got) == Decimal(wanted)
        return got == wanted or str(got) == str(wanted)
    return math.isclose(float(got), float(wanted), rel_tol=1e-9, abs_tol=1e-9)
