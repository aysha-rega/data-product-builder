---
name: collect-outputs
description: Step 1, the outputs - the data product's owner, purpose, title and refresh.
---

# Collecting the output details

The facts say what's missing. First read request_in_users_words in the facts: it often already has the owner
("for the HSE analytics team" → owner "HSE analytics team") and the purpose (any "to ..." → purpose).
Call set_output with those straight away. Ask, with ask_user, only for what's still missing, one at a time.

| detail | where it usually is |
|---|---|
| owner | "for the HSE analytics team", "owned by site safety" |
| purpose | any "to ..." in the request: "to compare site safety", "to track lost time" |
| title | only if the user wants one other than the KPI's title |
| refresh | daily unless the user says hourly or weekly; don't ask |

- Call set_output as soon as you know any of them, with only what the user said.
- When nothing is missing, call show_contract_card (the contract-review skill).
