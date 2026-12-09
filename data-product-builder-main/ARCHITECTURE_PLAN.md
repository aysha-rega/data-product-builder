# Data Product Builder v5 — production architecture plan

## Context

v1–v4 (`data_product_builder/v1..v4`) proved the idea end to end on Databricks + GitHub: a chat agent turns a business
request into an ODCS contract, an ODPS description and a dbt model, previews it, and raises a PR. They were demos built
around Karthik's colleague's thought process. **v5 is the product**: production grade, which she will pitch to C-suite
at her organization. This plan is the architecture; implementation follows in phases once it's agreed.

Her target flow (diagram, 2026-12-05):

```
Data source (Unity Catalog, DEV)
 → Step 1  input details (catalog, schema, tables) + output details (table name, columns, metadata)
 → Step 2  contract generated → preview → human: approve / decline / edit
 → Step 3  dbt model generated → run as preview (rows + SQL/YAML) → human: approve / decline / edit
 → Step 4  store in Databricks DEV        (only after approval)
 → Step 5  PR in git → reviewers merge → CI/CD deploys to PROD
```

## Decisions (settled with Karthik, 2026-12-05)

| Topic | Decision |
|---|---|
| Folder | `data_product_builder/v5/` |
| Platform | Databricks (App, Unity Catalog, Model Serving, SQL warehouse, Jobs) + GitHub |
| Edit at a review step | Chat edit + a few quick-edit fields on the card; card regenerates and re-validates |
| Preview before approval | Query only: compile the dbt model, run it as a limited SELECT, checks as queries. **Nothing written before approval** |
| After final approval | Build the gold table in DEV (step 4), raise the PR (step 5). Reviewers merge in GitHub; CI/CD deploys to PROD. **The app never merges** |
| Input picking | Unity Catalog pickers on the page (live, as the signed-in user) **and** the chat |
| KPI scope, release 1 | Includes ratio KPIs: TRIR, LTIFR, near-miss ratio, CA closure, audit completion, training compliance |
| Interface | Proper web app (React) inside the Databricks App |
| PR shape | One PR per data product (contract + dbt model); later CODEOWNERS with two reviewers |
| KPI library | YAML in git is the source of truth; engineers edit it, non-engineers use an app screen that raises a PR |
| UI components | Radix/shadcn + Tailwind, TypeScript |
| Agent internals in the UI | Hidden for business users; a details toggle shows skills and tool calls for engineers |
| Every input through the agent | Kept from money movement: taps and quick edits go to the agent as messages; safety lives in the tools' gates (see "Human in the loop"). Alternative noted: buttons call the API directly, bypassing the AI |

## Architecture

```
            ┌──────────────────── Databricks App ────────────────────┐
  User ───► │ React UI: chat + editable cards · UC pickers ·          │
            │           "My requests" (status) · SQL/YAML viewer      │
            │ FastAPI:  /chat · /pickers (as the user) · /requests    │
            │ Agent (ADK): skills + tools, per-turn facts from state  │
            │ Domain engine (no AI): contract · KPI templates · dbt   │
            │   generation · naming/PII checks · preview checks ·     │
            │   merge plan · version hash                             │
            └──┬──────────┬───────────┬───────────┬──────────┬──────┘
               │          │           │           │          │
        Unity Catalog   SQL       Databricks    Lakebase    GitHub App
        DEV / PROD    warehouse   Jobs (dbt)   (state,      branch → PR
        (sources,     (preview    dev build    audit,       ──► Actions CI
        gold, tags)   queries)                  sessions)       ──► CD to PROD
                                                                (Asset Bundles)
        Model Serving (AI Gateway: rate limits, usage) · MLflow Tracing · system tables (cost, audit)
```

| Layer | Responsibility | Built on |
|---|---|---|
| UI | Chat with cards (approve / decline / edit + quick fields); UC pickers; request list with live status; syntax-highlighted SQL/YAML and diffs; KPI library screen (edit → PR) | React (Vite), served by the app |
| API | `/chat` → agent; `/pickers` run **as the user** (`x-forwarded-access-token`); `/requests` (list, status, history); SSE status | FastAPI |
| Agent | One ADK agent; skills (collect-inputs, collect-outputs, contract-review, model-review, naming, kpi-patterns, change-product); per-turn facts (state, known details, missing details) via dynamic instruction; tap → card's tool forced | ADK on Model Serving (`databricks-gpt-oss-120b` today) via AI Gateway |
| Domain engine | Everything that must always be right: contract (ODCS 3.2.0 / ODPS 1.1.0, lint, breaking-change → semver), naming, PII, KPI templates, SQL/YAML generation, check generation, merge plan, content hash per version | Python package, unit-tested; reuses v4 modules |
| Execution | Preview: async SQL statements (poll by id, cancellable). Dev build: Jobs dbt task, `run-now` with an idempotency token | SQL Statement Execution API, Databricks Jobs |
| State + audit | `requests`, `versions` (artifacts + hash), `approvals`, `product_claims`, `events`, ADK sessions; nightly copy to Delta for reporting | Lakebase Postgres (app resource) |
| Git + CI/CD | GitHub App: branch `dp/<id>-<n>`, one commit, PR with the detailed description (v4). PR CI: lint, breaking check, naming, dbt build into `ci_pr_<n>`. Merge → bundle deploy to PROD | GitHub App, Actions (OIDC to Databricks), Asset Bundles |
| Data platform | DEV catalog (sources + dev gold), PROD catalog (CI/CD only); bronze/silver/gold schemas; PII tags; descriptions via persist_docs; objects owned by a **group**, not an app identity | Unity Catalog |

