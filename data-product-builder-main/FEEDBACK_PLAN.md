# Data Product Builder v5: business feedback, rounds 1–2

## Context

The colleague's team tested v5 (`data_product_builder/v5`) with business users in mind; they will pitch it to the
C-suite. Feedback (memory `dpb-v5-feedback.md`, screenshots in `~/Desktop/scenario1/`) splits into:
- **Polish**: technical, curt language; technical step names; broken page layout and receipt; no org branding;
  confusing locked cards; thin inputs panel; KPI edit form far from its card; poor missing-table handling.
- **New capabilities**: ask for changes at the model step without editing YAML; keep old and new versions of a product
  side by side; retire/delete products via PRs; expiry and review dates in the contract; a periodic owner audit.

Decisions taken (2026-12-06):
- **Model step**: Approve · **Request changes** · Decline. A change request stays at the model step and updates the
  contract alongside.
- **Versions**: side by side, at most 2 live. The old table keeps its name; the new one is `_v2`. The old version
  retires after 90 days by default.
- **Delete**: two steps via PRs (deprecate with a notice period, then remove). PROD is dropped by CI/CD, never by the
  app.
- **Audit**: "Review every" 3/6/12 months (default 6) plus an optional "Retire on" date. Reminders in the app only.
  Nothing is deleted automatically.

Root causes found while planning:
- **"Edit and Decline disabled" (scenario 2)**: that card was version 1 or 2. Each edit adds a new card further down;
  old ones lock with "This card has been answered", which looks like a broken live card (`Cards.tsx:152`,
  `Conversation.tsx:59,102`).
- **The same request turned into a different product**: typing "only count recordable injuries" renamed it to
  `hse-recordable-injuries`, because the product id is derived from the KPI name on every edit
  (`builder.py:178-184, 370-386`). The old claim is never released and the stored `product_id` isn't updated.
- **Page scrolls below the chat**: the shell has no viewport height; the chat is `min-h-[32rem]` + `max-h-[70vh]` and
  doesn't fill its panel; `scrollIntoView` scrolls the window; the right panel has no scroll of its own (`AppShell.tsx:28`,
  `Conversation.tsx:65,73,32`, `Workspace.tsx:37`).

## Part A: polish (round 1 + round 2 items 7–10)

1. **Language pass, money movement style.** Short; polite ("Would you like…", "Please check…"); results open with
   "Done." / "Sent for review." / "Cancelled."; errors say what happened, that nothing changed, and the next step.
   - **POLICY** (`agent/agent.py`): add tone rules and a glossary for user-facing text, with no ids or jargon.
     gold/silver/dbt/DEV/PR become "data product / source data / the build / development area / review request".
   - Rewrite every fixed string in `builder.py` (`user_sees` texts, card titles, receipts, problems meant for the
     user) and the skills' example questions.
   - **KPI choices show titles, not ids**: `choose_kpi` accepts a title as well as a name (map in
     `builder.choose_kpi`), and the kpi-patterns skill says "options are KPI titles".
2. **Cards** (`components/chat/Cards.tsx`, `Conversation.tsx`):
   - **Old versions collapse** to one line: "Version 1, replaced by version 2 below" (expandable). The status line
     says what happened ("Approved", "Replaced by version 2", "Declined"), never "answered". The chat scrolls to the
     new card.
   - **Business view first**: summary rows and checks in plain words ("Each site and month appears once"). SQL, YAML,
     ids and semver go under a collapsed **Technical details** section. Badge: "Version 2 · update to 1.1.0".
   - **Receipt redesign**:
     - Title "Sent for review", with text "Done. Near-miss ratio 1.0.0 is built in the development area and sent to
       its data owners for approval."
     - Rows: Data product, Version, What's next ("Once the owners approve, it goes live automatically"), and the link
       "View the review request".
     - Branch, files and the build summary go under Technical details, with `break-all` / `min-w-0` so nothing
       overflows.
