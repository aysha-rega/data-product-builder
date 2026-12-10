"""dbt: the team's project from GitHub's main, a data product's files on top of it, the query-only preview, and the
DEV build.

  <work>/projects/<project>/        main's copy, fetched again before each step. Locally its silver layer is built
                                    once into DuckDB (seeds stand in for the bronze tables).
  <work>/products/<request id>/     main's copy plus the product's files: its gold SQL, contract and ODPS file, and the
                                    model YAML (tests, pii tags) that datacontract dbt sync writes from the contract

The preview writes nothing: the gold model is compiled, and its SQL runs as a SELECT with a row limit, plus one query
with every check. Only the DEV build (after the model is approved) creates a table.

Targets: local (DuckDB) or databricks (a SQL warehouse in Unity Catalog, via dbt-databricks and the SDK).
"""

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import kpi, repo

BIN = Path(sys.executable).absolute().parent
DBT = str(BIN / "dbt")
DATACONTRACT = str(BIN / "datacontract")
BUILT = ("target", "logs", "demo.duckdb", ".user.yml", "dbt_packages")
PREVIEW_ROWS = 100


@dataclass
class Runner:
    work: Path
    target: str                 # local | databricks
    warehouse_id: str = ""
    catalog: str = ""
    schemas: dict = field(default_factory=dict)   # dbt vars bronze_schema, silver_schema, gold_schema

    # --- the projects -------------------------------------------------------------------------------------------

    def fetch(self, project: str) -> Path:
        """A fresh copy of the project as it is on main. Locally, its silver layer is built into DuckDB once per
        version of main."""
        folder = self.work / "projects" / project
        sha = repo.head()
        if (folder / ".main_sha").exists() and (folder / ".main_sha").read_text() == sha:
            return folder
        shutil.rmtree(folder, ignore_errors=True)
        repo.download(project, folder)
        if not (folder / "dbt_project.yml").exists():
            raise RuntimeError(f"There's no dbt project {project} on main.")
        if self.target == "local":
            for step in (["seed"], ["build", "--exclude", "resource_type:seed", "--select", "path:models/silver"]):
                run = self.dbt(folder, *step)
                if run.returncode != 0:
                    raise RuntimeError(f"Building {project}'s silver layer locally failed: {tail(run.stdout)}")
        (folder / ".main_sha").write_text(sha)
        return folder

    def scaffold(self, project_folder: Path, request_id: str, files: dict) -> Path:
        """The product's own copy: main's project, its local DuckDB (silver built), and the product's files."""
        folder = self.work / "products" / request_id
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(project_folder, folder, ignore=lambda _, names: [n for n in names if n in BUILT[:2]])
        for path, text in files.items():   # None deletes (a file that moved, when a product gets versions)
            if text is None:
                (folder / path).unlink(missing_ok=True)
                continue
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text)
        return folder

    def sync(self, folder: Path, contract_path: str) -> str:
        """datacontract dbt sync: the gold model's YAML (columns, tests, pii tags) from its contract."""
        run = subprocess.run([DATACONTRACT, "dbt", "sync", contract_path, "--project-dir", "."],
                             cwd=folder, capture_output=True, text=True)
        if run.returncode != 0:
            raise RuntimeError(f"datacontract dbt sync failed: {tail(run.stdout + run.stderr)}")
        return run.stdout

    # --- dbt ----------------------------------------------------------------------------------------------------

    def dbt(self, folder: Path, *arguments: str, schemas: dict | None = None) -> subprocess.CompletedProcess:
        """A dbt command in the folder. The layers' schema names go in as dbt vars (projects that use
        var('gold_schema') etc. follow the app's settings; others ignore them)."""
        names = self.schemas | (schemas or {})
        extra = ["--vars", json.dumps(names)] if names else []
        return subprocess.run([DBT, *arguments, *extra, "--profiles-dir", ".", "--target", self.target],
                              cwd=folder, capture_output=True, text=True, env=os.environ.copy())

    def compile(self, folder: Path, model: str, version: int | None = None) -> str:
        """The compiled SQL of a model, or of one version of a versioned model (selected as <model>_v<n>)."""
        run = self.dbt(folder, "compile", "--select", f"{model}_v{version}" if version else model)
        if run.returncode != 0:
            raise RuntimeError(f"dbt compile failed: {tail(run.stdout)}")
        manifest = json.loads((folder / "target" / "manifest.json").read_text())
        node = next(node for node in manifest["nodes"].values()
                    if node["resource_type"] == "model" and node["name"] == model
                    and (version is None or str(node.get("version")) == str(version)))
        return node["compiled_code"]

    def build(self, folder: Path, model: str, schema: str | None = None) -> tuple[bool, str]:
        """dbt build of the gold model and its tests (not its inputs: silver is the team's, already there). schema:
        build into that schema instead of gold (the review schema on Databricks). The gold layer's schema is set
        either by var('gold_schema') or, in older projects, written out as "+schema: gold" (then only this copy's
        dbt_project.yml changes, and it isn't part of the pull request). A review build that can't be pointed at its
        schema doesn't run: it would write into the real gold tables."""
        wanted = schema or self.schemas.get("gold_schema", "gold")
        config = folder / "dbt_project.yml"
        text, override = config.read_text(), {}
        if "+schema: gold\n" in text:
            config.write_text(text.replace("+schema: gold\n", f"+schema: {wanted}\n"))
        elif "var('gold_schema'" in text or 'var("gold_schema"' in text:
            override = {"gold_schema": wanted}
        elif schema:
            return False, ("The review build didn't run: this project's dbt_project.yml sets the gold schema in a way "
                           "the app can't redirect, so it would have written into the real gold tables.")
        run = self.dbt(folder, "build", "--select", model, "--exclude", "resource_type:seed", schemas=override)
        done = next((line.split("Done. ")[-1] for line in reversed(run.stdout.splitlines()) if "Done. " in line), None)
        if run.returncode == 0 and done:
            return True, done
        return False, tail(run.stdout)

    @staticmethod
    def test_results(folder: Path) -> dict:
        """The last dbt run's tests: {"tests", "passed", "failing": [test names]}."""
        path = folder / "target" / "run_results.json"
        if not path.exists():
            return {"tests": 0, "passed": 0, "failing": []}
        tests = [r for r in json.loads(path.read_text())["results"] if r["unique_id"].startswith("test.")]
        failing = [r["unique_id"].split(".")[2] for r in tests if r["status"] not in ("pass", "success")]
        return {"tests": len(tests), "passed": len(tests) - len(failing), "failing": failing}

    # --- the query-only preview ---------------------------------------------------------------------------------

    def query(self, folder: Path, sql: str, token: str | None = None) -> tuple[list[str], list[list]]:
        """Runs a SELECT: locally in the product's DuckDB, on Databricks on the warehouse (as the user when their
        token is given)."""
        if self.target == "local":
            import duckdb
            with duckdb.connect(str(folder / "demo.duckdb"), read_only=True) as connection:
                result = connection.execute(sql)
                return [column[0] for column in result.description], [list(row) for row in result.fetchall()]
        from .. import warehouse
        from ..catalog import user_client
        client = user_client(token)
        return warehouse.run(client, self.warehouse_id, sql, catalog=self.catalog, what="The preview")

    def preview(self, folder: Path, model: str, spec: dict, columns: dict, token: str | None = None,
                rules: list[dict] = (), version: int | None = None) -> dict:
        """The first rows and every check, without writing anything. {sql, columns, rows, hidden, checks}."""
        compiled = self.compile(folder, model, version).strip().rstrip(";")
        keys = [name for name, info in columns.items() if info["key"]]
        order = f" order by {', '.join(keys)}" if keys else ""
        names, rows = self.query(folder, f"select * from (\n{compiled}\n) as m{order} limit {PREVIEW_ROWS}", token)
        check_sql, check_names = kpi.checks_sql(spec, compiled, columns, rules)
        _, results = self.query(folder, check_sql, token)
        passed = results[0] if results else [False] * len(check_names)
        checks = [{"name": name, "passed": str(value).lower() in ("true", "1")} for name, value in
                  zip(check_names, passed)]
        checks.append({"name": "columns_match_contract", "passed": names == list(columns)})
        pii = {name for name, info in columns.items() if info["pii"]}
        return {"sql": compiled, "columns": names, "hidden": sorted(pii & set(names)),
                "rows": [["•••" if name in pii else ("" if value is None else str(value))
                          for name, value in zip(names, row)] for row in rows],
                "checks": checks}

    # --- what the pull request changes --------------------------------------------------------------------------

    @staticmethod
    def changes(project_folder: Path, product_folder: Path, own: set[str], own_tests: str) -> dict:
        """The product's changes to the project, file by file: add, update (only its own files), conflict, remove
        (a contract test from an older version). Paths are relative to the project folder."""
        def files(folder: Path) -> set[str]:
            return {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()
                    and not str(path.relative_to(folder)).startswith(BUILT)
                    and str(path.relative_to(folder)).startswith(("models/", "tests/", "data_products/"))}
        plan = {"add": [], "update": [], "same": [], "conflict": [], "remove": []}
        theirs, ours = files(project_folder), files(product_folder)
        for path in sorted(ours):
            if path not in theirs:
                plan["add"].append(path)
            elif (project_folder / path).read_text() == (product_folder / path).read_text():
                plan["same"].append(path)
            else:
                plan["update" if path in own or path.startswith(own_tests) else "conflict"].append(path)
        plan["remove"] = sorted(path for path in theirs - ours if path.startswith(own_tests) or path in own)
        plan["files"] = {path: (product_folder / path).read_text() for path in plan["add"] + plan["update"]}
        return plan


def tail(text: str, lines: int = 6) -> str:
    """The end of dbt's output: the lines that say what went wrong."""
    useful = [line.split("  ", 1)[-1].strip() for line in text.splitlines() if line.strip()]
    errors = [line for line in useful if "Error" in line or "error" in line or "FAIL" in line]
    return " | ".join((errors or useful)[-lines:])[:900]
