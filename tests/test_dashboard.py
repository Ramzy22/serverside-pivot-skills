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
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest
import streamlit_serverside_pivot
from test_source import FIXTURES, SPEC

from pivot_app import __version__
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
    (["amount sum currency:$"], 2),
    (["price sum"], 2),
    (["qty sum"], 0),
    (["qty avg"], 2),
    (["amount sum compact"], 1),
    (["rate avg percent"], 2),
    (["amount sum", "id count"], 0),  # A count must not show cents.
    (["price avg", "qty sum", "rate avg"], 2),  # Without decimals, an average rate of 0.05 shows as 0.
    (["price avg fixed:4", "id count"], 4),
])
def test_values_show_the_decimals_they_need(tmp_path, monkeypatch, values, decimals):
    (tmp_path / "sales.csv").write_text("id,amount,price,qty,rate\na,1234.50,44.49,3,0.0503\nb,10.05,1.2,4,0.049\n", encoding="utf-8")
    config = {
        "version": 1, "title": "Sales", "source": {"file": "sales.csv"}, "rows": ["id"],
        "columns": {"id": {"type": "text"}, "amount": {"type": "decimal", "scale": 2}, "price": {"type": "number"},
                    "qty": {"type": "integer"}, "rate": {"type": "number"}},
        "values": [dict(zip(("field", "agg", "format"), value.split())) for value in values],
    }
    shown = {}
    monkeypatch.setattr(streamlit_serverside_pivot, "st_serverside_pivot", lambda *_, **props: shown.update(props))
    build(config, tmp_path, tmp_path / "app")
    runpy.run_path(str(tmp_path / "app" / "dashboard.py"))
    assert shown["decimalPlaces"] == decimals


def test_both_plugins_run_this_version():
    root = Path(__file__).parents[1]
    skill = (root / "codex" / "skills" / "file-to-pivot-dashboard" / "SKILL.md").read_text(encoding="utf-8")
    assert f"pip install serverside-pivot-apps=={__version__}`" in skill
    project = (root / "plugin" / "pyproject.toml").read_text(encoding="utf-8")
    assert f'"serverside-pivot-apps=={__version__}"' in project
    versions = [json.loads((root / file).read_text(encoding="utf-8"))["version"]
                for file in ("plugin/.claude-plugin/plugin.json", "codex/.codex-plugin/plugin.json")]
    assert versions[0] == versions[1] and f'version = "{versions[0]}"' in project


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
