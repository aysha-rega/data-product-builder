"""The data contract (ODCS) and the data product description (ODPS): written from the product's details, checked,
and compared with the merged version to decide the new version number.

  odcs / odps    the two documents
  lint_odcs      datacontract lint
  check_odps     the ODPS JSON schema
  compare        datacontract breaking: the merged contract vs the new one → which changes, and whether they break
  next_version   1.0.0 → 1.1.0 (nothing breaks) or 2.0.0 (something does)

A product is {id, title, domain, gold, owner, purpose, refresh, kpi, sources}; the KPI spec rides along in the ODPS
document (customProperties), so a merged product can be changed later from exactly what it was built from.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from jsonschema.validators import validator_for

ODCS_VERSION = "v3.2.0"   # the newest ODCS datacontract-cli 1.2.12 validates
ODPS_VERSION = "v1.1.0"
ODPS_SCHEMA = json.loads((Path(__file__).parent / "odps-v1.1.0.schema.json").read_text())
DATACONTRACT = str(Path(sys.executable).absolute().parent / "datacontract")
BUILDER = "data-product-builder-v5"
REFRESH = {"hourly": "h", "daily": "d", "weekly": "w"}
LOGICAL = {"integer": "integer", "int": "integer", "bigint": "integer", "smallint": "integer", "tinyint": "integer",
           "string": "string", "varchar": "string", "text": "string", "date": "date", "timestamp": "timestamp",
           "boolean": "boolean", "decimal": "number", "double": "number", "float": "number"}


def quality(rule: dict, columns: dict) -> dict:
    """An extra rule (kpi.RULES) as an ODCS quality entry. datacontract dbt sync makes it a dbt test: nullValues →
    not_null, duplicateValues → unique, invalidValues → accepted_values, rowCount and sql → a singular test. In a sql
    rule, {model} becomes the model's ref."""
    from . import kpi
    text = kpi.rule_text(rule)
    if rule["rule"] == "not_null":
        return {"type": "library", "metric": "nullValues", "mustBe": 0, "description": text}
    if rule["rule"] == "unique":
        return {"type": "library", "metric": "duplicateValues", "mustBe": 0, "description": text}
    if rule["rule"] == "accepted_values":
        return {"type": "library", "metric": "invalidValues", "arguments": {"validValues": list(rule["values"])},
                "mustBe": 0, "description": text}
    if rule["rule"] == "min_rows":
        return {"type": "library", "metric": "rowCount", "mustBeGreaterOrEqualTo": int(rule["min"]), "description": text}
    return {"type": "sql", "description": text, "mustBe": 0,
            "query": f"SELECT COUNT(*) FROM {{model}} WHERE {kpi.rule_condition(rule, columns)}"}


def lifecycle(product: dict) -> list[dict]:
    """The owner-review and retirement dates, as custom properties on both documents. status says where the product
    is in its life: active (once merged), deprecated (retiring on retirementDate), retired."""
    props = [{"property": "reviewEveryMonths", "value": product.get("review_every", 6)},
             {"property": "reviewDate", "value": product.get("review_date")}]
    if product.get("retire_on"):
        props.append({"property": "retirementDate", "value": product["retire_on"]})
    return [p for p in props if p["value"] is not None]


def measure_rules(product: dict, column: str) -> list[dict]:
    """The rules that come with a ratio (they're part of how it's defined, so they can't be removed): it's left empty
    when its denominator is empty or 0, and it's never below zero. As contract rules, dbt tests them on every build."""
    spec = product["kpi"]
    if spec.get("shape") != "ratio" or column != spec.get("output"):
        return []
    denominator = spec["denominator"]["name"]
    words = denominator.replace("_", " ")
    return [{"type": "sql", "description": f"Left empty when there are no {words}", "mustBe": 0,
             "query": f"SELECT COUNT(*) FROM {{model}} WHERE ({denominator} IS NULL OR {denominator} = 0) "
                      f"AND {column} IS NOT NULL"},
            {"type": "sql", "description": "Never below zero", "mustBe": 0,
             "query": f"SELECT COUNT(*) FROM {{model}} WHERE {column} < 0"}]


