"""A pivot over data.parquet, described by pivot.json."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import streamlit as st
from pivot_engine import create_tanstack_adapter
from streamlit_serverside_pivot import st_serverside_pivot

HERE = Path(__file__).resolve().parent


@st.cache_resource
def get_adapter(built):
    """Load the data once for every visitor, and again after a rebuild."""
    adapter = create_tanstack_adapter(backend_uri=f":memory:dashboard_{built}")
    adapter.load_data(pq.read_table(HERE / "data.parquet"), "data")
    return adapter


def decimals(value):
    """How many decimals this value needs."""
    kind, _, digits = value.get("format", "").partition(":")
    if kind == "fixed":
        return int(digits)
    if kind == "compact" or value["agg"].startswith("count"):
        return 0
    return max(spec["columns"][value["field"]].get("scale", 0) - (2 if kind == "percent" else 0), 0)


spec = json.loads((HERE / "pivot.json").read_text(encoding="utf-8"))
st.set_page_config(page_title=spec["title"], layout="wide")
st.title(spec["title"])
st.caption(f"{pq.read_metadata(HERE / 'data.parquet').num_rows:,} rows from {Path(spec['source']['file']).name}")

values = [
    {"label": f"{value['agg'].replace('_', ' ').capitalize()} of {value['field']}",
     **{"weightField" if key == "weight" else key: item for key, item in value.items()}}
    for value in spec["values"]
]
st_serverside_pivot(
    get_adapter((HERE / "data.parquet").stat().st_mtime_ns),
    "data",
    key="pivot",
    row_fields=spec["rows"],
    col_fields=spec.get("cols", []),
    val_configs=values,
    availableFieldList=[*spec["columns"], *(period["name"] for period in spec.get("periods", []))],
    decimalPlaces=min(map(decimals, spec["values"])),  # One number for the whole pivot: a count must not show cents.
    defaultTheme=spec.get("theme", "light"),
    style={"height": "760px", "width": "100%"},
)