3. **Step tracker** (`lib/steps.ts`, `StepTracker.tsx`): business names, each with an (i) icon and a description on
   hover and keyboard focus. Add `@radix-ui/react-tooltip`.

   | Step | Description |
   |---|---|
   | 1 Choose the data | The source tables the measure is built from |
   | 2 Define the measure | Which KPI, its formula, and by what (site, month) |
   | 3 Describe the product | Owner, purpose, how often it refreshes, when it's reviewed |
   | 4 Agree the contract | The promise to everyone who uses it: columns, meaning, checks |
   | 5 Check the results | A preview of the real numbers and the quality checks; nothing is saved yet |
   | 6 Build and test | Built in the development area and tested |
   | 7 Send for approval | Sent to the data owners; it goes live once they approve |

   Steps 1–3 come from the request details (inputs set? KPI set? output set?), so "Describe the product" can now be
   the current step. Failed states show a warning mark on their step.
4. **Layout** (`AppShell.tsx`, `Workspace.tsx`, `Conversation.tsx`, `CatalogPicker.tsx`, `History.tsx`):
   - The shell is `h-dvh`. The sidebar and main area each scroll on their own. The workspace grid fills the rest of
     the screen (`min-h-0`). The chat panel is full height, the message log is the only scrolling part, and the input
     stays at the bottom. The right panel scrolls on its own.
   - Replace `scrollIntoView` with setting the log's `scrollTop`.
   - Check at 1280, 1512 and 1920 px, in light and dark.
   - No dedicated frontend-design skill is installed here, so I'll use the existing tokens (`index.css`) and check
     the result with Playwright screenshots.
5. **Branding**: "GEA Data Product Builder" in the sidebar and the page title, from a setting `ORG_NAME` (default
   `GEA`) exposed through `/api/me`, so another organization can change it without code.
6. **Inputs panel** (item 9):
   - "Inputs picked" comes from the request's saved inputs, not the local picker state.
   - Grouped catalog › schema › table, listing the **columns the measure uses** with description, type and a PII
     badge.
   - Backend: `builder.facts` / the request gets `inputs_detail` (columns referenced by the KPI spec's measures,
     filters and grain, joined with `catalog.describe`). The catalog already returns comments and PII
     (`catalog.py:20-26, 122-138`).
7. **KPI library edit in place** (item 10, `pages/KpiLibrary.tsx`): the pencil opens the form inside that KPI's card,
   which spans both columns while editing. It scrolls into view and focuses the first field. Close returns to the
   card.
8. **Missing table** (item 8, scenario 6):
   - When `lookup_kpi` shows `available: false`, the agent says: "The corrective-action data isn't in the catalog
     yet. If you know where it is, please share its catalog, schema and table and I'll check it. Otherwise we can
     cancel this request."
   - The question card has a text input and a **Cancel request** button.
   - A table the user names is validated by `set_inputs`. It can stand in for the library source if it has the
     columns the KPI needs (`kpi.from_library` takes a source override; `kpi.check` verifies the columns).
   - Cancel goes to a `cancel` tool, which moves to DECLINED with the reason "Source data not available" and
     releases the claim.
   - Remove "wait for table" / "choose a different KPI" from that path (`skills/kpi-patterns`, POLICY).
9. **A product keeps its identity once named** (`builder.edit`):
   - In CONTRACT_REVIEW, a custom KPI edit keeps `details.kpi.name`, so the product id and table name don't change.
   - Switching to a different library KPI is refused: "That would be a different data product. Would you like to
     start a new request for it?"
   - Test: an edit that changes the measure keeps the same product id and claim.

## Design approach: Anthropic's frontend-design skill (whole UI, done first in Part A)

- **Install** (the user runs it in Claude Code): `/plugin install frontend-design@claude-plugins-official`. Source:
  github.com/anthropics/skills, `skills/frontend-design`, Apache-2.0. It's design guidance only, with no code bundled.
  I load it with the Skill tool before any UI work.
- **The skill's process, applied to this app**:
  1. **Design brief.** Write a compact token system first: type scale, palette, spacing, radius, elevation, and
     motion rules. Ground it in the subject: GEA, an industrial/HSE data audience, C-suite readers, calm and
     trustworthy. Write it into `index.css` `@theme` and a short `frontend/DESIGN.md`.
  2. **Review against the brief.** Remove generic AI defaults the skill names: identical rounded cards everywhere;
     tracked all-caps labels like today's "CONVERSATION" and "MY REQUESTS"; monospace ids as decoration; middle-dot
     chrome.
  3. **Build** the shell, workspace, cards, step tracker, KPI library, Data products and Reviews against the tokens.
  4. **Critique.** Take Playwright screenshots at 1280/1512/1920 in light and dark, then refine: bold in one place,
     restrained everywhere else.
