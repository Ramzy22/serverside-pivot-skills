---
name: file-to-pivot-dashboard
description: Turn a CSV, Parquet or Excel file into an interactive pivot dashboard that runs on the user's computer, with every total checked against the file. Use when the user asks for a pivot table, a drill-down or a dashboard from a data file, especially a file too large to read in the conversation.
---

# File to pivot dashboard

The plugin's `pivot` tools read the file, write a small Streamlit project and compare its totals with the file. You write a JSON config. Do not write the dashboard's code yourself, and do not load the file into the conversation.

If the `pivot` tools are missing, their server could not start. It needs [uv](https://docs.astral.sh/uv/) and Python 3.10 or later on the user's computer: say so and stop. Do not install anything or run the engine another way. Every path given to a tool is absolute.

## Steps

1. **Ask first.** The first use downloads the pivot engine's open-source packages from PyPI. Unless the user has used these tools before, tell them and wait for their yes.
2. **Inspect.** `inspect_file` returns the columns, open questions and a proposed config. If an Excel file has several sheets, ask the user which one and stop there until they answer, then pass `sheet`. Do not build one dashboard per sheet unless they ask for it.
3. **Ask.** Put every item of `questions` to the user, in one message, and wait for the answers before building. Do not answer them yourself: each one changes the totals. Also confirm which columns group the rows and which number matters, unless the user already said so.
4. **Write the config.** Save `proposed_config`, with the user's answers, as a `.json` file next to the data.
5. **Build.** Call `build_dashboard` with the config and a new folder. It checks the totals at the end. Pass `replace` only for a dashboard it made before.
6. **Report.** Give the row count and the grand totals returned by the build, and say they match the file.
7. **Open.** `open_dashboard` returns the dashboard's address. Pass another `port` if 8501 is taken. It runs until `stop_dashboard` or the end of the session; `open_dashboard` opens it again later.

## Config

```json
{
  "version": 1,
  "title": "Orders by region",
  "source": {"file": "orders.csv"},
  "columns": {
    "order_id": {"type": "text"},
    "ordered_on": {"type": "date", "date_format": "%d/%m/%Y"},
    "region": {"type": "text"},
    "amount": {"type": "decimal", "scale": 2}
  },
  "periods": [{"name": "month", "from": "ordered_on", "unit": "month"}],
  "key": ["order_id"],
  "rows": ["region"],
  "cols": ["month"],
  "values": [{"field": "amount", "agg": "sum", "label": "Amount", "format": "currency:$"}],
  "theme": "light"
}
```

- Types: `text`, `integer`, `decimal` (needs `scale`), `number`, `date`, `timestamp`, `boolean`. Keep identifiers as `text`, so `001` stays `001`.
- `decimal_mark` is `","` for numbers such as `1.234,56`.
- `agg`: `sum`, `count`, `count_distinct`, `avg`, `min`, `max`, `median`, `weighted_avg` (needs `weight`).
- Never add up a rate, a price or a percentage. Use `avg`, or `weighted_avg` with the column the user names.
- `format`: `currency:$` or `currency:€` (the text after the colon is shown as it is), `percent` (0.25 shows as 25.00%), `fixed:2` or `compact`. Leave it out if the currency is unknown. All values share one number of decimals, so a count next to an average shows `12.00`.
- `key` makes the build stop on missing or repeated records. Leave it out when one record can take several rows.

## When it stops

Errors name the column, the number of rows and an example. Show the message to the user and ask what is right. Do not change a type to `text`, drop `key`, or edit the user's file to get past an error. If a total is reported wrong, do not present the dashboard as checked.

## Limits

One file per dashboard. No macros, external workbook links, joins or currency conversion. The dashboard has no login: it listens on the user's computer only, and is not meant to be published as it is. The data stays on that computer.
