# dbt_gea: GEA safety data (synthetic sample)

A small dbt project for testing the Data Product Builder with GEA-shaped data. **All data is synthetic**: made by
the Data Product Builder's sample generator, shaped like four tables of the GEA standards DDL.

| Bronze (seeds) | From the DDL table | Rows | Silver |
|---|---|---|---|
| `brz_gea_org_units` | `org_unit_mapping` | 31 | `slv_gea_org_units`: the group, 5 divisions, 25 plants |
| `brz_gea_incidents` | `incident_data` | 5,000 | `slv_gea_incidents`: one row per safety event, with injury / recordable / lost-time / near-miss flags |
| `brz_gea_working_hours` | `working_hour_data` | 575 | `slv_gea_working_hours`: hours worked, injuries and lost days per plant per month |
| `brz_gea_measures` | `measure_data` | 2,500 | `slv_gea_measures`: corrective actions, open or closed |

Jan 2025 to Nov 2026. Personal data: `reported_by_id` and `external_person_name` in `slv_gea_incidents`.
Gold models are made by the Data Product Builder (`gld_gea_<kpi>`), one pull request per data product.

Locally: `dbt seed && dbt build --exclude resource_type:seed` (DuckDB). On Databricks the bronze tables are loaded
into `<catalog>.<bronze schema>` from the seed files by the app's Setup screen.
