"""The Setup screen: what the app needs in this workspace, checked one step at a time, and fixed with a button.

  GET  /api/setup              every step: ok | todo | waiting | optional, in plain words, and its fix if it has one
  POST /api/setup/{step}       runs that step's fix ({"value": ...} for the GitHub token); long fixes run in the
                               background and the steps say "running" until they're done

Steps, in order:
  warehouse   the SQL warehouse answers, for the app and for you
  model       the AI model answers
  token       the GitHub token is saved (in the Databricks secret GITHUB_SECRET, in a scope the app makes and owns,
              never in a file) and works
  repo        the GitHub repo has the dbt project; fix: add the starter project (starter/)
  schemas     the catalog and its bronze, silver and gold schemas exist; fix: create them, as you
  access      the app can read silver and build in gold; fix: grant it, as you (you own the schemas)
  sample      the GEA sample tables are in bronze and silver; fix: load them, as you
  usage       (optional) the app can read who uses each table: an admin runs the SQL shown

Fixes that create or grant run as the signed-in user (their token, "sql" scope), so Unity Catalog checks their rights.
The token fix runs as the app: it writes its own secret, in its own scope, nothing else.
"""

import csv
import logging
import re
import threading
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import warehouse
from .catalog import user_client
from .engine import repo
from .settings import Settings

log = logging.getLogger(__name__)
STARTER = Path(__file__).parent / "starter"
PROJECT = STARTER / "dbt_gea"
BATCH = 500   # rows per INSERT when loading the sample
TOKEN = re.compile(r"[A-Za-z0-9_]{20,255}")


class Fix(BaseModel):
    value: str | None = Field(default=None, max_length=300)


