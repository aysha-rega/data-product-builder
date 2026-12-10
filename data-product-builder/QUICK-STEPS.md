# GEA Data Product Builder: quick steps

Keep this open on one side of the screen and follow it step by step.
You need: a Databricks workspace, a GitHub account, and `data-product-builder.zip` (don't unzip it).

---

## PART A: SETUP

### 1. GitHub: new repo
1. Open https://github.com/new
2. Name: `gea-data-products`
3. Select **Private**
4. Tick nothing else
5. Click **Create repository**

Your repo is now `<your-github-name>/gea-data-products`, for example `jane-doe/gea-data-products`.

### 2. GitHub: token
1. Open https://github.com/settings/personal-access-tokens/new
2. Token name: `gea-data-products`. Expiration: 30 days
3. Repository access: **Only select repositories** → `gea-data-products`
4. Repository permissions:
   - **Contents** → Read and write
   - **Pull requests** → Read and write
5. Click **Generate token** → **copy** it (it starts with `github_pat_`)

Don't email it, save it in a file, or screenshot it.

### 3. Databricks: import the zip
1. **Workspace** → **Home**
2. **⋮** (top right) → **Import**
3. Drop in `data-product-builder.zip` → **Import**

A folder `data-product-builder` appears.

### 4. Databricks: set your repo
1. Open `data-product-builder` → `app.yaml`
2. Change this line:
   ```
   value: "your-github-name/gea-data-products"
   ```
   to your repo, for example:
   ```
   value: "jane-doe/gea-data-products"
   ```
3. Change nothing else. It saves by itself.

### 5. Databricks: create the app
1. **Compute** → **Apps** → **Create app** → **Create a custom app**
2. Name: `gea-data-product-builder` → **Next**
3. **+ Add resource** → **SQL warehouse**
   - Serverless Starter Warehouse · Can use · key `sql-warehouse`
4. **+ Add resource** → **Model**
   - Qwen3.5 122B A10B · Can execute · key `model`
5. **User authorization** → **+ Add scope** → `sql`
6. Click **Create app**

Keep the keys exactly as shown: `sql-warehouse` and `model`.

### 6. Databricks: deploy
1. On the app page → **Deploy**
2. Pick the folder: Workspace → Users → your email → `data-product-builder`
3. Wait for **Running** and "App started successfully"
4. Click the app link → **Authorize**

### 7. App: Setup screen (top to bottom, one at a time)
1. **GitHub token** → paste the token → **Save token**
2. **GitHub repo** → **Add the starter project**
3. **Catalog and schemas** → **Create catalog and schemas**
4. **App access** → **Give the app access**
5. **Sample data** → **Load sample data** (1–2 minutes)
6. Every row is green → **Start building data products**

(Usage records is optional: skip it.)

---

## PART B: TEST FLOWS

Each flow: **New data product** → paste the question → **Start**.

### Flow 1A: TRIR + edit the contract
```
TRIR per division per month for the GEA safety team, to compare safety across divisions
```
1. Contract card → **Edit**
   - Owner: `GEA HSE leadership`
   - Owner review: Every 3 months
2. **Save changes** → Version 2 shows "What changed"
3. **Approve contract**
4. **Approve model**
5. Open the pull request link → GitHub → **Merge pull request** → **Confirm merge**
6. Wait about 2 minutes → the chat says "TRIR is live"

### Flow 1B: near misses + edit the contract
```
Near misses per division per month for the GEA safety team, to track reporting culture
```
1. Contract card → **Edit** → Purpose: `to compare reporting culture across divisions`
2. **Save changes** → Version 2 shows "What changed"
3. **Approve contract** → **Approve model**
4. Merge the pull request → "Near misses is live"

### Flow 2A: lost days + add a check
```
Lost days per division per month for the GEA safety team, to track injury severity
```
1. **Approve contract**
2. Results card → **Request changes** → send:
   ```
   Lost days should be between 0 and 500
   ```
3. Version 2: the new check shows with a **New** label
4. **Approve model** → merge the pull request → "Lost days is live"

### Flow 2B: LTIFR + add a check
```
LTIFR per division per month for the GEA safety team, to compare lost-time injuries across divisions
```
1. **Approve contract**
2. Results card → **Request changes** → send:
   ```
   There should be at least 50 rows
   ```
3. Version 2: the new check shows with a **New** label
4. **Approve model** → merge the pull request → "LTIFR is live"

### Flow 3: decline
```
Near-miss ratio per division per month for the GEA safety team, to track reporting culture
```
1. Contract card → **Decline**
2. Reason: `Not needed this quarter` → send
3. The chat says "Request closed"

---

## IF SOMETHING IS RED
- **App settings** red → fix what it says in `app.yaml` or the app's resources → **Deploy** again
- **GitHub token** not accepted → make a new token (step 2) and paste it again
- **Can't create the catalog** → ask your Databricks admin
- Anything else → open the app's **Logs** tab and send the last lines to your contact
