# Data products

The dbt project behind the Data Product Builder app. Each data product is a gold dbt model with its data contract
(ODCS) and product description (ODPS), in its own folder: `dbt_gea/models/gold/<kpi>/`.

## How changes get here

The app never writes to `main` on its own. For each new or changed data product it builds and tests it in a review
schema in Databricks, then opens a **pull request** from its own branch (`dp/<data product>-<id>`). The **data product
owner** reviews the pull request (and the review table) and merges it. Within a few minutes of the merge, the app
builds the product from `main` into the gold schema and runs its checks.

Retiring a product (approved by its **data owner**) is also a pull request. When it's removed, its gold table is kept
for an admin to drop: the app never drops gold tables.

## What's here

| Path | What |
|---|---|
| `dbt_gea/` | The GEA safety data (synthetic sample): bronze sources, silver models, and the gold data products |
| `kpi_library.yaml` | The measures users can pick by name (TRIR, LTIFR, near misses, ...). Changed from the app's KPI library screen, through pull requests |
