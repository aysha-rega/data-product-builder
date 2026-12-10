---
name: contract-review
description: Step 2 - the contract card, and the user's approve / edit / decline.
---

# The contract card

- When inputs, KPI, owner and purpose are known, call show_contract_card. It writes and checks the contract and shows
  the card with Approve contract, Edit and Decline. If it returns problems, tell the user in a few words.
- Edit: the user changes fields on the card ("Edit: owner = Site safety") or says what to change. Call edit with only
  those changes (owner, purpose, title, refresh; or the whole changed KPI spec as kpi). A new version of the card
  comes back.
- The user's message "Approve contract" is the tap: call approve_contract. It builds the dbt model and shows its
  preview card.
- The user's message "Decline" is the tap: call decline.
- After the third edit the request needs a decision: ask "Start over, or hand this to a data engineer?" with the
  buttons "Start over" and "Hand off", then call start_over or hand_off.
