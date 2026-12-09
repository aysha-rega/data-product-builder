# Vendored agent skills

Official skills from dbt Labs and Databricks, copied unmodified so every Claude Code session on v5 loads them (they
appear as `data_product_builder/v5:<skill>`). They guide the people and coding agents who build this app; the app's
own ADK agent doesn't load them (it never runs commands or writes SQL/YAML; its skills are in
`backend/app/agent/skills/`).

| Source | Commit | Licence |
|---|---|---|
| github.com/dbt-labs/dbt-agent-skills | b8facde20b7a92c40ce3e6b86b71c4b92aa44040 | Apache-2.0 (`vendor-licenses/dbt-agent-skills-LICENSE`) |
| github.com/databricks/databricks-agent-skills | 6aff81d0d365f186d91582327fd4f91d3d8ce021 | Databricks License: use only with Databricks services; keep LICENSE and NOTICE with copies (`vendor-licenses/`). To be confirmed by Candescent legal. |

## Which skill for which part of v5

| Part of v5 | Skill |
|---|---|
| dbt models, tests, `dbt build/compile` (`backend/app/engine/dbt.py`, `kpi.py`) | running-dbt-commands, using-dbt-for-analytics-engineering, adding-dbt-unit-test |
| Model versions, deprecation, contracts (Part C) | working-with-dbt-mesh |
| dbt errors in a build | troubleshooting-dbt-job-errors, fetching-dbt-docs |
| Unity Catalog browsing, PII tags, grants, system tables for usage (`catalog.py`, `builder.tag_pii`) | databricks-unity-catalog |
| Preview queries on the SQL warehouse (`dbt.query`) | databricks-dbsql, databricks-python-sdk |
| The Databricks App itself (`app.yaml`, user authorization, deploy) | databricks-apps-python, databricks-core |
| The AI model endpoint (`agent.model`) | databricks-model-serving |
| `DATABASE_URL` on Lakebase | databricks-lakebase |
| CD drop/archive job, review schedule (Part C) | databricks-dabs, databricks-jobs |

## Updating
Re-clone both repositories, copy the same skill folders over these, update the commits above, and re-run the tests.
