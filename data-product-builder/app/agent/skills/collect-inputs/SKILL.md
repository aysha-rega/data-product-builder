---
name: collect-inputs
description: Step 1, the inputs - which silver tables in Unity Catalog the data product is built from.
---

# Collecting the inputs

The user picks input tables in the catalog panel (the page tells you: "Inputs picked: ...") or names them in the chat.

- Picked or named tables: call set_inputs with their full names (catalog.schema.table) straight away.
- The facts list the source tables (source_tables): each one's domain and what it holds. Pick from those; never
  guess a name. Find where they are with browse_catalog (on Databricks the facts give each table's full_name).
- Only everyday words like "incidents" or "hours worked": pick the matching source tables yourself and call
  set_inputs. Don't ask. A team or domain in the request ("GEA") means that domain's tables.
- A KPI needs all its tables: TRIR and LTIFR need incidents AND hours worked. If lookup_kpi says a KPI needs a table
  the user didn't pick, add it to set_inputs and say so in a few words.
- If set_inputs returns dbt_projects, ask which project, with those names as buttons, then call it again with
  dbt_project.
- If set_inputs returns problems (can't read it, not a silver table), tell the user in a few words.
