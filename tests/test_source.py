"""Reading and typing files: exact values, or a clear refusal."""

import copy
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import openpyxl
import pytest

from pivot_app.profile import profile
from pivot_app.source import load
from pivot_app.spec import PivotAppError, validate_spec

FIXTURES = Path(__file__).parent / "fixtures"
SPEC = {
    "version": 1, "title": "Sales", "source": {"file": "before.csv"},
    "columns": {"order_id": {"type": "text"}, "region": {"type": "text"}, "amount_usd": {"type": "decimal", "scale": 2}},
    "key": ["order_id"], "rows": ["region"], "values": [{"field": "amount_usd", "agg": "sum"}],
}


def read(tmp_path, text, columns, **spec):
    (tmp_path / "f.csv").write_text(text, encoding="utf-8")
    source = {"file": "f.csv", **spec.pop("source", {})}
    with duckdb.connect() as con:
        load(con, {"source": source, "columns": columns, **spec}, tmp_path)
        return con.execute("SELECT * FROM data").fetchall()


def test_identifiers_keep_their_zeros_and_amounts_their_cents():
    with duckdb.connect() as con:
        assert load(con, SPEC, FIXTURES) == 6
        assert con.execute("SELECT order_id, amount_usd FROM data ORDER BY 1 LIMIT 1").fetchone() == ("001", Decimal("30000.00"))


@pytest.mark.parametrize("text, column, wanted", [
    ('"1,234.50"', {}, "1234.50"), ('"$1,234.5"', {}, "1234.50"), ("(12.30)", {}, "-12.30"), ("- 5", {}, "-5.00"),
    (".5", {}, "0.50"), ('"1.234,56"', {"decimal_mark": ","}, "1234.56"), ('"1 234,56 €"', {"decimal_mark": ","}, "1234.56"),
    ('"1\u202f234,56"', {"decimal_mark": ","}, "1234.56"), ("7.100", {}, "7.10"),
])
def test_number_notations(tmp_path, text, column, wanted):
    assert read(tmp_path, f"a,b\nx,{text}\n", {"b": {"type": "decimal", "scale": 2, **column}}) == [(Decimal(wanted),)]


@pytest.mark.parametrize("text", ["12abc", '"1,23"', "10%", "1.005", "N/A", '"1,2345"', "1e3", "99999999999999999.00"])
def test_a_value_that_would_change_is_refused(tmp_path, text):
    with pytest.raises(PivotAppError, match="b: 1 value"):
        read(tmp_path, f"a,b\nx,{text}\ny,1\n", {"b": {"type": "decimal", "scale": 2}})


def test_blanks_are_null_and_not_zero(tmp_path):
    assert read(tmp_path, "a,b\nx,\ny, \nz,0\n", {"b": {"type": "integer"}}) == [(None,), (None,), (0,)]


def test_dates_follow_the_stated_format(tmp_path):
    text = "d,v\n03/04/2026,1\n"
    assert read(tmp_path, text, {"d": {"type": "date", "date_format": "%d/%m/%Y"}}) == [(date(2026, 4, 3),)]
    assert read(tmp_path, text, {"d": {"type": "date", "date_format": "%m/%d/%Y"}}) == [(date(2026, 3, 4),)]
    with pytest.raises(PivotAppError, match="not a valid date"):
        read(tmp_path, text, {"d": {"type": "date"}})


def test_periods(tmp_path):
    rows = read(tmp_path, "d,v\n2026-05-09,1\n", {"d": {"type": "date"}},
                periods=[{"name": u, "from": "d", "unit": u} for u in ("year", "quarter", "month")])
    assert rows == [(date(2026, 5, 9), "2026", "2026-Q2", "2026-05")]


def test_repeated_missing_keys_and_mixed_currencies_are_refused(tmp_path):
    columns = {"k": {"type": "text"}, "v": {"type": "integer"}}
    with pytest.raises(PivotAppError, match="repeated: 1 is on 2 rows"):
        read(tmp_path, "k,v\n1,5\n1,6\n", columns, key=["k"])
    with pytest.raises(PivotAppError, match="have no key"):
        read(tmp_path, "k,v\n1,5\n,6\n", columns, key=["k"])
    with pytest.raises(PivotAppError, match="mixes currencies"):
        read(tmp_path, "k,v\n1,$5\n2,€6\n", columns)


