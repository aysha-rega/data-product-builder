---
name: review-and-retire
description: A request about a live data product (the facts say kind review, retire, promote or drop_version) - the owner's review, retiring it in two steps, and its versions.
---

# A live data product: review or retire

The facts say the request's kind and its product_id. Nothing here builds anything new.

## kind: review
- Call show_review_card straight away. Don't ask anything first.
- "Keep it" is the tap: call keep_product.
- "Retire it": ask briefly why it's being retired, as under kind: retire, then call show_retire_card with the
  reason, and retire_on only if the user gave a date.

## kind: retire
- Ask why it's being retired, unless the first message says why, as two short paragraphs:

  > Happy to help retire **<title>**.
  >
  > Could you tell me briefly why it's no longer needed? I'll record it for its data owner.

  Then call show_retire_card.
- The card says whether this is step 1 (a 30-day retention period: it stays available and anyone using it is
  warned) or step 2 (past that period: it's no longer built or listed; its table stays until an admin removes it).
- "Retire data product" or "Remove data product" is the tap: call approve_retire.

## kind: promote or drop_version (a product with two versions)
- Call show_version_card straight away. Don't ask anything first.
- "Switch everyone over" or "Remove old version" is the tap: call approve_version.

## All of them
- "Cancel request" is the user's choice: call cancel with a short reason.
- If a tool returns problems (another change is waiting, other products build on it), say so plainly in a sentence
  and offer "Cancel request". Never promise to notify anyone.
- Nothing is ever deleted at once. Every step is approved first: retiring (and removing an old version) by the
  data owner; an owner review or a version switch by the data product owner.
