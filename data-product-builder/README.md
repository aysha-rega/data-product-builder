# GEA Data Product Builder: setup and demo guide

The Data Product Builder is an app in your Databricks workspace. You describe a business measure in plain words, for
example "TRIR per division per month for the GEA safety team". The assistant turns it into a **data product**: the
calculation, a data contract and quality checks, with a preview of the real numbers. Each data product goes to its
**data product owner** for approval as a GitHub pull request. Once they approve it (merge), the app publishes it into
your **gold** tables in Databricks.

Everything is done in your web browser, and nothing needs installing. Part A (setup) takes about 30 minutes; Part B
(the demo flows) about 30 minutes more.

**What you need**
- **A Databricks workspace** where you can create apps (left bar: **Compute → Apps**).
- **A GitHub account.**
- **The file `data-product-builder.zip`** (this guide came with it). Don't unzip it: you'll upload it as it is.

---

# Part A: setup

## A1. GitHub: an empty repo

1. Open https://github.com/new
2. **Repository name:** `gea-data-products`
3. Choose **Private**.
4. Leave everything else off (no README, no .gitignore, no licence).
5. Click **Create repository**. You'll see a mostly empty page that starts with "Quick setup": that's right.

Note your repo's full name: **your GitHub user name / gea-data-products** (for example `jane-doe/gea-data-products`).

## A2. GitHub: a token for that repo

1. Open https://github.com/settings/personal-access-tokens/new
2. **Token name:** `gea-data-products`. **Expiration:** 30 days.
3. **Repository access:** **Only select repositories**, then pick **gea-data-products**.
4. **Permissions → Repository permissions** (click **Add permissions** if you see it):
   - **Contents:** Read and write
   - **Pull requests:** Read and write
5. Click **Generate token**, and **copy** it (it starts with `github_pat_`). GitHub shows it only once.

Keep it private. Paste it only into the app in step A7. Don't put it in an email or a file, and don't take a
screenshot of it. If it's ever shared by mistake, delete it on that GitHub page and make a new one.

## A3. Databricks: upload the app

1. In Databricks, click **Workspace** (left bar), then **Home** (your own folder).
2. Click the **⋮** (three dots, top right), then **Import**.
3. Drag in `data-product-builder.zip` (or browse to it), then click **Import**.
4. A folder **data-product-builder** appears in your Home folder.

## A4. Databricks: one setting

1. Open the folder **data-product-builder**, then the file **app.yaml**.
2. Find these lines near the top:
   ```
   # CHANGE: your GitHub repo for the data products, as owner/name ...
   - name: GITHUB_REPO
     value: "your-github-name/gea-data-products"
   ```
3. Replace `your-github-name/gea-data-products` with your repo from step A1, keeping the quotes. For example:
   ```
     value: "jane-doe/gea-data-products"
   ```
4. Leave everything else as it is. The catalog **gea_demo** is created for you in step A7. To use another catalog,
   change the `UC_CATALOG` value just below.
5. It saves by itself ("Last edit was now" at the top).

## A5. Databricks: create the app

1. Left bar: **Compute**, then the **Apps** tab, then **Create app**.
2. Choose **Create a custom app**.
3. **App name:** `gea-data-product-builder`. Click **Next**.
4. **App resources → + Add resource → SQL warehouse:**
   - pick **Serverless Starter Warehouse** (or your SQL warehouse);
   - permission **Can use**;
   - resource key **`sql-warehouse`** (already filled in: keep it).
5. **+ Add resource → Model:**
   - pick **Qwen3.5 122B A10B** (or another chat model);
   - permission **Can execute**;
   - resource key **`model`** (already filled in: keep it).
   - If your list shows **Serving endpoint** instead of Model, choose it, permission **Can query**, and type **`model`**
     as the resource key.
6. **User authorization → + Add scope →** choose **sql**. This lets the app read data as the person using it.
7. Leave **App telemetry** empty. Scroll down and click **Create app**.

If you see "has reached the maximum limit of apps": delete an app you no longer need (**Compute → Apps**), or ask
your admin.

## A6. Databricks: deploy

1. On the app's page, click **Deploy** (top right).
2. Choose the folder **Workspace → Users → your email → data-product-builder**, and confirm.
3. Wait until **App status** says **Running** and the deployment history ends with "App started successfully" (a few
   minutes the first time).
4. Click the app's link next to **Running**.
5. Databricks asks for permission for the app to act on your behalf: click **Authorize**.

## A7. The app's Setup screen

The app opens on **Setup**: a checklist of what it needs. Work down it, one button at a time, waiting for each row to
turn green:

