# Data Product Builder v5: instructions for Claude Code

- Before changing dbt, Unity Catalog, SQL warehouse, Databricks App, Model Serving, Lakebase or Jobs code, load the
  matching vendored skill (`.claude/VENDORED_SKILLS.md` has the map) and follow it for the pinned versions
  (dbt-core / dbt-databricks 1.11.8).
- Procedures (delete, versions, tests) go into tested engine code, not into the app agent's prompts or skills.
- Plan and decisions: `FEEDBACK_PLAN.md`, `ARCHITECTURE_PLAN.md`. Design brief: `frontend/DESIGN.md`.
- Before handing over UI work: `cd frontend && npm run e2e` (needs the server running) and `node e2e/screens.mjs`.
