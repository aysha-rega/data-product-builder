"""Settings, from the environment (app.yaml on Databricks, the shell locally).

  PLATFORM         local | databricks
  DATABASE_URL     the app's state. Unset: in memory (lost on restart; fine for a trial). Set it to keep state:
                   Lakebase or any Postgres (postgresql+psycopg://user:pass@host/db), or a SQLite file
  CATALOG_SOURCE   sample | databricks: where the pickers read Unity Catalog from (sample locally by default)
  WAREHOUSE_ID     the SQL warehouse, for personal-data tags and (later) previews
  DEV_USER         who you are locally; on Databricks the user comes from the request (x-forwarded-email)
  FRONTEND_DIST    the built React app to serve
  GITHUB_REPO      the repo with the dbt projects (owner/name); GITHUB_TOKEN a fine-grained token for it (locally,
                   the GitHub CLI's login when unset)
  DBT_TARGET       local (DuckDB) | databricks (the SQL warehouse); UC_CATALOG the catalog dbt builds in
  BRONZE_SCHEMA, SILVER_SCHEMA, GOLD_SCHEMA   the layers' schemas in UC_CATALOG (bronze, silver, gold)
  GITHUB_SECRET    scope/key of the Databricks secret holding the GitHub token, saved from the Setup screen; by
                   default <the app's name>-github/github_token (Databricks sets DATABRICKS_APP_NAME), so each app
                   has its own; read when GITHUB_TOKEN isn't set
  GOLD_SYNC_EVERY  seconds between checks that gold matches main (builds merged products); 0 turns it off
  SERVING_ENDPOINT the Databricks model serving endpoint the agent runs on
  WORK_DIR         where the dbt projects are worked on
"""

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).parent.parent


