"""KPIs: the library, the structured spec every KPI is described in, its checks, and the dbt SQL it becomes.

A KPI spec is plain data, never SQL text. The agent fills one in (from a library entry, or a custom one), the code
checks it against the input tables' columns, and render() writes the dbt model. Three shapes:

  ratio      numerator ÷ denominator × constant, each totalled to the grain separately (they may come from different
             tables), then joined on the grain: TRIR = recordable incidents × 200,000 ÷ hours worked. The result is
             null when the denominator is missing or 0, never 0.
  aggregate  one or more totals from one table, each with its own filters: incidents and lost days per site.
  detail     rows from one table, filtered: the lost-time incidents, one row each.

A filter is {column, op, value}; the code writes it as SQL with the value as a typed literal, so nothing the user or the
agent types reaches the SQL as text.
"""

import re
from copy import deepcopy
from pathlib import Path

import yaml

from . import conventions

AGGREGATES = {"count", "count_distinct", "sum", "avg", "min", "max"}
OPS = {"=", "!=", ">", ">=", "<", "<=", "in"}
TIME_GRAINS = ("day", "week", "month", "quarter", "year")
PLAIN = re.compile(r"[A-Za-z0-9 _.\-/]+")   # text values: nothing SQL or dbt's Jinja would read
NUMBER = re.compile(r"-?\d+(\.\d+)?")
SHAPES = ("ratio", "aggregate", "detail")
NUMERIC = ("int", "integer", "bigint", "smallint", "tinyint", "double", "float", "decimal", "number", "numeric")
DATES = ("date", "timestamp", "timestamp_ntz", "datetime")
LIBRARY = Path(__file__).parent / "kpi_library.yaml"


def library(text: str | None = None) -> dict[str, dict]:
    """The KPI library: the repo's kpi_library.yaml when given (the source of truth), else the one shipped with the
    app. {name: entry}."""
    entries = yaml.safe_load(text if text is not None else LIBRARY.read_text()) or []
    return {entry["name"]: entry for entry in entries}


def base_type(data_type: str | None) -> str:
    return (data_type or "").lower().split("(")[0].strip()


def literal(value, data_type: str | None) -> str:
    """A filter value as a SQL literal of the column's type. Refuses anything that isn't plain."""
    kind = base_type(data_type)
    if isinstance(value, bool) or (kind == "boolean" and str(value).lower() in ("true", "false")):
        return str(value).lower()
    if kind in NUMERIC and NUMBER.fullmatch(str(value)):
        return str(value)
    if not PLAIN.fullmatch(str(value)):
        raise ValueError(f"The value {value!r} can only use letters, numbers, spaces and - _ . /")
    return f"'{value}'"


def condition(filters: list[dict], columns: dict, alias: str = "") -> str:
    """Filters as one SQL condition (joined with and)."""
    parts = []
    for item in filters:
        column, op, value = item["column"], item.get("op", "="), item["value"]
        prefix = f"{alias}." if alias else ""
        if op == "in":
            values = value if isinstance(value, list) else [value]
            parts.append(f"{prefix}{column} in ({', '.join(literal(v, columns[column]['data_type']) for v in values)})")
        else:
            parts.append(f"{prefix}{column} {op} {literal(value, columns[column]['data_type'])}")
    return " and ".join(parts)


def aggregate_sql(measure: dict, columns: dict) -> str:
    """count(x), sum(x) ... with the measure's own filters folded in as a case, so each measure can count different
    rows of the same table: count(case when incident_type = 'near_miss' then incident_id end)."""
    function, column = measure["aggregate"], measure["column"]
    target = column
    if measure.get("filters"):
        target = f"case when {condition(measure['filters'], columns)} then {column} end"
    if function == "count_distinct":
        return f"count(distinct {target})"
    return f"{function}({target})"


def bucket_sql(time_column: str, grain: str) -> str:
    return f"cast(date_trunc('{grain}', {time_column}) as date)"


# --- checking a spec ---------------------------------------------------------------------------------------------