def odcs(product: dict, columns: dict, version: str) -> dict:
    """columns: the gold model's columns, in order: {name: {data_type, pii, key, logic, description}}. Extra rules
    asked for at the results step ride along in product["quality"]."""
    rules = product.get("quality", [])
    keys = [name for name, info in columns.items() if info["key"]]
    properties = []
    for name, info in columns.items():
        field = {"name": name, "logicalType": LOGICAL.get(info["data_type"].lower().split("(")[0], "string"),
                 "physicalType": info["data_type"]}
        if info.get("description"):
            field["description"] = info["description"]
        if info["key"]:
            field |= {"required": True, "primaryKey": True, "primaryKeyPosition": keys.index(name) + 1}
            if len(keys) == 1:
                field["unique"] = True
        if info["pii"]:
            field |= {"classification": "restricted", "tags": ["pii"]}
        if info.get("logic"):
            field |= {"transformLogic": info["logic"], "transformSourceObjects": product["sources"]}
        own = [quality(rule, columns) for rule in rules if rule.get("column") == name] + measure_rules(product, name)
        if own:
            field["quality"] = own
        properties.append(field)
    table_rules = [quality(rule, columns) for rule in rules if rule["rule"] == "min_rows"]
    return {"apiVersion": ODCS_VERSION, "kind": "DataContract", "id": product["id"], "name": product["title"],
            "version": version, "status": product.get("status", "active"), "domain": product["domain"],
            "team": {"name": product["owner"]},
            "description": {"purpose": product["purpose"], "usage": product["kpi"]["definition"]},
            "schema": [{"name": product["gold"], "physicalName": product["gold"], "physicalType": "table",
                        "description": product["kpi"]["definition"], "properties": properties}
                       | ({"quality": table_rules} if table_rules else {})],
            "slaProperties": [{"property": "frequency", "value": 1, "unit": REFRESH[product["refresh"]]}],
            "customProperties": lifecycle(product)}


def odps(product: dict, version: str, ports: list[dict] | None = None) -> dict:
    """ports: the output ports when the product has versions (one per live version); one port otherwise."""
    return {"apiVersion": ODPS_VERSION, "kind": "DataProduct", "id": product["id"], "name": product["title"],
            "version": version, "status": product.get("status", "active"), "domain": product["domain"],
            "description": {"purpose": product["purpose"]}, "team": {"name": product["owner"]},
            "inputPorts": [{"name": source, "version": "1.0.0"} for source in product["sources"]],
            "outputPorts": ports or [{"name": product["gold"], "version": version, "type": "dbt model",
                                      "contractId": product["id"]}],
            "customProperties": [{"property": "dataProductBuilder", "value": BUILDER}, *lifecycle(product),
                                 {"property": "builderSpec", "value": product}]}


def lint_odcs(odcs_yaml: str) -> str | None:
    """None when valid, or what datacontract lint said."""
    with tempfile.NamedTemporaryFile("w", suffix=".odcs.yaml") as file:
        file.write(odcs_yaml)
        file.flush()
        run = subprocess.run([DATACONTRACT, "lint", file.name], capture_output=True, text=True)
    return None if run.returncode == 0 else f"The contract isn't valid ODCS: {run.stdout[-400:]}"


def check_odps(document: dict) -> str | None:
    errors = [error.message for error in validator_for(ODPS_SCHEMA)(ODPS_SCHEMA).iter_errors(document)]
    return f"The product description isn't valid ODPS: {'; '.join(errors)}" if errors else None


def compare(before_yaml: str, after_yaml: str) -> dict:
    """{"breaking": bool, "changes": ["Added avg_days_lost", "Removed trir (breaking)", ...]}."""
    with tempfile.TemporaryDirectory() as folder:
        before, after = Path(folder) / "before.odcs.yaml", Path(folder) / "after.odcs.yaml"
        before.write_text(before_yaml)
        after.write_text(after_yaml)
        run = subprocess.run([DATACONTRACT, "breaking", str(before), str(after)], capture_output=True, text=True,
                             env=os.environ | {"COLUMNS": "200"})   # wide enough that no field is cut short
    changes = []
    for line in run.stdout.split("Details")[0].splitlines():
        cells = [cell.strip() for cell in line.strip("│ ").split("│")]
        if len(cells) == 3 and cells[0] in ("ERROR", "WARNING", "INFO"):
            changes.append(f"{cells[1]} {cells[2].split('.')[-1]}" + (" (breaking)" if cells[0] == "ERROR" else ""))
    return {"breaking": run.returncode != 0, "changes": changes}


def next_version(version: str, breaking: bool) -> str:
    major, minor, _ = (int(part) for part in version.split("."))
    return f"{major + 1}.0.0" if breaking else f"{major}.{minor + 1}.0"


def dump(document: dict) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
