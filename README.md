# serverside-pivot-skills

Ask your coding agent for a dashboard from a data file, and get a real pivot table: groups that open, filters, charts and Excel export, with every total checked against the file. It runs on your computer.

It is built on [ServerSide Pivot](https://github.com/Ramzy22/serverside_pivot), an open-source pivot engine for Streamlit, Dash and React.

> Make an interactive dashboard from orders.csv, by region and month.

## Install

In Claude Code:

```
/plugin install serverside-pivot --marketplace Ramzy22/serverside-pivot-skills
```

In Codex:

```sh
codex plugin marketplace add Ramzy22/serverside-pivot-skills
codex plugin add serverside-pivot@serverside-pivot-skills
```

## What it does

- Reads CSV, TSV, Parquet and Excel files.
- Keeps identifiers such as `001` as they are, and amounts exact to the cent.
- Asks when a date or number can be read two ways. It refuses repeated keys, mixed currencies and values it would have to round.
- Compares the pivot's totals with separate SQL over your file, for every group up to 20,000.

## Without an agent

```sh
python -m pip install serverside-pivot-apps
pivot-app inspect orders.csv          # columns, questions and a proposed config
pivot-app build orders.json dashboard # writes the dashboard and checks its totals
pivot-app serve dashboard             # http://127.0.0.1:8501
```

The config format is in [the skill](skills/file-to-pivot-dashboard/SKILL.md#config).

## Development

```sh
python -m pip install -e ".[dev]"
python -m pytest -n auto
```

MIT licensed.
