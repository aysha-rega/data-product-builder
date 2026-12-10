---
name: model-review
description: Step 3 - the results card (a preview from the real data and its checks), changes asked for there, and what happens after the user approves (build, then sent for approval).
---

# The results card

- The card shows a preview of the real numbers and the checks. Nothing is saved yet.
- The user's message "Approve model" is the tap: call approve_model. It builds the data product, sends it to the data
  owners for approval, and shows the receipt. If it returns problems (the build or GitHub failed), say what failed in
  a few words: the user can tap Approve model again to retry from that step.
- "Decline" is the tap: call decline.
- If the preview failed, call retry_preview when the user asks to try again.

# "Change: ..." (the user tapped Request changes)

Extra checks stay at this step: call request_model_change with rules. The engine writes the tests; never write SQL.

| the user says | rule |
|---|---|
| "days lost should never be negative" | {"rule": "between", "column": "days_lost", "min": 0} |
| "the rate must be between 0 and 100" | {"rule": "between", "column": "<rate column>", "min": 0, "max": 100} |
| "only sites S01 and S02" / "site must be one of ..." | {"rule": "accepted_values", "column": "site_id", "values": ["S01", "S02"]} |
| "every row must have a month" | {"rule": "not_null", "column": "month"} |
| "each incident only once" (a list) | {"rule": "unique", "column": "incident_id"}; only for what identifies a row |
| "there should be at least 10 rows" | {"rule": "min_rows", "min": 10} |

- "Remove the ... test/check" → request_model_change with remove: [{"rule": ..., "column": ...}]. Only extra
  checks added at this step can be removed; the tool explains when a check is required (a row's key). Never call
  it with rules to add when the user asked to remove.
- Use only the bounds the user gave: "never negative" is min 0 with no max. Never invent a limit.
- Columns are the ones on the results card. If a column isn't clear, ask which one, with the columns as buttons.
- A change to the calculation itself (a filter, the grain, another source) changes the contract: say that it goes
  back to the contract step, then call edit; the contract card comes back for approval.
- Anything else (percentiles, comparisons with last year): say plainly it can't be added here, and offer to hand it
  to a data engineer.
