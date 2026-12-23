# ServerSide Pivot

Ask for a dashboard from a CSV, Excel or Parquet file. The skill asks about dates and numbers it could misread, builds an interactive pivot on your computer, and checks its totals against the file.

> Make an interactive dashboard from orders.csv, by region and month.

## Before you start

Install the open-source `pivot-app` command yourself, with Python 3.10 or later:

```sh
python -m pip install serverside-pivot-apps==0.1.1
```

## What it runs

The plugin is one skill, in Markdown. It contains no code, no hooks and no MCP server, and installs nothing. When you ask for a dashboard, your agent runs the `pivot-app` command you installed: `inspect` reads the file you name, `build` writes the dashboard to a folder, and `serve` shows it on 127.0.0.1, for your computer only. Your data is sent nowhere.

Privacy, support, terms and the source code: https://github.com/serversidepivot/serverside-pivot-skills