## Agent design

One ADK agent. The agent understands and asks; the engine generates; the gates make actions safe.

**Skills**: `collect-inputs` (step 1), `collect-outputs` (step 1), `kpi-patterns` (KPI library: inputs, formula,
constants), `naming-conventions`, `contract-review` (step 2), `model-review` (step 3), `change-product`.

**Tools**
- Read (as the user): `list_catalogs`, `list_schemas`, `list_tables`, `describe_table`, `find_existing_product`.
- Fill (save details on the request, no side effects): `set_inputs`, `set_output`, `choose_kpi`, `edit_field`.
- Screen (content from the engine): `ask_user`, `show_contract_card`, `show_model_card` (generate dbt → compile →
  query-only preview → checks).
  - **One tool per card, separate steps inside**: generate → validate → save version + hash → render. If validation
    fails, no card; the problems go back to the agent. The agent never handles the YAML/SQL, and the card on screen is
    always the version just generated and validated. The model card shows "Running preview…" and fills in when the
    async query finishes. Engine functions (`build_contract`, `check`, `render_card`, `generate_dbt`, `run_preview`)
    stay separate in code for unit tests and reuse.
- Action (gated single door): `approve_contract`, `approve_model` (→ dev build → PR), `decline(reason)`.
- The request's state decides which tools exist each turn; per-turn facts give the stage, known and missing details,
  and the card on screen.

