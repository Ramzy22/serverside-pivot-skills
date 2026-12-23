# ServerSide Pivot

Ask for a dashboard from a CSV, Excel or Parquet file. The skill asks about dates and numbers it could misread, builds an interactive pivot on your computer, and checks its totals against the file.

> Make an interactive dashboard from orders.csv, by region and month.

## What it runs

One MCP server, `pivot`, on your computer. All the plugin's code runs in it:

| Tool | What it does |
|---|---|
| `inspect_file` | Reads the data file you name and describes its columns |
| `build_dashboard` | Writes the dashboard to a folder and checks its totals |
| `open_dashboard` | Shows the dashboard on 127.0.0.1, for this computer only |
| `stop_dashboard` | Stops it |

It needs [uv](https://docs.astral.sh/uv/) and Python 3.10 or later. The first use downloads open-source packages from PyPI, and Claude asks you before that. Their exact versions and hashes are in `uv.lock`. Your data stays on your computer: the server sends it nowhere.

Privacy, support, terms and the source code: https://github.com/serversidepivot/serverside-pivot-skills