def check(spec: dict, tables: dict[str, dict]) -> list[str]:
    """Problems with the spec, in plain words; [] when it can be built. tables: {table name: {column: {data_type,
    pii}}} for the input tables the spec may use."""
    problems = conventions.check_product(spec.get("domain", ""), spec.get("name", ""))
    shape = spec.get("shape")
    if shape not in SHAPES:
        return problems + [f"The KPI's shape must be one of {', '.join(SHAPES)}."]
    if not (spec.get("definition") or "").strip():
        problems.append("The KPI needs a business definition: what it means, in one sentence.")
    grain = spec.get("grain") or {}
    time_grain = grain.get("time_grain")
    if time_grain and time_grain not in TIME_GRAINS:
        problems.append(f"The time grain must be one of {', '.join(TIME_GRAINS)}.")

    def known(table: str) -> dict | None:
        if table not in tables:
            problems.append(f"{table} isn't one of the input tables ({', '.join(tables) or 'none picked yet'}).")
            return None
        return tables[table]

    def check_filters(filters: list[dict], columns: dict, where: str):
        for item in filters or []:
            if item.get("column") not in columns:
                problems.append(f"{where}: there's no column {item.get('column')}.")
            elif item.get("op", "=") not in OPS:
                problems.append(f"{where}: the operator must be one of {', '.join(sorted(OPS))}.")
            else:
                try:
                    literal(item["value"], columns[item["column"]]["data_type"]) if item.get("op") != "in" else [
                        literal(v, columns[item["column"]]["data_type"]) for v in item["value"]]
                except (ValueError, KeyError, TypeError) as error:
                    problems.append(f"{where}: {error}")

    def check_measure(measure: dict, where: str, needs_time: bool):
        columns = known(measure.get("source", ""))
        if columns is None:
            return
        if not conventions.WORDS.fullmatch(measure.get("name", "")):
            problems.append(f"{where}: the name must be lowercase words joined by _.")
        if measure.get("aggregate") not in AGGREGATES:
            problems.append(f"{where}: the aggregate must be one of {', '.join(sorted(AGGREGATES))}.")
        if measure.get("column") not in columns:
            problems.append(f"{where}: {measure.get('source')} has no column {measure.get('column')}.")
        elif measure.get("aggregate") in ("sum", "avg") and base_type(columns[measure["column"]]["data_type"]) \
                not in NUMERIC:
            problems.append(f"{where}: {measure['column']} isn't a number, so it can't be summed or averaged.")
        for column in grain.get("columns", []):
            if column not in columns:
                problems.append(f"{where}: {measure.get('source')} has no grain column {column}.")
        if needs_time:
            time_column = measure.get("time_column")
            if time_column not in columns:
                problems.append(f"{where}: it needs a date column for the {time_grain} grain.")
            elif base_type(columns[time_column]["data_type"]) not in DATES:
                problems.append(f"{where}: {time_column} isn't a date.")
        check_filters(measure.get("filters"), columns, where)

    if shape == "ratio":
        for part in ("numerator", "denominator"):
            if not isinstance(spec.get(part), dict):
                problems.append(f"A ratio needs a {part}.")
            else:
                check_measure(spec[part], f"The {part}", bool(time_grain))
        if not isinstance(spec.get("constant", 1), (int, float)) or spec.get("constant", 1) <= 0:
            problems.append("The constant must be a positive number, like 200000.")
        if not conventions.WORDS.fullmatch(spec.get("output", "")):
            problems.append("The ratio's column name must be lowercase words joined by _.")
    elif shape == "aggregate":
        measures = spec.get("measures") or []
        if not measures:
            problems.append("An aggregate needs at least one measure.")
        sources = {measure.get("source") for measure in measures}
        if len(sources) > 1:
            problems.append("An aggregate's measures must all come from one table; use a ratio to combine two.")
        for index, measure in enumerate(measures):
            check_measure(measure, f"Measure {index + 1}", bool(time_grain))
        names = [measure.get("name") for measure in measures]
        if len(names) != len(set(names)):
            problems.append("Two measures have the same name.")
    else:
        columns = known(spec.get("source", ""))
        if columns is not None:
            missing = [column for column in spec.get("columns", []) if column not in columns]
            if missing or not spec.get("columns"):
                problems.append(f"Pick the columns to keep; {', '.join(missing)} isn't there." if missing
                                else "Pick the columns to keep.")
            check_filters(spec.get("filters"), columns, "The filter")
    return list(dict.fromkeys(problems))   # each problem once, in order