| Row | What to do |
|---|---|
| **App settings** | Should be green. If it's red, it lists exactly what to change in `app.yaml` or in the app's resources. Fix it, then **Deploy** again (step A6). |
| **Compute (SQL warehouse)** and **AI model** | Should be green. |
| **GitHub token** | Paste the token from step A2 and click **Save token**. |
| **GitHub repo** | Click **Add the starter project**. This puts the GEA dbt project and KPI library into your repo. |
| **Catalog and schemas** | Click **Create catalog and schemas**. |
| **App access** | Click **Give the app access**. |
| **Sample data** | Click **Load sample data** (a minute or two). This loads about 8,000 rows of GEA safety data. |
| **Usage records (optional)** | You can skip it. It needs a metastore admin, and the row shows the SQL to send them. |

When every row is green, click **Start building data products**. Setup is done.

---

# Part B: the demo flows

Each flow starts with **New data product** (top left). Paste the question into the box and click **Start**. The
assistant answers in a few seconds; the cards show the details.

## Flow 1A: build a data product and change its contract (TRIR)

```
TRIR per division per month for the GEA safety team, to compare safety across divisions
```

1. The **contract card (Version 1)** appears: what it means, how it's calculated, the owner and the review schedule.
2. Click **Edit**, and set:
   - **Owner:** `GEA HSE leadership`
   - **Owner review:** Every 3 months
3. Click **Save changes**. **Version 2** appears with a box **What changed in version 2**:
   - "Owner: GEA safety team → GEA HSE leadership"
   - "Owner review (months): 6 → 3"
4. Click **Approve contract**. The **results card** shows real numbers and its quality checks, all green.
5. Click **Approve model**. The chat says it's sent to the data product owner, with a link to the pull request.
6. Open that link in GitHub and click **Merge pull request**, then **Confirm merge**. You're acting as the data product
   owner here.
7. Back in the app, within about 2 minutes, the chat says **"TRIR is live"**, with its quality checks passed.

## Flow 1B: another data product, with a contract change (near misses)

```
Near misses per division per month for the GEA safety team, to track reporting culture
```

1. On the contract card, click **Edit**, and set **Purpose** to `to compare reporting culture across divisions`.
2. Click **Save changes**. **Version 2** shows **What changed**: the purpose, from the old wording to the new.
3. Click **Approve contract**, then **Approve model**.
4. Merge the pull request in GitHub. The chat then says **"Near misses is live"**.

## Flow 2A: change a quality check (lost days)

```
Lost days per division per month for the GEA safety team, to track injury severity
```

1. Click **Approve contract**.
2. On the **results card (Version 1)**, click **Request changes**, type this and send it:
   ```
   Lost days should be between 0 and 500
   ```
3. **Version 2** appears with **What changed in version 2**: "Added check: Lost days is between 0 and 500". In the
   **Checks** list, that check has a **New** label and a green tick. Under **Technical details → the .odcs.yaml
   file**, the contract shows the new rule.
4. Click **Approve model**, merge the pull request in GitHub, and wait for **"Lost days is live"**.

## Flow 2B: change a quality check (LTIFR)

```
LTIFR per division per month for the GEA safety team, to compare lost-time injuries across divisions
```

1. Click **Approve contract**.
2. On the results card, click **Request changes**, and send:
   ```
   There should be at least 50 rows
   ```
3. **Version 2** shows "Added check: …at least 50 rows", with a **New** label and a green tick.
4. Click **Approve model**, merge the pull request, and wait for **"LTIFR is live"**.

## Flow 3: decline a request

```
Near-miss ratio per division per month for the GEA safety team, to track reporting culture
```

1. When the contract card appears, click **Decline**.
2. Type a reason, for example `Not needed this quarter`, and send it.
3. The chat says **"Request closed"**: nothing was built, and the reason is recorded.

## After the flows

- **Data products** (left bar) lists each published product: "Live in gold · N of N checks passed".
- In **Databricks → Catalog → gea_demo → gold**, the tables are there (for example `gld_gea_trir`).
- Each product has **Review** (the owner's periodic review) and **Retire…** (a two-step retirement with a 30-day
  retention period).

---

# If something goes wrong

| You see | What to do |
|---|---|
| Setup: **App settings** is red | It lists what to change. Fix `app.yaml` (step A4) or the app's resources (**Compute → Apps → your app → Edit**), then **Deploy** again. |
| Setup: "GitHub didn't accept it" | The token is wrong or expired. Make a new one (step A2) and paste it again. |
| Setup: "it can't see that repo" | Check the repo name in `app.yaml`, and that the token's repository access includes that repo. |
| Setup: "You can't create the catalog" | Ask your Databricks admin to create it, or put an existing catalog you can use in `app.yaml` (`UC_CATALOG`), then **Deploy** again. |
| The deploy failed | Open the app's **Logs** tab and send the last lines to your Databricks contact. |
| The assistant doesn't answer | Open **Setup**: the **AI model** row says what's wrong. |
| "This request is finished" in the message box | That request is complete. Click **New data product** for the next one. |

**Letting others in:** on the app's page, click **Share** and give colleagues **Can use**. To let them query the
published tables directly, open **Catalog → gea_demo → gold → Permissions → Grant**, with `USE SCHEMA` and `SELECT`.

**Changing a setting later:** edit `app.yaml` in the app's folder, then **Deploy** again.
