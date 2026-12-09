# Data Product Builder v5

The production version of the data product builder. Architecture: [ARCHITECTURE_PLAN.md](ARCHITECTURE_PLAN.md).

## Status: Phases 1–4 built; business feedback Parts A–C done (see FEEDBACK_PLAN.md); sidebar folders and delete

| Phase | Goal | Status |
|---|---|---|
| 1 Foundation | Request state machine and storage, UC pickers as the user, single-door actions, reconciler, React shell | **Built** |
| 2 Contract stage | Agent, collection, contract generation, edit loop, KPI library | **Built** |
| 3 Model + preview | dbt generation, query-only preview, checks | **Built** |
| 4 DEV + PR | Precheck, DEV build, branch, pull request | **Built** |
| 5 CI/CD | PR CI, PROD deploy, CODEOWNERS | |
| 6 Hardening | AI Gateway limits, cost dashboards, cleanup | |

## The flow

```
pick tables (pickers or chat) → KPI (library or custom) → owner, purpose
 → contract card  (ODCS + ODPS, checks, diff vs the previous version)   Approve · Edit (max 3) · Decline (reason)
 → model card     (dbt SQL + YAML, preview rows from a query, checks; nothing stored)   Approve · Edit · Decline
 → DEV build of the gold table → branch dp/<id>-<n> → one pull request → receipt
reviewers merge in GitHub (the app never merges) → CI/CD to PROD (Phase 5)
```

## What's where

```
backend/app/
  states.py, db.py, store.py   request states and moves; requests, versions, approvals, claims, events
  gate.py                      the single door: right card, exact button words, newest version, once per version
  catalog.py                   Unity Catalog pickers as the signed-in user (local: sample_catalog.json)
  reconciler.py                resumes outside steps after a restart; abandons requests idle 14 days
  builder.py                   every step of the journey, in code: inputs, KPI, contract card, model card, deliver
  engine/kpi.py, kpi_library.yaml   KPIs as data (ratio, aggregate, detail) → SQL and checks; no free SQL
  engine/contract.py           ODCS 3.2.0 / ODPS 1.1.0, lint, breaking-change check, next version
  engine/dbt.py                project from main, compile, query-only preview, DEV build
  engine/repo.py               GitHub: branch, one commit, pull request (no merge)
  agent/                       one ADK agent: policy + per-turn facts, tools offered by state, skills for guidance
  chat.py                      the conversation (server-sent events), KPI library and data products routes
frontend/src/
  pages/                       Home (my requests), Workspace (steps · chat · data source/history), KPI library,
                               Data products
  components/chat/             conversation, cards (contract, model, receipt, question), agent-steps toggle
```

## Configuration

Everything is an environment variable; nothing secret is in the code.

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | unset → in-memory SQLite | Where requests and the audit log live. Set it to switch to Postgres or Lakebase: `postgresql+psycopg://user@host:5432/db`. Nothing else changes. |
| `GITHUB_REPO` | unset → no agent | The dbt repo, `owner/name`. |
| `GITHUB_TOKEN` | the `gh` CLI login (laptop only) | Token that can push branches and open PRs. On Databricks, a secret. |
| `SERVING_ENDPOINT` | unset → Gemini (laptop only) | The model: `databricks-qwen35-122b-a10b` (Qwen 3.5 122B, chosen 2026-12-06 after GPT-OSS hallucinated). Any Databricks chat endpoint works, e.g. Claude in an enterprise workspace. |
| `PLATFORM` | `local` | `databricks` reads the signed-in user from the app's headers. |
| `CATALOG_SOURCE` | `sample` | `databricks` reads Unity Catalog as the user. |
| `DBT_TARGET` | `local` | `local` previews on DuckDB; `databricks` previews and builds on the SQL warehouse. |
| `WAREHOUSE_ID` | | SQL warehouse for `databricks`. |
| `UC_CATALOG` | `hse_dataproducts` | Catalog for the DEV gold tables. |
| `DEV_USER` | | Who you are on a laptop. |
| `ORG_NAME` | `GEA` | The organization shown in the header and title. |
| `RECONCILE_EVERY` | `60` | Seconds between checks of open review requests on GitHub (merged → Approved, closed → Not approved). The page also checks when a waiting request is opened. 0 turns the loop off. |

In memory means everything is gone on restart. On a laptop, `DATABASE_URL=sqlite:////<path>/backend/.local/v5.db` keeps chats across restarts (`.local/` is git-ignored). For a pilot, point `DATABASE_URL` at Lakebase
or the team's Postgres.

## Run locally

```
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt     # once
cd frontend && npm install && npm run build                                                # once, and after UI changes
cd backend && GITHUB_REPO=owner/dbt-projects SERVING_ENDPOINT=databricks-qwen35-122b-a10b \
  DATABRICKS_CONFIG_PROFILE=<profile> DEV_USER=you@example.com \
  .venv/bin/uvicorn app.main:create_app --factory --port 8015                              # http://localhost:8015
```
For UI work with hot reload: `cd frontend && npm run dev` (proxies `/api` to 8015). The first request takes a minute or
two longer: it downloads the dbt project and builds the local preview data.

## Tests

```
cd backend && .venv/bin/python -m pytest -q              # 58 tests (fake GitHub, local dbt)
cd frontend && npm test && npx tsc -b && npm run build   # 22 tests, type check, build
cd frontend && npm run e2e                               # 12 steps through the running app in Chrome
cd frontend && node e2e/screens.mjs                      # screenshots at 1280/1512/1920, light and dark
```
`npm run e2e` needs the server running with the agent configured. It creates a request from the New data product
box, chats, edits and approves the contract, checks the model preview, declines with a reason, and opens every
page. It fails on any page error or blank screen, and saves a screenshot of each failure in `e2e/`.
On Postgres or Lakebase: `TEST_DATABASE_URL=postgresql+psycopg://user@host/db .venv/bin/python -m pytest -q` (it
empties that database).

Agent scenarios, run against the real model and repo (2026-12-05):

| Scenario | Result |
|---|---|
| LTIFR to a pull request | Pass: PR raised, DEV table built |
| Near-miss ratio, preview | Pass: all checks |
| Custom totals (incidents, days lost) | Pass |
| Edit the owner, then approve | Pass: card v2, then the model card |
| Decline with a reason | Pass: declined, product released |
| Typed "yes" on a card | Pass: refused, asks for the button |
| Detail list with personal data | Pass: `reported_by` hidden in the preview |
| KPI whose table doesn't exist | Pass in 2 of 3 runs: says so plainly. In the third it went on to offer a custom KPI |

## Not yet

- Postgres/Lakebase: the store is written for it, but only SQLite has been tested.
- Deployment as a Databricks App.
- Phase 5 (CI/CD, CODEOWNERS) and Phase 6 (hardening).
- Repeatable evals (3 runs per scenario, pass only if all 3 pass).
