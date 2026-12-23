"""The built dashboard: engine totals against the file, and the project that is written."""

import json
import os
import random
import runpy
import socket
import subprocess
import sys
import time
import urllib.request
from decimal import Decimal

import duckdb
import pyarrow.parquet as pq
import pytest
import streamlit_serverside_pivot
from test_source import FIXTURES, SPEC

from pivot_app.build import build
from pivot_app.check import check
from pivot_app.cli import main
from pivot_app.spec import PivotAppError


def test_reference_export(tmp_path):
    spec = {**SPEC, "rows": ["region", "order_id"]}
    assert build(spec, FIXTURES, tmp_path / "app") == 6
    result = check(tmp_path / "app")
    assert result["totals"] == {"amount_usd_sum": "100000.00"}
    assert result["groups_checked"] == 1 + 4 + 6 and result["groups_skipped"] == 0


def test_every_aggregation_with_nulls_and_shuffled_rows(tmp_path):
    draw = random.Random(7)
    rows = [(f"{i:04}", draw.choice(["North", "South", "Été", ""]), f"2026-{draw.randint(1, 12):02}-15",
             draw.choice(["", f"{draw.randint(-9999999, 9999999) / 100:.2f}"]), draw.choice(["", str(draw.randint(0, 9))]))
            for i in range(600)]
    spec = {
        "version": 1, "title": "All", "source": {"file": "f.csv"},
        "columns": {"id": {"type": "text"}, "region": {"type": "text"}, "day": {"type": "date"},
                    "amount": {"type": "decimal", "scale": 2}, "qty": {"type": "integer"}},
        "periods": [{"name": "month", "from": "day", "unit": "month"}],
        "key": ["id"], "rows": ["region", "month"], "cols": ["day"],
        "values": [{"field": "amount", "agg": agg} for agg in ("sum", "count", "count_distinct", "avg", "min", "max", "median")]
        + [{"field": "amount", "agg": "weighted_avg", "weight": "qty"}, {"field": "qty", "agg": "sum"}],
    }
    totals = []
    for name in ("one", "two"):
        draw.shuffle(rows)
        lines = ["id,region,day,amount,qty", *(",".join(row) for row in rows)]
        (tmp_path / "f.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        build(spec, tmp_path, tmp_path / name)
        result = check(tmp_path / name)
        assert result["groups_skipped"] == 0
        totals.append({key: round(float(value), 6) for key, value in result["totals"].items()})
    assert totals[0] == totals[1]
    assert Decimal(result["totals"]["amount_sum"]) == sum(Decimal(row[3] or 0) for row in rows)


@pytest.mark.parametrize(("values", "decimals"), [
    ([{"agg": "sum", "format": "currency:$"}], 2),
    ([{"agg": "avg", "format": "fixed:4"}], 4),
    ([{"agg": "sum", "format": "percent"}], 0),
    ([{"agg": "sum"}, {"agg": "count"}], 0),
])
def test_amounts_show_their_cents_and_counts_do_not(tmp_path, monkeypatch, values, decimals):
    shown = {}
    monkeypatch.setattr(streamlit_serverside_pivot, "st_serverside_pivot", lambda *_, **props: shown.update(props))
    build({**SPEC, "values": [{"field": "amount_usd", **value} for value in values]}, FIXTURES, tmp_path / "app")
    runpy.run_path(str(tmp_path / "app" / "dashboard.py"))
    assert shown["decimalPlaces"] == decimals


def test_streamlit_sends_no_usage_statistics(tmp_path):
    build(SPEC, FIXTURES, tmp_path / "app")
    assert "gatherUsageStats = false" in (tmp_path / "app" / ".streamlit" / "config.toml").read_text(encoding="utf-8")


def test_the_check_catches_a_wrong_total(tmp_path):
    build(SPEC, FIXTURES, tmp_path / "app")
    data = tmp_path / "app" / "data.parquet"
    original = pq.read_table(data)
    changed = duckdb.sql("SELECT order_id, region, CAST(amount_usd + (order_id = '001')::INT * 0.01 AS DECIMAL(18,2)) AS amount_usd FROM original").to_arrow_table()
    pq.write_table(changed, data)
    with pytest.raises(PivotAppError, match="Wrong total"):
        check(tmp_path / "app")


def test_build_never_overwrites_a_folder_it_did_not_make(tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "notes.txt").write_text("keep")
    with pytest.raises(PivotAppError, match="not made by pivot-app"):
        build(SPEC, FIXTURES, tmp_path / "mine", replace=True)
    build(SPEC, FIXTURES, tmp_path / "app")
    with pytest.raises(PivotAppError, match="--replace"):
        build(SPEC, FIXTURES, tmp_path / "app")
    build(SPEC, FIXTURES, tmp_path / "app", replace=True)


def test_refused_data_writes_nothing(tmp_path):
    (tmp_path / "f.csv").write_text("order_id,region,amount_usd\n1,A,1\n1,A,2\n")
    with pytest.raises(PivotAppError, match="repeated"):
        build({**SPEC, "source": {"file": "f.csv"}}, tmp_path, tmp_path / "app")
    assert not (tmp_path / "app").exists()


def test_the_command(tmp_path, capsys):
    config = tmp_path / "sales.json"
    config.write_text(json.dumps({**SPEC, "source": {"file": str(FIXTURES / "before.csv")}}), encoding="utf-8")
    assert main(["build", str(config), str(tmp_path / "app")]) == 0
    assert json.loads(capsys.readouterr().out)["check"] == "passed"
    config.write_text("{}")
    assert main(["validate", str(config)]) == 1
    assert "is invalid" in capsys.readouterr().err


def test_serve_starts_on_a_computer_that_never_ran_streamlit(tmp_path):
    build(SPEC, FIXTURES, tmp_path / "app")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    home = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    server = subprocess.Popen([sys.executable, "-m", "pivot_app.cli", "serve", str(tmp_path / "app"), "--port", str(port)],
                              env=home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(120):
            assert server.poll() is None, server.stdout.read().decode(errors="replace")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2) as reply:
                    assert reply.status == 200
                    return
            except OSError:
                time.sleep(0.5)
        pytest.fail("The dashboard did not start within a minute.")
    finally:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(server.pid)], capture_output=True)
        else:
            subprocess.run(["pkill", "-P", str(server.pid)], capture_output=True)
            server.kill()
        server.wait(timeout=20)
