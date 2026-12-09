---
name: change-product
description: Changing a data product that is already merged - same KPI name, new version.
---

# Changing a merged data product

- Keep the same KPI name: it names the gold model, so a new name is a new product.
- Collect the inputs and the KPI as for a new one, with the change the user wants; the contract card says the new
  version: 1.0.0 → 1.1.0 when nothing anyone uses breaks, 2.0.0 marked BREAKING when it does (a column removed or
  renamed). Say so in a few words.
- If find_existing_product shows an open pull request for it, it can't be changed until that one is reviewed.
