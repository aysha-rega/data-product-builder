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
    uc_catalog: str = field(default_factory=lambda: os.environ.get("UC_CATALOG", "hse_dataproducts"))
    serving_endpoint: str = field(default_factory=lambda: os.environ.get("SERVING_ENDPOINT", ""))
    org_name: str = field(default_factory=lambda: os.environ.get("ORG_NAME", "GEA"))
    reconcile_every: int = field(default_factory=lambda: int(os.environ.get("RECONCILE_EVERY", "60")))   # seconds
    review_readers: str = field(default_factory=lambda: os.environ.get("REVIEW_READERS", ""))   # a group, optional
    work_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "WORK_DIR", Path(tempfile.gettempdir()) / "data_product_builder_v5")))

    @property
    def github_token(self) -> str:
        """GITHUB_TOKEN, or locally the GitHub CLI's login. Read when needed, never stored on the settings."""
        token = os.environ.get("GITHUB_TOKEN", "")
        gh = shutil.which("gh") or os.path.expanduser("~/.local/bin/gh")
        if not token and not self.on_databricks and os.path.exists(gh):
            token = subprocess.run([gh, "auth", "token"], capture_output=True, text=True).stdout.strip()
        return token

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
        os.environ.setdefault("DATABRICKS_API_BASE", f"https://{host}/serving-endpoints")

    def check(self) -> None:
        if self.platform not in ("local", "databricks"):
            raise ValueError(f"PLATFORM must be local or databricks, not {self.platform!r}.")
        if self.catalog_source not in ("sample", "databricks"):
            raise ValueError(f"CATALOG_SOURCE must be sample or databricks, not {self.catalog_source!r}.")
        if (self.catalog_source == "databricks" or self.dbt_target == "databricks") and not self.warehouse_id:
            raise ValueError("WAREHOUSE_ID is needed with Databricks: personal-data tags, previews and builds run on "
                             "a SQL warehouse.")
        if not self.database_url.startswith(("sqlite", "postgresql")):
            raise ValueError("DATABASE_URL must be postgresql+psycopg://... (Lakebase or Postgres) or sqlite://.")

    @property
    def in_memory(self) -> bool:
        return self.database_url in ("sqlite://", "sqlite:///:memory:")
