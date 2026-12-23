# serverside-pivot-skills

Ask your coding agent for a dashboard from a data file, and get a real pivot table: groups that open, filters, charts and Excel export, with every total checked against the file. It runs on your computer.

It is built on [ServerSide Pivot](https://github.com/Ramzy22/serverside_pivot), an open-source pivot engine for Streamlit, Dash and React.

> Make an interactive dashboard from orders.csv, by region and month.

## Install

In Claude Code, with [uv](https://docs.astral.sh/uv/) installed:

```
/plugin install serverside-pivot --marketplace serversidepivot/serverside-pivot-skills
```

In Codex:

```sh
codex plugin marketplace add serversidepivot/serverside-pivot-skills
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

The config format is in [the skill](plugin/skills/file-to-pivot-dashboard/SKILL.md#config).

## Development

```sh
python -m pip install -e ".[dev]"
python -m pytest -n auto
```

`plugin/` is the Claude plugin and `codex/` the Codex one. After a release of `serverside-pivot-apps`, run `uv lock --upgrade` in `plugin/`.

## Privacy

The plugin runs on your computer. It has no server, no account and no analytics, and sends us nothing.

- **What it reads:** the data file you name, to build your dashboard and check its totals.
- **What it keeps:** a folder on your computer with the columns you chose, the settings and your file's location. Delete the folder to remove them.
- **Who else sees data:** your coding agent reads the column names, a few example values and the totals, under its own provider's terms.
- **What it runs:** in Claude, one local MCP server that starts the pivot engine. In Codex, the `pivot-app` command.
- **Network:** installing the packages contacts PyPI. The dashboard contacts no outside address.

## Support

[Open an issue](https://github.com/serversidepivot/serverside-pivot-skills/issues). Please describe the problem with made-up data.

## Terms

Free and open source, under the [MIT licence](LICENSE), without warranty.