- **Rules from the skill that this plan adopts**:
  - Typefaces chosen deliberately, 1–2 families, line length under 80 characters.
  - Fonts bundled with the app (`@fontsource`), not loaded from a CDN, because Databricks Apps may block external
    fonts.
  - Motion only in answer to actions (card appears, expand, confirm).
  - Action names are active and consistent across the app ("Approve contract", "Request changes", "Send for
    approval").
- **GEA brand**: the logo is the official SVG from Wikimedia Commons ("GEA Logo 2022.svg", public domain), which the
  user places at `frontend/public/gea-logo.svg`. It's used in the sidebar header and as the favicon. The brand blue
  is read from the SVG's fill (not guessed) and becomes `--brand`, with contrast-checked light and dark variants.
- **Accessibility** stays WCAG AA: keyboard reachable, visible focus, contrast checked, and tooltips that work on
  focus.

## Vendor skills: dbt Labs and Databricks (accuracy, not model memory)

Both vendors publish official Agent Skills (Apache-2.0), in the same SKILL.md format ADK's `SkillToolset` reads.
- **dbt** (`dbt-labs/dbt-agent-skills`):
  - `working-with-dbt-mesh`: contracts, access, groups, **versions, deprecation**.
  - `running-dbt-commands`, `adding-dbt-unit-test`, `using-dbt-for-analytics-engineering`: tests.
  - `fetching-dbt-docs`, `troubleshooting-dbt-job-errors`.
- **Databricks** (`databricks/databricks-agent-skills`):
  - `databricks-unity-catalog`: system tables for lineage and audit, which give review usage.
  - `databricks-dabs`, `databricks-jobs`: the CD drop/archive job and the review schedule.
  - `databricks-apps`: deploying v5.
  - `databricks-lakebase`: `DATABASE_URL`.
  - `databricks-dbsql`: statement execution.

How they're used, in two layers:
1. **Building (me, Claude Code).** Load the matching vendor skill before writing each piece: versions and deprecation
   → dbt mesh; retire, drop and archive → dbt docs plus Databricks Unity Catalog and DABs; usage numbers → Databricks
   system tables. Every procedure is checked against the vendor docs for the pinned versions (dbt-core and
   dbt-databricks 1.11.8).
2. **Running (the app).** The procedure lives in **tested engine code**, not in the AI's memory: delete, versioning
   and drop manifests are deterministic, so they come out the same every time. The app's agent keeps short,
   business-facing skills of our own (retire-product, request-changes, review-product). We don't vendor the
   coding-agent skills into the app: they tell an agent to run commands and edit files, which the app's agent
   deliberately can't do (it never writes SQL or YAML).

Facts that shape the retire design (to be re-checked with the skills):
- **dbt has no delete command.** Removing a model file leaves its table in the warehouse, so a drop step is needed
  (CD job or `run-operation`).
- **dbt `deprecation_date`** on a model or version makes dbt warn anyone who still references it.
- **Unity Catalog `UNDROP TABLE`** can restore a dropped managed table for a limited window. CD still deep-clones to
  an archive schema before dropping.

Install (the user runs these in Claude Code; review first under Candescent's tool policy):
```
/plugin marketplace add dbt-labs/dbt-agent-skills
/plugin install dbt@dbt-agent-marketplace
/plugin marketplace add databricks/databricks-agent-skills
/plugin install databricks@databricks-agent-skills
/plugin install frontend-design@claude-plugins-official
```
- **Databricks plugin, compliance**: it adds 3 hooks, and the Databricks CLI (1.27.0 and later) sends the names of
  skills used to the workspace as telemetry. Set `DATABRICKS_CLI_DISABLE_TELEMETRY=1` if policy requires.

## Part B: "Request changes" at the model step

- Model card buttons: Approve model · **Request changes** · Decline. Request changes opens a box ("What would you like
  changed?") and sends `Change: <text>` through the agent, like every other input.
- **New tool `request_model_change`, in MODEL_REVIEW.**
  - **What it accepts:**
    - structured **quality rules**: `{column, rule: not_null | unique | accepted_values | between | min_rows, values?,
      min?, max?}`;
    - grain or filter changes, which go through the same KPI spec rules as before.
  - **No YAML or SQL from the AI.** Rules become ODCS `quality` entries in `engine/contract.py`; `datacontract dbt sync`
    turns them into dbt tests (check which rule types sync supports; any that don't are written into the model YAML
    by the engine).
  - **Result:** a new contract version and model card v2 (preview and checks rerun). The card shows "Also updated in
    the contract: …". This counts toward the 3-edit cap. The state stays MODEL_REVIEW (add an `EDIT` move from
    MODEL_REVIEW to MODEL_GENERATING).
- The model-review skill gives business phrasings and the rules they map to ("never negative" → `between min 0`;
  "only these sites" → `accepted_values`). Anything unsupported is said plainly, with a hand-off offered.

## Part C: lifecycle (contract dates, versions, retire, audit)

1. **Contract dates and status** (`engine/contract.py`):
   - ODCS and ODPS `status` becomes `active` in the PR (merge = live), replacing the hard-coded "draft". The retire
     flow later sets `deprecated` / `retired`.
   - New customProperties on both: `reviewEvery` (months), `reviewDate`, optional `retirementDate`.
   - The contract card gets quick fields "Review every" (3/6/12) and "Retire on". Lint and the ODPS schema must
     accept them (`lint_odcs`, `check_odps`).
2. **Versions side by side** (dbt model versions):
   - **What counts as major**: a calculation, filter, constant or grain change (`same_sql` false or `transformLogic`
     changed), or a breaking schema change from `datacontract breaking`. Everything else is minor, in place. Today a
     formula change is usually only minor (`contract.py:86-104`).
   - **Major means a new live version** (per dbt Labs' `working-with-dbt-mesh` skill, model-versions reference):
     - The model YAML gets `versions:` and `latest_version`; tables `gld_x_v1` and `gld_x_v2`.
     - `gld_x` becomes a **latest version pointer** view (on dbt 1.11, the `create_latest_version_view` post-hook
       dbt recommends; `alias` pinning is only dbt's manual fallback).
     - `latest_version` **stays on v1** for the 90-day window, so everyone reading `gld_x` keeps the old numbers;
       v2 is available as `gld_x_v2`. The owner promotes v2 (a PR moving `latest_version`) when consumers are ready.
     - v1 gets `deprecation_date` (default 90 days), so dbt warns anyone still using it.
     - There is one ODCS per major version (`gld_x.odcs.yaml`, `gld_x_v2.odcs.yaml`), and the ODPS lists one output
       port per live version.
   - **Max 2 live**: a third major change is refused until the oldest version is retired (the agent offers that).
   - **Engine work**:
     - The engine writes the `versions:` block itself, merging the columns that `datacontract dbt sync` produces into
       each version.
     - `paths()`, `own`, `merged()`, `dbt.compile` / `build` / `preview` and `changes()` become version-aware (they
       select `gld_x.v2`).
     - `conventions.check_project` allows the `_v<n>` suffix.
   - The contract card shows "New version 2.0.0, side by side with 1.x (1.x retires on <date>)".
3. **Retire, two steps via PRs**:
   - **Where it starts**: Data products page → **Retire…** on a row (or "Retire it" in a review). That opens a request
     of kind `retire` in the chat.
   - **The retire card shows** the product, its versions, usage (on Databricks from `system.access.table_lineage`:
     last read and readers in the last 90 days; on a laptop "not available"), anything in the dbt project that
     depends on it (manifest `child_map`, which blocks retiring), the retire date (default 30 days) and a reason.
     Buttons: Retire · Cancel.
   - **PR 1, deprecate**: status `deprecated`, `retirementDate` set, dbt `deprecation_date` set. The table stays.
   - **PR 2, remove**: raised by the audit on or after the date, after the owner confirms in the app.
     - It deletes the model, contract and test files (`repo.commit` with `None` already deletes) and keeps
       `data_products/<id>.odps.yaml` with status `retired` as the record.
     - It adds `retirements/<table>.yml`. After merge, CI/CD archives the PROD table (deep clone to an archive
       schema) and drops it (Phase 5 job). The app drops only its own DEV table.
     - Retiring a single old version uses the same steps for that version.
   - **New states** in `states.py` MOVES: DRAFT → RETIRE_REVIEW → PR_RAISING → PR_OPEN (reused). Request `kind`
     column: build | retire | review.
4. **Owner audit**:
   - **The daily check**: `Reconciler.audit_due()` next to `abandon_idle()`, run by a background task started in
     `main.py`'s lifespan (`RECONCILE_EVERY`, default 6 h). This also wires up the reconciler, which runs nowhere
     today.
   - **What it does**:
     - Reads `data_products/*.odps.yaml` on main.
     - Records products whose review is due within 14 days in a new `reviews` table (product, due, status, decision,
       by, at, reason).
     - Raises "Remove" PRs for deprecated products past their date, once the owner has confirmed.
   - **Reviews page and sidebar badge**: the owner opens a review, which is a chat request of kind `review`.
     - The review card shows usage, versions and dates.
     - **Keep it**: a PR that moves `reviewDate` forward by `reviewEvery` (minor version).
     - **Retire it**: starts the retire flow.
     - **Overdue**: more than 30 days past due shows red on the Data products page. Nothing is automatic beyond
       reminders.

## Order of work

1. **Part A**: polish, plus the two bugs. Smallest, and most visible for the pitch.
2. **Part B**: "Request changes".
3. **Part C**:
   1. Dates and status.
   2. Retire and audit.
   3. Versions, the largest change, since dbt versions touch the engine.

Each part ends with tests and a browser run before handing over.

## Critical files

- **Backend**:
  - `app/builder.py`: edit, choose_kpi, contract_card, model_card, deliver, receipts, description, paths, merged,
    new retire/review flows.
  - `app/engine/contract.py`: status, dates, quality rules, version-aware files.
  - `app/engine/dbt.py`: versioned select and `changes`.
  - `app/engine/kpi.py`: source override, columns used.
  - `app/engine/conventions.py`.
  - `app/states.py`, `app/db.py`, `app/store.py`: request kind, reviews table, new states.
  - `app/reconciler.py`, `app/main.py`: lifespan task.
  - `app/agent/agent.py`, `app/agent/tools.py`: new tools `request_model_change`, `cancel`, `retire_product`,
    `keep_product`; BY_STATE.
  - `app/agent/skills/*`, `app/chat.py`, `app/api.py`, `app/settings.py`: `ORG_NAME`, `RECONCILE_EVERY`.
- **Frontend**:
  - `components/chat/Cards.tsx`, `Conversation.tsx`.
  - `components/StepTracker.tsx`, `lib/steps.ts`.
  - `components/AppShell.tsx`, `pages/Workspace.tsx`, `components/CatalogPicker.tsx`.
  - `pages/KpiLibrary.tsx`, `pages/DataProducts.tsx` (Retire, review status), new `pages/Reviews.tsx`.
  - `lib/api.ts`, `index.html`.

## Verification

- **Backend unit tests** (`pytest`, fake GitHub plus the fixture dbt project; add a fixture product on main for change
  mode):
  - product id is kept on edit;
  - a library-source override with matching columns;
  - cancel;
  - a quality rule becomes a dbt test that passes and fails as expected;
  - status and dates in ODCS/ODPS pass lint and the schema;
  - a major change makes v2 with v1 aliased and deprecated, and a third major change is refused;
  - retire PR 1 and PR 2 file sets;
  - the audit sweep creates reviews, and Keep moves the date.
- **Frontend unit tests**:
  - a replaced card collapses;
  - the receipt has no overflow (long tokens);
  - step tooltips;
  - the inputs panel shows columns;
  - the KPI edit form opens in its card.
- **Browser** (`npm run e2e`, extended):
  - Request changes → model v2;
  - a missing-table cancel;
  - Retire from Data products → PR;
  - a review Keep;
  - layout screenshots at 1280/1512/1920 with no page scroll beyond the viewport;
  - the GEA brand shown.
- **Agent scenarios** (`v5_suite.py`, real model and repo): each round-1/2 scenario, 3 runs each, pass only if all 3
  pass. Business-language check: no `gld_`, `dbt`, `PR`, `silver` in user-facing text outside Technical details.

## Assumptions and open items

- Usage numbers need the app's service principal to read Databricks system tables (`system.access.table_lineage`).
  Without that, the review shows "usage not available".
- Archiving and dropping PROD tables runs in CI/CD (Phase 5), which isn't built yet. Until then, retiring removes
  files via PR and drops only the DEV table.
- Who may Keep or Retire a product: anyone signed in, for now. Restricting it to the owner group needs the team's
  group name.
- dbt model versions with `datacontract dbt sync`: the sync writes one model YAML, so the engine merges it into the
  `versions:` block. This is verified first in Part C before building on it.