def quoted(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


class Setup:
    def __init__(self, settings: Settings):
        self.s = settings
        self.running: dict[str, str] = {}    # step → what it's doing, while a fix runs
        self.last: dict[str, str] = {}       # step → what the last fix said, if it failed
        self.lock = threading.Lock()

    # --- where things are ----------------------------------------------------------------------------------------

    @property
    def catalog(self) -> str:
        return f"`{self.s.uc_catalog}`"

    def schema(self, layer: str) -> str:
        return f"{self.catalog}.{getattr(self.s, f'{layer}_schema')}"

    @staticmethod
    def app_id() -> str:
        """The app's own identity in Unity Catalog grants: its service principal's application id."""
        import os
        return os.environ.get("DATABRICKS_CLIENT_ID", "")

    def sql(self, token: str | None, statement: str, what: str, seconds: int = 120) -> list:
        return warehouse.run(user_client(token), self.s.warehouse_id, statement, seconds=seconds, what=what)[1]

    # --- the checks ----------------------------------------------------------------------------------------------

    def steps(self, token: str | None, email: str | None = None) -> dict:
        email = email if email and re.fullmatch(r"[\w.+-]+@[\w.-]+", email) else None   # only a plain address
        found, blocked = [], []   # once a step isn't ok, the ones that need it wait
        titles = {step: title for step, title, *_ in self.CHECKS}
        for step, title, check, needs in self.CHECKS:
            if step in self.running:
                found.append({"step": step, "title": title, "state": "running", "detail": self.running[step]})
                blocked.append(step)
                continue
            first = next((need for need in needs if need in blocked), None)
            if first:
                found.append({"step": step, "title": title, "state": "waiting",
                              "detail": f"Waiting for “{titles[first]}”."})
                blocked.append(step)
                continue
            try:
                result = check(self, token, email) if check.__name__ == "check_access" else check(self, token)
            except Exception as error:   # noqa: BLE001, a check never breaks the page: it says what went wrong
                result = {"state": "todo", "detail": f"Couldn't check this: {error}"}
            if step in self.last and result["state"] != "ok":
                result["detail"] = f"{self.last[step]} {result['detail']}"
            found.append({"step": step, "title": title} | result)
            if result["state"] == "todo":
                blocked.append(step)
        required = [s for s in found if s["step"] != "usage"]
        return {"ready": all(s["state"] == "ok" for s in required), "steps": found,
                "where": {"catalog": self.s.uc_catalog, "schemas": [self.s.bronze_schema, self.s.silver_schema,
                                                                   self.s.gold_schema], "repo": self.s.github_repo}}

    def check_settings(self, token):
        found = self.s.problems()
        if found:
            return {"state": "todo", "detail": "Please correct the app's settings:", "items": found,
                    "howto": "In Databricks, open Compute → Apps → this app → Edit to attach the SQL warehouse and the "
                             "AI model, or open the app's folder in Workspace and edit app.yaml. Then deploy the app "
                             "again (Compute → Apps → this app → Deploy)."}
        return {"state": "ok", "detail": f"Catalog {self.s.uc_catalog}, GitHub repo {self.s.github_repo}."}

    def check_warehouse(self, token):
        if not self.s.on_databricks:
            return {"state": "ok", "detail": "On a laptop, the sample catalog and DuckDB are used."}
        from databricks.sdk import WorkspaceClient
        warehouse.run(WorkspaceClient(), self.s.warehouse_id, "select 1", seconds=60, what="The app's query")
        self.sql(token, "select 1", "Your query", 60)
        return {"state": "ok", "detail": "The SQL warehouse answers, for the app and for you."}

    def check_model(self, token):
        if not self.s.serving_endpoint:
            return {"state": "ok" if not self.s.on_databricks else "todo",
                    "detail": "No AI model is attached: add it to the app as a resource named "
                              "serving-endpoint."}
        from databricks.sdk import WorkspaceClient
        try:
            body = {"messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 200}
            if self.s.model_path == "/serving-endpoints":
                WorkspaceClient().api_client.do("POST", f"/serving-endpoints/{self.s.serving_endpoint}/invocations",
                                                body=body)
            else:
                WorkspaceClient().api_client.do("POST", f"{self.s.model_path}/chat/completions",
                                                body=body | {"model": self.s.serving_endpoint})
        except Exception as error:   # noqa: BLE001
            return {"state": "todo", "detail": f"The AI model {self.s.serving_endpoint} didn't answer ({error}). "
                    "In Databricks, open Serving and check it's listed and ready; if not, attach another chat model "
                    "to the app (Compute → Apps → this app → Edit → serving-endpoint) and deploy again."}
        return {"state": "ok", "detail": f"The AI model {self.s.serving_endpoint} answers."}

    def check_token(self, token):
        if not self.s.github_repo:
            return {"state": "todo", "detail": "No GitHub repo is set: put it in app.yaml (GITHUB_REPO) and "
                                               "deploy again."}
        if not repo.token():
            return {"state": "todo", "detail": "Paste a GitHub token for the repo. It's saved in a Databricks "
                    "secret, never shown again.", "fix": {"label": "Save token", "input": "token"}}
        try:
            repo.state()
        except RuntimeError as error:
            return {"state": "todo", "detail": f"The saved token doesn't work with {self.s.github_repo}: "
                    f"{self.github_says(error)} Paste a new one.", "fix": {"label": "Save token", "input": "token"}}
        return {"state": "ok", "detail": f"The token works with {self.s.github_repo}."}

    def check_repo(self, token):
        if repo.state() == "empty" or not repo.projects():
            return {"state": "todo", "detail": f"{self.s.github_repo} has no dbt project yet. Add the starter project "
                    "(the GEA sample's dbt project and KPI library).",
                    "fix": {"label": "Add the starter project"}}
        return {"state": "ok", "detail": f"{self.s.github_repo} has the dbt project: {', '.join(repo.projects())}."}

    def check_schemas(self, token):
        if not self.s.on_databricks:
            return {"state": "ok", "detail": "Not needed on a laptop."}
        try:
            have = {row[0] for row in self.sql(token, f"show schemas in {self.catalog}", "Listing schemas")}
        except warehouse.QueryFailed:
            return {"state": "todo", "detail": f"The catalog {self.s.uc_catalog} doesn't exist yet, or you can't see "
                    "it.", "fix": {"label": "Create catalog and schemas"}}
        missing = [s for s in (self.s.bronze_schema, self.s.silver_schema, self.s.gold_schema) if s not in have]
        if missing:
            return {"state": "todo", "detail": f"{self.s.uc_catalog} has no {', '.join(missing)} schema yet.",
                    "fix": {"label": "Create catalog and schemas"}}
        return {"state": "ok", "detail": f"{self.s.uc_catalog} has its {self.s.bronze_schema}, {self.s.silver_schema} "
                                         f"and {self.s.gold_schema} schemas."}

    NEEDED = {"catalog": {"USE CATALOG", "CREATE SCHEMA"}, "bronze": {"USE SCHEMA", "SELECT"},
              "silver": {"USE SCHEMA", "SELECT"}, "gold": {"USE SCHEMA", "SELECT", "CREATE TABLE", "MODIFY",
                                                           "APPLY TAG"}}

    def check_access(self, token, email=None):
        if not self.s.on_databricks:
            return {"state": "ok", "detail": "Not needed on a laptop."}
        me = self.app_id()
        missing = []
        for place, wanted in self.NEEDED.items():
            target = f"catalog {self.catalog}" if place == "catalog" else f"schema {self.schema(place)}"
            rows = self.sql(token, f"show grants on {target}", "Reading access")
            have = {row[1].upper().replace("_", " ") for row in rows if row[0] == me}
            if not ({"ALL PRIVILEGES"} & have or wanted <= have):
                missing.append(place)
        if email:   # the app owns the gold tables it builds: the person setting it up gets read access to them
            rows = self.sql(token, f"show grants on schema {self.schema('gold')}", "Reading access")
            have = {row[1].upper().replace("_", " ") for row in rows if row[0] == email}
            if not ({"ALL PRIVILEGES"} & have or {"USE SCHEMA", "SELECT"} <= have):
                missing.append("your read access to the data products")
        if missing:
            return {"state": "todo", "detail": f"Not set up yet: {', '.join(missing)}.",
                    "fix": {"label": "Give the app access"}}
        return {"state": "ok", "detail": "The app can read the source data and build data products, and you can read "
                                         "the data products it builds."}

    def check_sample(self, token):
        if not self.s.on_databricks:
            return {"state": "ok", "detail": "On a laptop, the sample is built into DuckDB from the starter project."}
        counts = []
        for layer, names in (("bronze", self.bronze_tables()), ("silver", self.silver_models())):
            for name in names:
                try:
                    counts.append(int(self.sql(token, f"select count(*) from {self.schema(layer)}.{name}",
                                               "Counting")[0][0]))
                except warehouse.QueryFailed:
                    return {"state": "todo", "detail": "The GEA sample tables aren't loaded yet.",
                            "fix": {"label": "Load sample data"}}
        return {"state": "ok", "detail": f"The GEA sample is loaded: {sum(counts[:len(self.bronze_tables())]):,} rows "
                                         "in bronze, with its silver layer."}

    def check_usage(self, token):
        if not self.s.on_databricks:
            return {"state": "optional", "detail": "Only on Databricks."}
        from databricks.sdk import WorkspaceClient
        try:
            warehouse.run(WorkspaceClient(), self.s.warehouse_id, "select 1 from system.access.table_lineage limit 1",
                          seconds=60, what="Reading usage")
            return {"state": "ok", "detail": "The app can see who uses each data product."}
        except warehouse.QueryFailed:
            me = self.app_id() or "<the app's application id>"
            return {"state": "optional", "detail": "Optional: lets the owner review show who uses a data product. A "
                    "metastore admin runs this in the SQL editor:",
                    "sql": f"GRANT USE CATALOG ON CATALOG system TO `{me}`;\n"
                           f"GRANT USE SCHEMA, SELECT ON SCHEMA system.access TO `{me}`;"}

    CHECKS = [("settings", "App settings", check_settings, ()),
              ("warehouse", "Compute (SQL warehouse)", check_warehouse, ("settings",)),
              ("model", "AI model", check_model, ("settings",)),
              ("token", "GitHub token", check_token, ("settings",)),
              ("repo", "GitHub repo", check_repo, ("token",)),
              ("schemas", "Catalog and schemas", check_schemas, ("warehouse",)),
              ("access", "App access", check_access, ("warehouse", "schemas")),
              ("sample", "Sample data", check_sample, ("warehouse", "schemas")),
              ("usage", "Usage records (optional)", check_usage, ("warehouse",))]

    @staticmethod
    def github_says(error: Exception) -> str:
        text = str(error)
        if " 401 " in text:
            return "GitHub didn't accept it (wrong or expired token)."
        if " 404 " in text or " 403 " in text:
            return "it can't see that repo (check GITHUB_REPO in app.yaml and the token's repository access)."
        return text

    # --- the fixes -----------------------------------------------------------------------------------------------

    def fix(self, step: str, token: str | None, value: str | None, email: str | None = None) -> dict:
        email = email if email and re.fullmatch(r"[\w.+-]+@[\w.-]+", email) else None   # only a plain address
        if step == "token":
            return self.save_token(value)
        work = {"repo": self.add_starter, "schemas": self.create_schemas, "access": self.grant_access,
                "sample": self.load_sample}.get(step)
        if not work:
            raise HTTPException(404, "That step has nothing to fix.")
        with self.lock:
            if step in self.running:
                return {"started": False}
            self.running[step] = "Working on it…"
        self.last.pop(step, None)

        def run():
            try:
                work(token, step, email) if step == "access" else work(token, step)
            except Exception as error:   # noqa: BLE001, said on the page; nothing half-done is hidden
                log.warning("Setup step %s failed: %s", step, error)
                self.last[step] = f"The last try failed: {error}"
            finally:
                self.running.pop(step, None)
        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def save_token(self, value: str | None) -> dict:
        value = (value or "").strip()
        if not TOKEN.fullmatch(value):
            raise HTTPException(422, "That doesn't look like a GitHub token. Copy it again from GitHub.")
        try:
            repo.state(with_token=value)
        except RuntimeError as error:
            raise HTTPException(422, f"Not saved: {self.github_says(error)}") from None
        from databricks.sdk import WorkspaceClient
        from databricks.sdk.errors import NotFound, ResourceDoesNotExist
        scope, _, key = self.s.github_secret.partition("/")
        secrets = WorkspaceClient().secrets
        try:
            try:
                secrets.put_secret(scope=scope, key=key, string_value=value)
            except (NotFound, ResourceDoesNotExist):   # the first time: the app makes its own scope, which only it
                secrets.create_scope(scope=scope)       # (and workspace admins) can read
                secrets.put_secret(scope=scope, key=key, string_value=value)
        except Exception as error:   # noqa: BLE001
            raise HTTPException(502, f"The token works, but saving it in the secret {self.s.github_secret} failed: "
                                     f"{type(error).__name__}. Save it from a terminal instead: databricks secrets "
                                     f"put-secret {scope} {key}") from None
        repo.forget_token()
        return {"saved": True}

    def add_starter(self, token, step):
        files = {str(p.relative_to(STARTER)): p.read_text() for p in sorted(STARTER.rglob("*"))
                 if p.is_file() and not p.name.startswith(".") and "__pycache__" not in p.parts}
        if repo.state() == "empty":
            self.running[step] = "Creating the repo's first commit…"
            repo.first_file("README.md", files.pop("README.md"), "Starter: the Data Product Builder's dbt project")
        elif repo.projects():
            return
        self.running[step] = f"Adding {len(files)} files…"
        repo.commit("main", files, "Starter: the GEA sample dbt project and KPI library (from the Setup screen)")

    def create_schemas(self, token, step):
        try:
            self.sql(token, f"show schemas in {self.catalog}", "Looking for the catalog")
        except warehouse.QueryFailed:
            self.running[step] = f"Creating the catalog {self.s.uc_catalog}…"
            try:
                self.sql(token, f"create catalog if not exists {self.catalog}", "Creating the catalog")
            except warehouse.QueryFailed as error:
                raise RuntimeError(f"You can't create the catalog {self.s.uc_catalog} ({error}). Ask your Databricks "
                                   "admin to create it for you, or put an existing catalog you can use in "
                                   "app.yaml (UC_CATALOG) and deploy again.") from None
        for layer in ("bronze", "silver", "gold"):
            self.running[step] = f"Creating {self.schema(layer)}…"
            self.sql(token, f"create schema if not exists {self.schema(layer)}", f"Creating {layer}")

    def grant_access(self, token, step, email=None):
        me = self.app_id()
        if not me:
            raise RuntimeError("The app's identity isn't known (DATABRICKS_CLIENT_ID), so it can't be given access.")
        for place, wanted in self.NEEDED.items():
            target = f"CATALOG {self.catalog}" if place == "catalog" else f"SCHEMA {self.schema(place)}"
            self.running[step] = f"Granting {place}…"
            self.sql(token, f"grant {', '.join(sorted(wanted))} on {target} to `{me}`", f"Granting {place}")
        if email:
            self.running[step] = "Giving you read access to the data products…"
            self.sql(token, f"grant USE CATALOG on CATALOG {self.catalog} to `{email}`", "Granting you the catalog")
            self.sql(token, f"grant SELECT, USE SCHEMA on SCHEMA {self.schema('gold')} to `{email}`",
                     "Granting you the data products")

    def bronze_tables(self) -> dict[str, str]:
        sources = yaml.safe_load((PROJECT / "models/bronze/_bronze_sources.yml").read_text())["sources"][0]
        return {t["name"]: t.get("description", "") for t in sources["tables"]}

    def silver_models(self) -> dict[str, dict]:
        return {m["name"]: m for m in yaml.safe_load(
            (PROJECT / "models/silver/_silver_models.yml").read_text())["models"]}

    def load_sample(self, token, step):
        """Bronze: each CSV as a table of text columns (raw, as it arrived). Silver: the dbt project's silver SQL as
        views, with its column descriptions, personal-data columns tagged pii = true. Repeatable."""
        bronze = self.schema("bronze")
        for name, description in self.bronze_tables().items():
            with (PROJECT / "seeds" / f"{name}.csv").open(newline="") as handle:
                rows = list(csv.reader(handle))
            header, data = rows[0], rows[1:]
            columns = ", ".join(f"`{c}` string" for c in header)
            self.sql(token, f"create or replace table {bronze}.{name} ({columns}) comment {quoted(description)}",
                     f"Creating {name}")
            for start in range(0, len(data), BATCH):
                self.running[step] = f"Loading {name}: {min(start + BATCH, len(data)):,} of {len(data):,} rows…"
                values = ",\n".join("(" + ", ".join("null" if v == "" else quoted(v) for v in row) + ")"
                                    for row in data[start:start + BATCH])
                self.sql(token, f"insert into {bronze}.{name} values\n{values}", f"Loading {name}", 600)
        for column in ("created_by_id", "external_name"):
            self.sql(token, f"alter table {bronze}.brz_gea_incidents alter column {column} set tags ('pii' = 'true')",
                     "Marking personal data")
        silver = self.schema("silver")
        for name, model in self.silver_models().items():
            self.running[step] = f"Creating {name}…"
            body = (PROJECT / "models/silver" / f"{name}.sql").read_text()
            body = re.sub(r"\{\{\s*source\('bronze',\s*'(\w+)'\)\s*\}\}", rf"{bronze}.\1", body)
            body = "\n".join(line for line in body.splitlines() if not line.strip().startswith("--"))
            columns = ",\n  ".join(f"{c['name']} comment {quoted(c.get('description', ''))}" for c in model["columns"])
            self.sql(token, f"create or replace view {silver}.{name} (\n  {columns}\n) comment "
                            f"{quoted(model['description'])} as\n{body}", f"Creating {name}")
            for c in model["columns"]:
                if ((c.get("config") or {}).get("meta") or {}).get("pii"):
                    self.sql(token, f"alter view {silver}.{name} alter column {c['name']} set tags ('pii' = 'true')",
                             "Marking personal data")


def router(settings: Settings, user_dependency) -> APIRouter:
    api = APIRouter(prefix="/api/setup")
    setup = Setup(settings)

    @api.get("")
    def steps(who=Depends(user_dependency)):
        return setup.steps(who.token, who.email if settings.on_databricks else None)

    @api.post("/{step}")
    def fix(step: str, body: Fix, who=Depends(user_dependency)):
        if settings.on_databricks and not who.token and step != "token":
            raise HTTPException(403, "The app needs user authorization to do this as you.")
        return setup.fix(step, who.token, body.value, who.email if settings.on_databricks else None)

    return api