# --- what it becomes --------------------------------------------------------------------------------------------

def grain_names(spec: dict) -> list[str]:
    grain = spec.get("grain") or {}
    return list(grain.get("columns", [])) + ([grain["time_grain"]] if grain.get("time_grain") else [])


def canonical(data_type: str | None) -> str:
    """One type name per kind, the same in the contract, the dbt model YAML and the SQL's casts, and valid on DuckDB
    and Databricks alike: int, bigint, double, string, date, timestamp, boolean. (Decimals become double, so dbt's
    contract enforcement never trips over precision.)"""
    kind = (data_type or "").lower().split("(")[0].strip()
    if kind in ("int", "integer", "smallint", "tinyint"):
        return "int"
    if kind in ("bigint", "long", "hugeint"):
        return "bigint"
    if kind in ("double", "float", "real", "decimal", "numeric"):
        return "double"
    if kind == "date":
        return "date"
    if kind.startswith("timestamp"):
        return "timestamp"
    if kind in ("boolean", "bool"):
        return "boolean"
    return "string"


def render(spec: dict, tables: dict[str, dict]) -> str:
    """The dbt model's SQL: the calculation, then every column cast to its contract type (dbt enforces the contract,
    so names and types must match it exactly). Assumes check(spec) found no problems."""
    header = (f"-- Gold: {spec.get('title', spec['name'])}. Governed by "
              f"{conventions.model_name('gold', spec['domain'], spec['name'])}.odcs.yaml\n"
              f"-- {spec['definition'].strip()}\n")
    typed = ",\n    ".join(f"cast({name} as {info['data_type']}) as {name}"
                          for name, info in output_columns(spec, tables).items())
    body = calculation(spec, tables).rstrip("\n")
    indent = lambda text: "\n".join(f"    {line}" if line else line for line in text.split("\n"))
    if body.startswith("with "):   # a ratio: its final select becomes one more step (portable SQL, no CTE subquery)
        steps, final = body.rsplit("\n\nselect", 1)
        return header + f"{steps},\n\ncalculated as (\n{indent('select' + final)}\n)\n\nselect\n    {typed}\nfrom calculated\n"
    return header + f"with calculated as (\n{indent(body)}\n)\n\nselect\n    {typed}\nfrom calculated\n"


def same_calculation(merged_sql: str, spec: dict, tables: dict[str, dict]) -> bool:
    """Whether a merged model computes the same thing as this spec (its two header lines aside). A model merged before
    columns were cast to their contract types counts as the same calculation, not a change."""
    body = merged_sql.split("\n", 2)[2:]
    return body in (render(spec, tables).split("\n", 2)[2:], [calculation(spec, tables)])


