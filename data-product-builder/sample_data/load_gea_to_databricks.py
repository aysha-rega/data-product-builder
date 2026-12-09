"""Loads the dbt_gea sample into Databricks, as the person running it (they own the tables):

  1. the seed CSVs → a Unity Catalog volume (<catalog>.bronze.landing/gea/)
  2. bronze tables  brz_gea_* = read_files(the CSV)
  3. silver views   slv_gea_* = the dbt_gea silver SQL (sources resolved), with the column descriptions from
                    _silver_models.yml, and personal-data columns tagged pii = true

Repeatable (create or replace). Run from v5/backend:
  DATABRICKS_CONFIG_PROFILE=<profile> .venv/bin/python ../sample_data/load_gea_to_databricks.py <warehouse id> [catalog]
"""

import re
import sys
from pathlib import Path

import yaml
from databricks.sdk import WorkspaceClient

sys.path.insert(0, str(Path(__file__).parents[1] / "backend"))
from app import warehouse   # noqa: E402

WAREHOUSE = sys.argv[1]
CATALOG = sys.argv[2] if len(sys.argv) > 2 else "hse_dataproducts"
PROJECT = Path(__file__).parent / "dbt_gea"
w = WorkspaceClient()


def sql(statement: str, what: str) -> list:
    _, rows = warehouse.run(w, WAREHOUSE, statement, seconds=600, what=what)
    return rows


def quoted(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


# 1. the CSVs into a volume
sql(f"create volume if not exists {CATALOG}.bronze.landing comment 'Files loaded into bronze tables.'", "Volume")
for csv in sorted((PROJECT / "seeds").glob("*.csv")):
    with csv.open("rb") as data:
        w.files.upload(f"/Volumes/{CATALOG}/bronze/landing/gea/{csv.name}", data, overwrite=True)
    print("uploaded", csv.name)

# 2. bronze tables, typed from the files
sources = {t["name"]: t["description"] for t in
           yaml.safe_load((PROJECT / "models/bronze/_bronze_sources.yml").read_text())["sources"][0]["tables"]}
for name, description in sources.items():
    sql(f"create or replace table {CATALOG}.bronze.{name} comment {quoted(description)} as "
        f"select * from read_files('/Volumes/{CATALOG}/bronze/landing/gea/{name}.csv', format => 'csv', "
        "header => true, inferSchema => true)", f"Bronze {name}")
    count = sql(f"select count(*) from {CATALOG}.bronze.{name}", "Count")[0][0]
    print(f"bronze {name}: {count} rows")
for column in ("created_by_id", "external_name"):
    sql(f"alter table {CATALOG}.bronze.brz_gea_incidents alter column {column} set tags ('pii' = 'true')", "Tag")

# 3. silver views: the dbt SQL with its sources resolved, column descriptions, personal data tagged
models = {m["name"]: m for m in yaml.safe_load((PROJECT / "models/silver/_silver_models.yml").read_text())["models"]}
for name, model in models.items():
    body = (PROJECT / "models/silver" / f"{name}.sql").read_text()
    body = re.sub(r"\{\{\s*source\('bronze',\s*'(\w+)'\)\s*\}\}", rf"{CATALOG}.bronze.\1", body)
    body = "\n".join(line for line in body.splitlines() if not line.strip().startswith("--"))
    columns = ",\n  ".join(f"{c['name']} comment {quoted(c.get('description', ''))}" for c in model["columns"])
    sql(f"create or replace view {CATALOG}.silver.{name} (\n  {columns}\n) comment {quoted(model['description'])} as\n"
        f"{body}", f"Silver {name}")
    for c in model["columns"]:
        if ((c.get("config") or {}).get("meta") or {}).get("pii"):
            sql(f"alter view {CATALOG}.silver.{name} alter column {c['name']} set tags ('pii' = 'true')", "Tag")
    print(f"silver {name}: {sql(f'select count(*) from {CATALOG}.silver.{name}', 'Count')[0][0]} rows")
