"""Gold follows main: every data product on main is built into <catalog>.<gold schema>, with its tests, by the app.

A pull request merged by its data product owner changes main; the next pass sees that the product's files on main
differ from what its gold table was built from, and builds it again from main. What a table was built from is a
fingerprint of the product's files, kept on the table itself (table property dpb.source_hash), so nothing is lost
when the app restarts, and products merged while the app was down are built too.

  run_once()   one pass over every product on main (every GOLD_SYNC_EVERY seconds, in main.py)
  status       per product: live (built from main, checks passed), failed (the build or a check failed: the table
               keeps what dbt left), or removed (its files left main; the table stays for an admin to drop: the app
               never drops gold tables)

A build that fails isn't tried again until the product's files change, so a broken product doesn't rebuild every pass.
Only on Databricks: on a laptop there's no gold to keep in sync.
"""

import hashlib
import logging
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import warehouse
from .engine import conventions, repo

log = logging.getLogger(__name__)
PROPERTY = "dpb.source_hash"


def fingerprint(folder: Path, product: dict) -> str:
    """The product's own files on main (model, its YAML, contracts, product description, contract tests) and the
    project's macros: what its gold table is built from."""
    gold = product["gold"]
    if product["folder"] != "models/gold":   # its own folder
        files = [p for p in (folder / product["folder"]).rglob("*") if p.is_file()]
    else:                                     # the older flat layout
        files = [p for p in (folder / "models" / "gold").glob(f"{gold}*") if p.is_file()]
        files += [folder / product["odps_path"]]
    files += [p for p in (folder / "tests" / "datacontract_cli" / product["id"].replace("-", "_")).glob("*")
              if p.is_file()]
    files += [p for p in (folder / "macros").glob("*.sql")]
    digest = hashlib.sha256()
    for path in sorted(set(files)):
        digest.update(str(path.relative_to(folder)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:20]


def personal_columns(folder: Path, product: dict) -> list[str]:
    """The columns the product's contracts mark as personal data (tags: [pii])."""
    base = folder / product["folder"]
    found = []
    for path in sorted(base.glob(f"{product['gold']}*.odcs.yaml")):
        for schema in yaml.safe_load(path.read_text()).get("schema", []):
            found += [p["name"] for p in schema.get("properties", []) if "pii" in (p.get("tags") or [])]
    return sorted(set(found))


class GoldSync:
    def __init__(self, builder):
        self.b = builder
        self.status: dict[str, dict] = {}    # product id → what the last pass found or did
        self.failed: dict[str, str] = {}     # product id → the fingerprint whose build failed
        self.lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.b.settings.dbt_target == "databricks" and self.b.settings.gold_sync_every > 0

    @property
    def schema(self) -> str:
        return f"`{self.b.settings.uc_catalog}`.{self.b.settings.gold_schema}"

    def sql(self, statement: str, what: str):
        from databricks.sdk import WorkspaceClient
        return warehouse.run(WorkspaceClient(), self.b.settings.warehouse_id, statement, seconds=120, what=what)[1]

    def built_from(self, table: str) -> str | None:
        """The fingerprint the gold table was last built from, or None (no table, or not built by this app)."""
        try:
            rows = self.sql(f"show tblproperties {self.schema}.{table}", f"Reading {table}")
        except warehouse.QueryFailed:
            return None
        return {row[0]: row[1] for row in rows}.get(PROPERTY)

    def run_once(self) -> list[tuple[str, str]]:
        """One pass. Returns (product id, what happened) for each product built or failed."""
        if not self.enabled or not self.lock.acquire(blocking=False):   # one pass at a time
            return []
        try:
            started = datetime.now(timezone.utc)
            try:
                products = self.b.lifecycle.catalogue()
            except RuntimeError as error:   # GitHub not set up yet, or the repo is still empty: Setup says so
                log.info("Gold sync waiting for the repo: %s", error)
                return []
            on_main = {p["id"] for p in products}
            for gone in set(self.status) - on_main:
                self.status[gone] = {"state": "removed", "at": started, "seen": started}
            copies, done = {}, []
            for product in products:
                if product["status"] == "retired" or not conventions.MODEL.fullmatch(product["gold"]):
                    continue
                result = self.sync(product, copies, started)
                if result:
                    done.append((product["id"], result))
            return done
        finally:
            self.lock.release()

    def sync(self, product: dict, copies: dict, started: datetime) -> str | None:
        project = product["dbt_project"]
        main = self.b.runner.fetch(project)
        wanted = fingerprint(main, product)
        tables = [f"{product['gold']}_v{n}" for n in product["versions"]] or [product["gold"]]
        if all(self.built_from(table) == wanted for table in tables):
            previous = self.status.get(product["id"], {})
            self.status[product["id"]] = previous | {"state": "live", "hash": wanted, "seen": started,
                                                     "at": previous.get("at", started)}
            return None
        if self.failed.get(product["id"]) == wanted:   # already failed with these files: wait for a change
            self.status[product["id"]]["seen"] = started
            return None
        if project not in copies:   # the build gets its own copy of main (other steps re-fetch the shared one)
            copies[project] = self.b.runner.work / "gold" / project
            shutil.rmtree(copies[project], ignore_errors=True)
            shutil.copytree(main, copies[project], ignore=lambda _, names: [n for n in names if n in ("target", "logs")])
        folder = copies[project]
        self.status[product["id"]] = {"state": "building", "hash": wanted, "seen": started, "at": started}
        built, summary = self.b.runner.build(folder, product["gold"])
        tests = self.b.runner.test_results(folder)
        if built:
            try:
                pii = personal_columns(folder, product)
                for table in tables:
                    self.sql(f"alter table {self.schema}.{table} set tblproperties ('{PROPERTY}' = '{wanted}')",
                             f"Marking {table} as built")
                    if pii:
                        self.b.tag_pii(table, pii)
            except warehouse.QueryFailed as error:
                built, summary = False, f"Built, but marking it afterwards failed: {error}"
        now = datetime.now(timezone.utc)
        if built:
            self.failed.pop(product["id"], None)
            self.status[product["id"]] = {"state": "live", "hash": wanted, "seen": started, "at": now,
                                          "checks": f"{tests['passed']} of {tests['tests']}", "dbt": summary}
            log.info("Gold: built %s (%s)", product["id"], summary)
            return "built"
        self.failed[product["id"]] = wanted
        self.status[product["id"]] = {"state": "failed", "hash": wanted, "seen": started, "at": now,
                                      "failing": tests["failing"], "error": summary}
        log.warning("Gold: building %s failed: %s", product["id"], summary)
        return "failed"

    def describe(self, product_id: str) -> dict:
        """For the Data products page: {state, checks, failing, error}, or {"state": "unknown"} before the first pass."""
        if not self.enabled:
            return {"state": "off"}
        status = self.status.get(product_id)
        if not status:
            return {"state": "unknown"}
        return {key: status.get(key) for key in ("state", "checks", "failing", "error") if status.get(key) is not None}