def calculation(spec: dict, tables: dict[str, dict]) -> str:
    """The calculation's SQL, without the header or the casts."""
    if spec["shape"] == "detail":
        columns = tables[spec["source"]]
        where = f"\nwhere {condition(spec['filters'], columns)}" if spec.get("filters") else ""
        listed = ",\n    ".join(spec["columns"])
        return f"select\n    {listed}\nfrom {{{{ ref('{spec['source']}') }}}}{where}\n"

    grain = spec.get("grain") or {}
    keys, time_grain = list(grain.get("columns", [])), grain.get("time_grain")

    def grouped(measures: list[dict], source: str) -> str:
        columns = tables[source]
        selects = list(keys)
        if time_grain:
            selects.append(f"{bucket_sql(measures[0]['time_column'], time_grain)} as {time_grain}")
        selects += [f"{aggregate_sql(m, columns)} as {m['name']}" for m in measures]
        common = f"\n    where {condition(spec['filters'], columns)}" if spec.get("filters") else ""
        group = f"\n    group by {', '.join(str(i + 1) for i in range(len(keys) + bool(time_grain)))}" \
            if keys or time_grain else ""
        listed = ",\n        ".join(selects)
        return f"select\n        {listed}\n    from {{{{ ref('{source}') }}}}{common}{group}"

    if spec["shape"] == "aggregate":
        body = grouped(spec["measures"], spec["measures"][0]["source"])
        return body.replace("\n    ", "\n") + "\n"

    numerator, denominator = spec["numerator"], spec["denominator"]
    names = grain_names(spec)
    on = " and ".join(f"n.{name} = d.{name}" for name in names) or "1 = 1"
    joined = [f"coalesce(n.{name}, d.{name}) as {name}" for name in names]
    missing_numerator = "0" if spec.get("numerator_missing", "zero") == "zero" else "null"
    joined += [f"coalesce(n.{numerator['name']}, {missing_numerator}) as {numerator['name']}",
               f"d.{denominator['name']}"]
    ratio = (f"case when {denominator['name']} is null or {denominator['name']} = 0 then null\n"
             f"         else round({numerator['name']} * {float(spec.get('constant', 1))} / {denominator['name']}, "
             f"{int(spec.get('round', 2))}) end as {spec['output']}")
    final = names + [numerator["name"], denominator["name"], ratio]
    return (f"with numerator as (\n    {grouped([numerator], numerator['source'])}\n),\n\n"
            + f"denominator as (\n    {grouped([denominator], denominator['source'])}\n),\n\n"
            + "joined as (\n    select\n        " + ",\n        ".join(joined)
            + f"\n    from numerator as n\n    full outer join denominator as d on {on}\n)\n\n"
            + "select\n    " + ",\n    ".join(final) + "\nfrom joined\n")


def output_columns(spec: dict, tables: dict[str, dict]) -> dict[str, dict]:
    """The gold model's columns, in order: {name: {data_type, pii, key, logic, description}}."""
    if spec["shape"] == "detail":
        columns = tables[spec["source"]]
        return {name: {"data_type": canonical(columns[name]["data_type"]), "pii": columns[name].get("pii", False),
                       "key": False,
                       "description": columns[name].get("description", "")} for name in spec["columns"]}
    grain = spec.get("grain") or {}
    first = spec["measures"][0] if spec["shape"] == "aggregate" else spec["numerator"]
    source = tables[first["source"]]
    out = {name: {"data_type": canonical(source[name]["data_type"]), "pii": source[name].get("pii", False), "key": True,
                  "description": source[name].get("description", "")} for name in grain.get("columns", [])}
    if grain.get("time_grain"):
        out[grain["time_grain"]] = {"data_type": "date", "pii": False, "key": True,
                                    "description": f"The first day of the {grain['time_grain']}.",
                                    "logic": bucket_sql(first["time_column"], grain["time_grain"])}

    def measure_type(measure):
        if measure["aggregate"] in ("count", "count_distinct"):
            return "bigint"
        if measure["aggregate"] in ("min", "max"):
            return canonical(tables[measure["source"]][measure["column"]]["data_type"])
        if measure["aggregate"] == "sum" and canonical(
                tables[measure["source"]][measure["column"]]["data_type"]) in ("int", "bigint"):
            return "bigint"   # a sum of whole numbers (days lost) stays whole
        return "double"

    measures = spec["measures"] if spec["shape"] == "aggregate" else [spec["numerator"], spec["denominator"]]
    for measure in measures:
        out[measure["name"]] = {"data_type": measure_type(measure), "pii": False, "key": False,
                                "description": measure.get("description", ""),
                                "logic": aggregate_sql(measure, tables[measure["source"]])}
    if spec["shape"] == "ratio":
        out[spec["output"]] = {"data_type": "double", "pii": False, "key": False, "description": spec["definition"],
                               "logic": f"{spec['numerator']['name']} * {spec.get('constant', 1)} / "
                                        f"{spec['denominator']['name']}, null when {spec['denominator']['name']} is "
                                        "null or 0"}
    return out