**Example (TRIR per site per month)**: `choose_kpi(TRIR)` → `find_existing_product` → `set_inputs` (incidents + hours)
→ ask owner → `set_output` → contract card → Edit (`edit_field`) → card v2 → Approve (`approve_contract`) → model card
(ratio template SQL, preview rows, 5 checks) → Approve (`approve_model`: precheck → branch → DEV build → PR #n).

## New KPIs (not in the library)

- **Today (v4)**: no library; every KPI is a whitelisted formula (`name = formula`, columns, numbers, `+ - * / ( )`,
  sum/count/avg/min/max/round/coalesce/abs/distinct), one filter for the whole query, row-level join. Can't do
  two differently-filtered counts (near-miss ratio), aggregate-then-join (TRIR), or window functions.
- **v5, two paths**:
  1. Library KPI → `choose_kpi(name)`; the template carries inputs, formula, constant, null rule, tests.
  2. Custom KPI → the agent fills a **structured measure**: numerator and denominator (source, aggregate, per-measure
     filter), constant, grain, null rule, required business definition. The engine renders it with the same ratio
     template (per-measure filters → conditional aggregates generated by code). Card and PR are labelled
     "Custom KPI" / `custom-kpi`. Unsupported shapes (percentiles, windows) → said plainly, hand-off to a data engineer.
- **The library is data, not the skill**: `kpi_library.yaml` in the repo, read through `lookup_kpi`. A custom KPI joins
  the library only through a reviewed PR by a data owner (with definition + sign-off). The agent never edits skills:
  that would be a prompt-injection path and bypass review.
- **Who edits it, and how (decided)**: the YAML in git is the source of truth. Engineers edit it directly;
  non-engineers use a **KPI library screen** in the app, whose Save raises a PR with the change. CI checks every
  change (required fields, sources/columns exist, filters use allowed words only, generated SQL compiles, a sample
  calculation matches the expected result); the owner approves; merge. No Python for new KPIs: one engine function
  (`render_kpi(entry) → dbt SQL`) renders any entry. Python only for a new **kind** of calculation (e.g. aging
  buckets, percentiles), added once by an engineer.

## User interface (React)

**Borrowed from the codebase** (patterns, not copied code; `ibwo-adk/CLAUDE.md` marks that frontend frozen):
- `Candescent_hackathon/ibwo-adk/bridge/event_adapter.py` + `routes/chat.py` + `frontend/src/hooks/useAgentStream.js`:
  SSE over `fetch`, ADK events → UI events (`text_delta`, `skill_activated`, `tool_start/complete/error`,
  `user_input_required`, `done`), session id header, cancel endpoint, resume after a question.
- `ibwo-adk/frontend/src/components/chat/ToolDetail.jsx` → a **card registry** (card kind → renderer).
- `ibwo-adk/frontend/src/stores/appStore.js`: Zustand, state per session/request; `UserInputForm.jsx` for questions.
- `taskgpt_UI_codebase_reference`: only its security ESLint config (`eslint.config.mjs`) and its job-progress idea.
- Not taken: TaskGPT as a base (very large components, Redux boilerplate, weak sanitizing, no tests); ibwo's gaps
  (no TypeScript, no tests, little accessibility, naive tables, no syntax highlighting).

**Stack**: React 19 + Vite + **TypeScript**, Zustand, TanStack Query (REST) + SSE stream, accessible primitives
(Radix/shadcn + Tailwind), TanStack Table for previews, a code viewer with diff (Monaco read-only/diff), Vitest +
Testing Library + Playwright, security ESLint. WCAG AA, keyboard-usable, light/dark.

**New UI events** (added to the ibwo contract): `card` (kind contract | model | receipt, version, hash), `card_update`
(preview rows/checks arrive), `request_status` (state machine), `error`.

**Screens (data product domain)**
1. **My requests** — list with status chips (Draft · Contract review · Model review · Building in DEV · PR open ·
   Merged · Deployed · Declined), owner, product, last change.
2. **Request workspace** — left: **step tracker** matching her diagram (Data source → Inputs → Outputs → Contract →
   dbt model → DEV → PR); centre: chat with cards; right: context panel — Unity Catalog picker (catalog → schema →
   table → columns, types, PII badges) in step 1, then the contract / model files.
3. **Cards** — Contract card (summary with inline quick-edit fields, checks, ODCS/ODPS tabs, version badge + diff vs
   the previous version, Approve / Edit / Decline with a reason dialog); Model card ("Running preview…" then the rows
   table with PII masked, checks, SQL/YAML tabs); Receipt (DEV table link, PR link, timeline).
4. **Data products** — what's merged on main: version, owner, contract, link to Catalog Explorer.
5. **KPI library** — entries, edit form, validation feedback, Save → PR.
6. **Request history** — audit timeline: who approved which version (hash) when, declines with reasons.
- Agent internals (tool rows, skills) hidden for business users; a "details" toggle shows them for engineers.

## Human in the loop (both review steps)

- **Cards** show the artifact, its checks, and three actions: **Approve · Edit · Decline**. Quick-edit fields (name, owner,
  filter, columns) and chat edits regenerate a new **version** of the card; every version is re-validated.
- **The single door** (from money movement `harness_v2/tools.py` `send_to_bank`, v4 `tools.tapped`): an action tool acts
  only if the user's message is exactly the card's button, the card was the last thing shown, and the card's
  `version_hash` matches. Each approval is recorded against that hash; a repeat tap returns the first result.
- **The AI can't claim an action**: status text on cards comes from the engine; a tap forces the card's tool (v4
  `agent.tap_calls_its_tool`).
- **Iteration cap**: 3 edits per stage, then "start over" or "hand off" (from the HSE reference runbook).
- **Decline** asks for a reason; it's recorded in the audit trail.

## Request state machine (Lakebase; every change is a guarded update on state + version)

```
DRAFT → CONTRACT_REVIEW ⇄ (edit, ≤3) → MODEL_GENERATING → PREVIEW_RUNNING → MODEL_REVIEW ⇄ (edit, ≤3)
MODEL_REVIEW → approve → PRECHECK → BRANCH_PUSHED → DEV_BUILD_RUNNING → DEV_BUILT → PR_OPEN → MERGED → PROD_DEPLOYED
side exits: DECLINED · CAP_REACHED/HANDED_OFF · PREVIEW_FAILED · DEV_BUILD_FAILED · PR_FAILED · PR_CLOSED ·
            PROD_DEPLOY_FAILED · ABANDONED (idle 14 days)
```

- **Restart-safe**: a reconciler resumes any `*_RUNNING`/`*_RAISING` request by its saved statement, job-run or PR id.
- **Concurrency**: one active claim per product (`product_claims`); a product already on `main` switches to change mode;
  an open PR or a moved `main` is caught at PRECHECK and sent back to MODEL_REVIEW with a fresh merge plan.

## Query-only preview (step 3)

1. Build the product's dbt project from `main` + its files (v4 `project.scaffold`); per-source aggregates are ephemeral,
   so the compiled SQL only reads existing tables.
2. `dbt compile --select gld_x` → compiled SQL.
3. `DESCRIBE QUERY` (as the user) → columns and types vs the contract; no data scanned.
4. Rows: `WITH m AS (<compiled>) SELECT * FROM m ORDER BY <grain> LIMIT 100`, as the user (UC masks apply; PII masked).
5. Checks generated from the contract, **one scan**: nulls in required columns, grain uniqueness, row count > 0,
   ranges, ratio rules (null when the denominator is null/0; value = numerator×k/denominator).
- Limits: aggregations still scan the full source (large tables get a time-window preview + cost estimate); target
  constraints, grants, incremental logic and full-scale performance are only proven in the dev build and PR CI.

**Ratio KPI template**: aggregate each source to the grain → full outer join on the grain keys → `CASE WHEN den IS NULL
OR den = 0 THEN NULL ELSE num*k/den END`; numerator and denominator kept as columns. Constants (200,000; 1,000,000) are
fixed in the library and change only with a human.

## Identities

| Identity | Can | Cannot |
|---|---|---|
| User (on-behalf-of) | Browse UC, read metadata, run preview SELECTs | Write anything |
| App service principal | Read DEV sources, build DEV gold, tag PII in DEV, start the dev job, use Lakebase | Touch PROD, merge |
| CI/CD service principal (GitHub OIDC) | CI schemas, PROD deploy | Be used by the app |
| GitHub App | Branches `dp/*`, open PRs, read checks | Merge — no code path; **enforced only with rulesets/branch protection (GitHub Team plan)** |

## Edge cases (handled; full list of 27 in the design notes)

Typed "yes" instead of the button · AI claims an action it didn't do · repeated questions · 429/timeouts (retry, "busy"
banner) · preview SQL error / >120 s · very large sources · missing or zero denominator · grain keys differ across
sources · naming violations · unreadable source table · PII in output · prompt injection in column comments · two users
on one product · product already on main · open PR for the product · main moved after approval · dev build fails ·
PR fails after dev build · double-clicked approve · restart mid-job · fourth edit · breaking contract change · PR closed
unmerged · prod deploy fails · dbt version drift (pin dbt-core / dbt-databricks 1.11.8 everywhere).

