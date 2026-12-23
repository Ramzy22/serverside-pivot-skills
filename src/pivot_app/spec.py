"""Load and validate a pivot-app config."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator

NUMERIC = {"integer", "decimal", "number"}


class PivotAppError(ValueError):
    """A problem the user can fix. Its text is shown without a traceback."""


def load_spec(path: Path) -> dict:
    try:
        spec = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise PivotAppError(f"Cannot read the config: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PivotAppError(f"The config is not valid JSON: {exc}") from exc
    validate_spec(spec)
    return spec


def validate_spec(spec: dict) -> None:
    schema = json.loads(files("pivot_app").joinpath("spec.schema.json").read_text(encoding="utf-8"))
    problems = [
        f"{'.'.join(map(str, error.absolute_path)) or 'config'}: {error.message}"
        for error in Draft202012Validator(schema).iter_errors(spec)
    ]
    if problems:
        raise PivotAppError("The config is invalid.\n- " + "\n- ".join(sorted(problems)))

    types = {name: column["type"] for name, column in spec["columns"].items()}
    for name, column in spec["columns"].items():
        if (column["type"] == "decimal") != ("scale" in column):
            problems.append(f"columns.{name}: a decimal needs a scale, and other types do not take one")
        if "decimal_mark" in column and column["type"] not in NUMERIC:
            problems.append(f"columns.{name}: decimal_mark only applies to numbers")
        if "date_format" in column and column["type"] not in {"date", "timestamp"}:
            problems.append(f"columns.{name}: date_format only applies to dates and timestamps")
    for period in spec.get("periods", []):
        if types.get(period["from"]) not in {"date", "timestamp"}:
            problems.append(f"periods.{period['name']}: {period['from']!r} is not a date column of this config")
        if period["name"] in types:
            problems.append(f"periods.{period['name']}: this name is already a column")
        types[period["name"]] = "text"
    axes = spec["rows"] + spec.get("cols", [])
    used = [("key", spec.get("key", [])), ("rows", spec["rows"]), ("cols", spec.get("cols", [])),
            ("values", [value["field"] for value in spec["values"]])]
    for place, names in used:
        problems += [f"{place}: unknown column {name!r}" for name in names if name not in types]
    if len(axes) != len(set(axes)):
        problems.append("rows, cols: a column can only be on one axis")
    seen = set()
    for value in spec["values"]:
        field, agg = value["field"], value["agg"]
        if (field, agg) in seen:
            problems.append(f"values: {agg} of {field!r} is there twice")
        seen.add((field, agg))
        if agg in {"sum", "avg", "median", "weighted_avg"} and types.get(field, "number") not in NUMERIC:
            problems.append(f"values: {agg} needs a number, and {field!r} is {types[field]}")
        if (agg == "weighted_avg") != ("weight" in value):
            problems.append(f"values: weight goes with weighted_avg, and only with it ({field!r})")
        elif "weight" in value and types.get(value["weight"]) not in NUMERIC:
            problems.append(f"values: the weight {value['weight']!r} is not a numeric column")
    if problems:
        raise PivotAppError("The config is invalid.\n- " + "\n- ".join(problems))
