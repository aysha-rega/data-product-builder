---
name: naming-conventions
description: How models and data products are named in the medallion layers. Load it when naming a KPI, or when asked.
---

# Naming conventions

| Layer | Name | Holds |
|---|---|---|
| Bronze | `brz_<domain>_<entity>` | the raw data as it arrived; not built by dbt |
| Silver | `slv_<domain>_<entity>` | cleaned and typed |
| Gold | `gld_<domain>_<kpi>` | one business KPI, published as a data product |

- domain: one word (hse). kpi: what it measures, lowercase words joined by _ (trir, lost_days_per_site).
- The data product id is `<domain>-<kpi>` (hse-trir); its contract `gld_<domain>_<kpi>.odcs.yaml` sits beside its
  SQL; its description is `data_products/<id>.odps.yaml`.
- The code writes every name from these rules and checks them; give it the KPI's name, never a model name.