def checks_sql(spec: dict, model_sql: str, columns: dict, rules: list[dict] = ()) -> tuple[str, list[str]]:
    """One query over the compiled model that runs every check at once (one scan), and the checks' names in order:
    rows exist, the grain is unique and never empty, a ratio is null when its denominator is null or 0, never < 0."""
    names, parts = ["has_rows"], ["count(*) > 0"]
    keys = [name for name, info in columns.items() if info["key"]]
    if keys:
        names.append("grain_unique")
        joined = ", ".join(f"cast({key} as string)" for key in keys)
        parts.append(f"count(*) = count(distinct concat_ws('|', {joined}))")
        for key in keys:
            names.append(f"{key}_not_empty")
            parts.append(f"sum(case when {key} is null then 1 else 0 end) = 0")
    if spec["shape"] == "ratio":
        den, out = spec["denominator"]["name"], spec["output"]
        names += ["ratio_null_when_no_denominator", "ratio_not_negative"]
        parts += [f"sum(case when ({den} is null or {den} = 0) and {out} is not null then 1 else 0 end) = 0",
                  f"sum(case when {out} < 0 then 1 else 0 end) = 0"]
    for name, part in rule_checks(list(rules), columns):
        names.append(name)
        parts.append(part)
    selects = ",\n    ".join(f"{part} as {name}" for name, part in zip(names, parts))
    return f"with m as (\n{model_sql}\n)\nselect\n    {selects}\nfrom m", names


def from_library(entry: dict, domain: str) -> dict:
    """A spec from a library entry, for this domain."""
    spec = deepcopy(entry)
    spec["library"] = entry["name"]
    spec["domain"] = domain
    return spec


def parts(spec: dict) -> list[dict]:
    """The measures that read a source table: a ratio's two sides, an aggregate's measures, or the detail itself."""
    if spec.get("shape") == "ratio":
        return [part for part in (spec.get("numerator"), spec.get("denominator")) if isinstance(part, dict)]
    if spec.get("shape") == "aggregate":
        return list(spec.get("measures", []))
    return [spec] if spec.get("source") else []


def used_columns(spec: dict) -> dict[str, list[str]]:
    """{source table: the columns the KPI reads from it}, in a stable order. Shown on the page as the inputs used."""
    grain = list((spec.get("grain") or {}).get("columns", []))
    used: dict[str, list[str]] = {}
    for part in parts(spec):
        names = list(part.get("columns", [])) if spec.get("shape") == "detail" else grain[:]
        names += [part.get("column"), part.get("time_column")]
        names += [f.get("column") for f in part.get("filters", [])]
        found = used.setdefault(part["source"], [])
        found += [name for name in names if name and name != "*" and name not in found]
    return used


def substitute(spec: dict, tables: dict[str, dict]) -> dict:
    """A library KPI names its source tables. When one isn't among the inputs, but exactly one unused input table has
    every column the KPI reads from it, that table stands in (the user named where the data is)."""
    spec = deepcopy(spec)
    needed = used_columns(spec)
    taken = {source for source in needed if source in tables}
    for source, columns in needed.items():
        if source in tables:
            continue
        fits = [name for name, cols in tables.items() if name not in taken and all(c in cols for c in columns)]
        if len(fits) == 1:
            taken.add(fits[0])
            for part in parts(spec):
                if part.get("source") == source:
                    part["source"] = fits[0]
    return spec


# --- extra quality rules, asked for at the results step ("Request changes") --------------------------------------
# A rule is data, like a KPI: {"rule": not_null | unique | accepted_values | between | min_rows, "column", "values",
# "min", "max"}. The engine turns it into a contract rule (contract.quality), a dbt test (datacontract dbt sync) and a
# preview check (below). The AI never writes the SQL.

