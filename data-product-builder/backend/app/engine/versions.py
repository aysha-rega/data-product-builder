"""A data product with two versions side by side, as dbt model versions (vendored skill working-with-dbt-mesh,
references/model-versions.md):

  models/gold/<gold>_v1.sql, <gold>_v2.sql    one SQL file per version → tables <gold>_v1, <gold>_v2
  models/gold/<gold>-v1.odcs.yaml, -v2...     one contract per version (datacontract dbt sync's convention)
  models/gold/<gold>.yml                      versions: [{v: 1, deprecation_date}, {v: 2}], latest_version: 1
  <gold>                                      a view on the latest version (dbt 1.11: the create_latest_version_view
                                              post-hook dbt recommends), so everyone reading <gold> keeps the old
                                              numbers until the owner moves latest_version to the new one

A new version starts as non-latest: introducing it and promoting it are separate changes (dbt's migration rule).
"""

from datetime import date, timedelta

import yaml

RETIRE_OLD_AFTER_DAYS = 90
MOST_LIVE = 2
MACRO_PATH = "macros/create_latest_version_view.sql"
# dbt Labs' recommended pattern for dbt Core ≤ 1.11 (model-versions reference), unchanged apart from these comments.
MACRO = """{% macro create_latest_version_view() %}
    -- Run as a post-hook on a versioned model: on its latest version only, creates (or replaces) a view at the
    -- unsuffixed name pointing to that version, so "<model>" always means the latest and "<model>_vN" a pinned one.
    {% if model.get('version') and model.get('version') == model.get('latest_version') %}
        {% set new_relation = this.incorporate(path={"identifier": model['name']}) %}
        {% set existing_relation = load_relation(new_relation) %}
        {% if existing_relation and not existing_relation.is_view %}
            {{ drop_relation_if_exists(existing_relation) }}
        {% endif %}
        {% set create_view_sql -%}
            create or replace view {{ new_relation }} as select * from {{ this }}
        {%- endset %}
        {% do log("Creating view " ~ new_relation ~ " pointing to " ~ this, info = true) if execute %}
        {{ return(create_view_sql) }}
    {% else %}
        select 1 as id
    {% endif %}
{% endmacro %}
"""


def model_yaml(folder, gold: str):
    """The model's YAML on main: in its product folder (models/gold/<kpi>/) or, for older products, models/gold/."""
    return next((folder / "models" / "gold").rglob(f"{gold}.yml"), folder / "models" / "gold" / f"{gold}.yml")


def live(folder, gold: str) -> list[int]:
    """The versions of a model on main ([] when it isn't versioned yet)."""
    path = model_yaml(folder, gold)
    if not path.exists():
        return []
    for model in (yaml.safe_load(path.read_text()) or {}).get("models", []):
        if model.get("name") == gold and model.get("versions"):
            return sorted(int(v["v"]) for v in model["versions"])
    return []


def latest(folder, gold: str) -> int | None:
    path = model_yaml(folder, gold)
    for model in (yaml.safe_load(path.read_text()) or {}).get("models", []) if path.exists() else []:
        if model.get("name") == gold and model.get("latest_version") is not None:
            return int(model["latest_version"])
    return None


def finish(yml: str, gold: str, latest_version: int, older: list[int], retire_on: str) -> str:
    """After datacontract dbt sync wrote the versioned model's YAML: latest_version stays where it was (sync moves it
    to the newest), the pointer view is created on the latest version, and older versions get a deprecation date
    (dbt then warns anyone still using them)."""
    document = yaml.safe_load(yml)
    for model in document.get("models", []):
        if model.get("name") != gold:
            continue
        model["latest_version"] = latest_version
        model.setdefault("config", {})["post_hook"] = ["{{ create_latest_version_view() }}"]
        for entry in model.get("versions", []):
            if int(entry["v"]) in older:
                entry["deprecation_date"] = retire_on
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def retire_date() -> str:
    return (date.today() + timedelta(days=RETIRE_OLD_AFTER_DAYS)).isoformat()
