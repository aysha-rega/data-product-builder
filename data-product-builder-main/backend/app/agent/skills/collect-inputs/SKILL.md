---
name: collect-inputs
description: Step 1, the inputs - which silver tables in Unity Catalog the data product is built from.
---

# Collecting the inputs

The user picks input tables in the catalog panel (the page tells you: "Inputs picked: ...") or names them in the chat.

- Picked or named tables: call set_inputs with their full names (catalog.schema.table) straight away.
- Two datasets. HSE: slv_hse_incidents, slv_hse_hours_worked, slv_hse_sites. GEA: slv_gea_incidents (safety events
  with is_recordable / is_lost_time / is_near_miss flags, by plant and division), slv_gea_working_hours
  (hours_worked, injuries and lost_days per plant per month), slv_gea_measures (corrective actions with is_closed
  and priority), slv_gea_org_units. Find their catalog with browse_catalog: hse_dev / gea_dev on a laptop,
  hse_dataproducts (schema silver) on Databricks. "GEA" anywhere in the request means the slv_gea_* tables.
- Only words like "incidents" or "hours worked": the HSE silver tables are slv_hse_incidents (incidents, recordable,
  lost time, days lost, near misses), slv_hse_hours_worked (hours worked per site per month) and slv_hse_sites (site
  name, region, country). Call browse_catalog to find their catalog and schema, then set_inputs. Don't ask.
- A KPI needs all its tables: TRIR and LTIFR need incidents AND hours worked. If lookup_kpi says a KPI needs a table
  the user didn't pick, add it to set_inputs and say so in a few words.
- If set_inputs returns dbt_projects, ask which project, with those names as buttons, then call it again with
  dbt_project.
- If set_inputs returns problems (can't read it, not a silver table), tell the user in a few words.