## Reuse from v1–v4 and money movement

- `v4/contracts.py` (ODCS/ODPS, lint, `compare` → semver), `v4/conventions.py`, `v4/github_repo.py` (branch, commit,
  PR; no merge), `v4/builder.py` (`calculation` formula guard, `filter_literal`, `inputs` join logic, PR `description`),
  `v4/project.py` (`scaffold`, `merge_plan`, `show`), `v4/unity_catalog.py`, `v4/agent.py` (LiteLlm on Model Serving,
  `tap_calls_its_tool`), `v4/skills/`.
- `conversational_money_transfer/harness_v2/`: single door + send-once (`tools.py`), per-turn facts (`agent.py`),
  code-scored evals with 3 runs per scenario (`evals/`).

## Phases (goals, not dates)

1. **Foundation** — Lakebase state machine, React shell, UC pickers as the user, single-door actions, reconciler.
2. **Contract stage** — collection (pickers + chat), contract generation, edit loop with cap, KPI library YAML (all
   six) + `render_kpi` + custom structured measures + the KPI library screen (edit → PR).
3. **Model + preview** — compile, DESCRIBE QUERY, rows, one-scan checks, rendered SQL/YAML, time-window preview.
4. **Dev + PR** — PRECHECK, branch, Jobs dbt dev build, PR, status tracking, claims.
5. **CI/CD** — PR CI, Asset Bundle PROD deploy, CODEOWNERS (after the GitHub plan upgrade).
6. **Hardening** — AI Gateway limits, cost dashboards (system tables), abandonment cleanup, pitch materials.

## Verification

- **Engine**: unit tests for every generator and check (golden SQL files per KPI template, ratio-null cases, naming,
  breaking-change bumps).
- **Agent**: ~30 scenarios (happy path per KPI, decline/edit at each stage, cap, change mode, conflicts, injection, PII,
  429 via a fake endpoint), ADK evalset + code-scored rules, **3 runs each, pass only if all 3 pass**; run in CI.
- **End to end** on the DEV workspace: one request per KPI through to an open PR and a DEV gold table; CI green; a
  merge deploying to PROD.

## Assumptions and open items

- Lakebase, Apps on-behalf-of user authorization and the Jobs dbt task are available in her DEV workspace (check first).
- A DEV catalog separate from PROD.
- GitHub Team plan (or org) for branch protection / CODEOWNERS; until then "never merges" is enforced by code only.
- Business sign-off: when a ratio's numerator is missing but its denominator exists, numerator = 0.
- Model: `databricks-gpt-oss-120b` today; production needs provisioned throughput or an approved model, chosen by the eval suite.