RULES = ("not_null", "unique", "accepted_values", "between", "min_rows")


def check_rules(rules: list[dict], columns: dict) -> list[str]:
    """Problems with the rules, in plain words; [] when every rule can be checked."""
    problems = []
    for rule in rules:
        kind, column = rule.get("rule"), rule.get("column")
        if kind not in RULES:
            problems.append(f"A rule must be one of {', '.join(RULES)}.")
            continue
        if kind == "min_rows":
            if not (isinstance(rule.get("min"), int) and rule["min"] > 0):
                problems.append("min_rows needs a whole number above 0 as min.")
            continue
        if column not in columns:
            problems.append(f"There's no column {column}; the columns are {', '.join(columns)}.")
            continue
        if kind == "unique" and not columns[column].get("key") and any(c.get("key") for c in columns.values()):
            # dbt Labs' testing guidance: unique on a column that isn't the row's key is "unnecessary and likely
            # wrong". The key's uniqueness is already checked.
            keys = ", ".join(name for name, c in columns.items() if c.get("key"))
            problems.append(f"{column} isn't what identifies a row ({keys} is), so it can repeat; each row's "
                            f"{keys} is already checked to appear once.")
            continue
        if kind == "accepted_values":
            values = rule.get("values") or []
            if not values:
                problems.append(f"accepted_values on {column} needs the values.")
            for value in values:
                try:
                    literal(value, columns[column]["data_type"])
                except ValueError as error:
                    problems.append(str(error))
        if kind == "between":
            bounds = [rule.get(b) for b in ("min", "max") if rule.get(b) is not None]
            if not bounds or not all(isinstance(b, (int, float)) and not isinstance(b, bool) for b in bounds):
                problems.append(f"between on {column} needs a number for min, max, or both.")
    return problems


def rule_text(rule: dict) -> str:
    """A rule in words, for the card and the contract: "days lost is never below 0"."""
    words = (rule.get("column") or "").removesuffix("_id").replace("_", " ")
    kind = rule["rule"]
    if kind == "not_null":
        return f"Every row has a {words}"
    if kind == "unique":
        return f"Each {words} appears once"
    if kind == "accepted_values":
        return f"{words.capitalize()} is one of {', '.join(str(v) for v in rule['values'])}"
    if kind == "between":
        low, high = rule.get("min"), rule.get("max")
        number = lambda x: f"{x:,.10g}"   # 1000000 → 1,000,000; 0.5 → 0.5
        if low is not None and high is not None:
            return f"{words.capitalize()} is between {number(low)} and {number(high)}"
        return f"{words.capitalize()} is never below {number(low)}" if low is not None else \
            f"{words.capitalize()} is never above {number(high)}"
    return f"At least {rule['min']} rows"


def rule_condition(rule: dict, columns: dict) -> str:
    """The rows a rule rejects, as a SQL condition (for the preview check and the contract's SQL rule)."""
    column = rule.get("column")
    if rule["rule"] == "not_null":
        return f"{column} is null"
    if rule["rule"] == "accepted_values":
        values = ", ".join(literal(v, columns[column]["data_type"]) for v in rule["values"])
        return f"{column} is not null and {column} not in ({values})"
    low, high = rule.get("min"), rule.get("max")
    return " or ".join(part for part in (f"{column} < {low:g}" if low is not None else "",
                                         f"{column} > {high:g}" if high is not None else "") if part)


def rule_checks(rules: list[dict], columns: dict) -> list[tuple[str, str]]:
    """(name, SQL expression true when the rule holds) per rule, for the one-scan preview query."""
    out = []
    for index, rule in enumerate(rules):
        if rule["rule"] == "unique":
            out.append((f"rule_{index}", f"count({rule['column']}) = count(distinct {rule['column']})"))
        elif rule["rule"] == "min_rows":
            out.append((f"rule_{index}", f"count(*) >= {int(rule['min'])}"))
        else:
            out.append((f"rule_{index}", f"sum(case when {rule_condition(rule, columns)} then 1 else 0 end) = 0"))
    return out