def test_names_with_quotes_are_data_not_sql(tmp_path):
    name = 'v"); DROP TABLE raw; --'
    rows = read(tmp_path, '"' + name.replace('"', '""') + '",w\n5,1\n', {name: {"type": "integer"}})
    assert rows == [(5,)]


@pytest.mark.parametrize("name", ["https://example.com/a.csv", "*.csv", "a.txt", "absent.csv"])
def test_only_one_local_file(tmp_path, name):
    with pytest.raises(PivotAppError):
        read(tmp_path, "a\n1\n", {"a": {"type": "text"}}, source={"file": name})


def test_parquet_is_not_rounded_and_keeps_its_time_of_day(tmp_path):
    duckdb.execute(f"COPY (SELECT 1.005::DOUBLE AS v, TIMESTAMP '2026-01-02 10:00' AS t) TO '{tmp_path / 'f.parquet'}'")
    for column in ({"v": {"type": "decimal", "scale": 2}}, {"t": {"type": "date"}}):
        with duckdb.connect() as con, pytest.raises(PivotAppError):
            load(con, {"source": {"file": "f.parquet"}, "columns": column}, tmp_path)


def workbook(path, rows, more=()):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    for name in more:
        book.create_sheet(name)
    book.save(path)


def test_excel(tmp_path):
    workbook(tmp_path / "f.xlsx", [["id", "day", "v"], ["007", datetime(2026, 1, 5), 0.1], ["008", datetime(2026, 1, 6), 12]])
    columns = {"id": {"type": "text"}, "day": {"type": "date"}, "v": {"type": "decimal", "scale": 1}}
    with duckdb.connect() as con:
        load(con, {"source": {"file": "f.xlsx"}, "columns": columns}, tmp_path)
        assert con.execute("SELECT * FROM data").fetchall() == [("007", date(2026, 1, 5), Decimal("0.1")), ("008", date(2026, 1, 6), Decimal("12.0"))]


def test_excel_refusals(tmp_path):
    columns = {"v": {"type": "integer"}}
    workbook(tmp_path / "formula.xlsx", [["v"], ["=1+1"]])
    workbook(tmp_path / "sheets.xlsx", [["v"], [1]], more=["Other"])
    for name, message in (("formula.xlsx", "no saved result"), ("sheets.xlsx", "several sheets")):
        with duckdb.connect() as con, pytest.raises(PivotAppError, match=message):
            load(con, {"source": {"file": name}, "columns": columns}, tmp_path)


@pytest.mark.parametrize("change", [
    {"sql": "DROP TABLE x"}, {"password": "x"}, {"version": 2}, {"rows": ["nope"]}, {"rows": ["region"], "cols": ["region"]},
    {"values": [{"field": "region", "agg": "sum"}]}, {"values": [{"field": "amount_usd", "agg": "weighted_avg"}]},
    {"columns": {**SPEC["columns"], "amount_usd": {"type": "decimal"}}},
])
def test_invalid_configs(change):
    validate_spec(copy.deepcopy(SPEC))
    with pytest.raises(PivotAppError):
        validate_spec({**copy.deepcopy(SPEC), **change})


def test_inspect_asks_instead_of_guessing(tmp_path):
    (tmp_path / "f.csv").write_text('id,day,price,qty\n01,03/04/2026,"1,234",2\n02,05/06/2026,"2,500",3\n', encoding="utf-8")
    result = profile({"file": "f.csv"}, tmp_path)
    assert {q.get("column") for q in result["questions"]} >= {"day", "price"}
    assert any("day first" in q["ask"] for q in result["questions"])
    assert result["proposed_config"]["columns"]["id"] == {"type": "text"}


def test_the_proposed_config_is_valid_and_loads():
    config = profile({"file": "before.csv"}, FIXTURES)["proposed_config"]
    validate_spec(json.loads(json.dumps(config)))
    assert config["rows"] == ["category", "region"] and config["key"] == ["order_id"]
    with duckdb.connect() as con:
        assert load(con, config, FIXTURES) == 6