@dataclass(frozen=True)
class Settings:
    platform: str = field(default_factory=lambda: os.environ.get("PLATFORM", "local"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite://"))
    catalog_source: str = field(default_factory=lambda: os.environ.get(
        "CATALOG_SOURCE", "databricks" if os.environ.get("PLATFORM") == "databricks" else "sample"))
    warehouse_id: str = field(default_factory=lambda: os.environ.get("WAREHOUSE_ID", ""))
    dev_user: str = field(default_factory=lambda: os.environ.get("DEV_USER", "dev@localhost"))
    frontend_dist: Path = field(default_factory=lambda: Path(os.environ.get(
        "FRONTEND_DIST", BACKEND.parent / "frontend" / "dist")))
    github_repo: str = field(default_factory=lambda: os.environ.get("GITHUB_REPO", ""))
    dbt_target: str = field(default_factory=lambda: os.environ.get(
        "DBT_TARGET", "databricks" if os.environ.get("PLATFORM") == "databricks" else "local"))
    uc_catalog: str = field(default_factory=lambda: os.environ.get("UC_CATALOG", "gea_demo"))
    bronze_schema: str = field(default_factory=lambda: os.environ.get("BRONZE_SCHEMA", "bronze"))
    silver_schema: str = field(default_factory=lambda: os.environ.get("SILVER_SCHEMA", "silver"))
    gold_schema: str = field(default_factory=lambda: os.environ.get("GOLD_SCHEMA", "gold"))
    github_secret: str = field(default_factory=lambda: os.environ.get(
        "GITHUB_SECRET", f"{os.environ.get('DATABRICKS_APP_NAME', 'data-product-builder')}-github/github_token"))
    gold_sync_every: int = field(default_factory=lambda: int(os.environ.get("GOLD_SYNC_EVERY", "120")))   # seconds
    serving_endpoint: str = field(default_factory=lambda: os.environ.get("SERVING_ENDPOINT", ""))
    org_name: str = field(default_factory=lambda: os.environ.get("ORG_NAME", "GEA"))
    reconcile_every: int = field(default_factory=lambda: int(os.environ.get("RECONCILE_EVERY", "60")))   # seconds
    review_readers: str = field(default_factory=lambda: os.environ.get("REVIEW_READERS", ""))   # a group, optional
    work_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "WORK_DIR", Path(tempfile.gettempdir()) / "data_product_builder_v5")))

    @property
    def github_token(self) -> str:
        """GITHUB_TOKEN; on Databricks, else the Databricks secret the Setup screen saves it in; locally, else the
        GitHub CLI's login. Read when needed, never stored on the settings, so a newly saved token works at once."""
        token = os.environ.get("GITHUB_TOKEN", "")
        if not token and self.on_databricks:
            token = self.secret_token()
        gh = shutil.which("gh") or os.path.expanduser("~/.local/bin/gh")
        if not token and not self.on_databricks and os.path.exists(gh):
            token = subprocess.run([gh, "auth", "token"], capture_output=True, text=True).stdout.strip()
        return token

    def secret_token(self) -> str:
        """The token in the Databricks secret GITHUB_SECRET (scope/key), read as the app; "" when there's none yet."""
        import base64
        from databricks.sdk import WorkspaceClient
        scope, _, key = self.github_secret.partition("/")
        try:
            return base64.b64decode(WorkspaceClient().secrets.get_secret(scope=scope, key=key).value).decode()
        except Exception:   # noqa: BLE001, not saved yet (or no access): the Setup screen says which
            return ""

    @property
    def on_databricks(self) -> bool:
        return self.platform == "databricks"

    def connect_databricks(self) -> None:
        """On Databricks: what dbt-databricks (profiles.yml) and LiteLLM read, from what the App sets
        (DATABRICKS_HOST, and the app's own client id and secret, which both sign in with)."""
        if self.platform != "databricks":
            return
        host = re.sub(r"^https?://", "", os.environ.get("DATABRICKS_HOST", "")).rstrip("/")
        os.environ["DBT_DATABRICKS_HOST"] = host
        os.environ["DBT_DATABRICKS_HTTP_PATH"] = f"/sql/1.0/warehouses/{self.warehouse_id}"
        os.environ["UC_CATALOG"] = self.uc_catalog
        os.environ.setdefault("DATABRICKS_API_BASE", f"https://{host}{self.model_path}")

    EXAMPLE_REPO = "your-github-name/gea-data-products"   # what app.yaml ships with, until it's changed

    def problems(self) -> list[str]:
        """What's wrong with the settings, in plain words for the Setup screen (app.yaml on Databricks)."""
        found = []
        if self.platform not in ("local", "databricks"):
            found.append(f"PLATFORM must be local or databricks, not {self.platform!r}.")
        if self.catalog_source not in ("sample", "databricks"):
            found.append(f"CATALOG_SOURCE must be sample or databricks, not {self.catalog_source!r}.")
        names = {"UC_CATALOG": self.uc_catalog, "BRONZE_SCHEMA": self.bronze_schema,
                 "SILVER_SCHEMA": self.silver_schema, "GOLD_SCHEMA": self.gold_schema}
        for name, value in names.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,99}", value):
                found.append(f"{name} must be a lowercase name (letters, digits and _), not {value!r}.")
        if (self.catalog_source == "databricks" or self.dbt_target == "databricks") and not self.warehouse_id:
            found.append("No SQL warehouse is attached: add it to the app as a resource named sql-warehouse.")
        if not self.database_url.startswith(("sqlite", "postgresql")):
            found.append("DATABASE_URL must be postgresql+psycopg://... (Lakebase or Postgres) or sqlite://.")
        if self.on_databricks:
            if not self.github_repo or self.github_repo == self.EXAMPLE_REPO:
                found.append("GITHUB_REPO still has the example value: set it to your repo, as owner/name.")
            elif not re.fullmatch(r"[\w.-]+/[\w.-]+", self.github_repo):
                found.append(f"GITHUB_REPO must look like owner/name, not {self.github_repo!r}.")
            if not self.serving_endpoint:
                found.append("No AI model is attached: add it to the app as a resource named serving-endpoint.")
        return found

    @property
    def model_path(self) -> str:
        """Where the AI model is called: a Unity Catalog model service (system.ai.<name>: what the Apps screen's
        "Model" resource gives) through the AI Gateway; a Model Serving endpoint (a plain name) through
        /serving-endpoints. Both answer the same OpenAI-style chat requests (vendored skill databricks-apps-python,
        examples/llm_config.py)."""
        return "/ai-gateway/mlflow/v1" if "." in self.serving_endpoint else "/serving-endpoints"

    def check(self) -> None:
        """On a laptop, wrong settings stop the app at once. On Databricks the app still starts, so the Setup screen
        can say what to change (and nothing that reads or writes data runs until it's right: main.py)."""
        found = self.problems()
        if found and not self.on_databricks:
            raise ValueError(" ".join(found))

    @property
    def in_memory(self) -> bool:
        return self.database_url in ("sqlite://", "sqlite:///:memory:")
