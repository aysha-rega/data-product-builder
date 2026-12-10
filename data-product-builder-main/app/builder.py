"""The builder: every step of a data product request, in code. The agent's tools call these; nothing here uses AI.

  collect     set_inputs · choose_kpi · set_custom_kpi · set_output        details saved on the request
  step 2      contract_card                                                the contract card, or the problems
              approve_contract  (through the gate)                         → the model card
  step 3      model_card                                                   generate · sync · preview · checks
              edit                                                         a new version (counts against the cap)
  steps 4–5   approve_model     (through the gate)                         precheck → DEV build → branch → PR
  any time    decline           (through the gate) · start_over · hand_off

Every result is either a card for the screen ({"card": ...}) or the problems in plain words ({"problems": [...]}),
which the agent tells the user about.
"""

import logging
import re
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import yaml
from sqlalchemy.engine import Engine

from . import catalog, gate, store, warehouse
from .engine import contract, conventions, dbt, kpi, repo, versions
from .settings import Settings
from .states import Event, State

log = logging.getLogger(__name__)
REFRESH = ("hourly", "daily", "weekly")
OUTPUT_FIELDS = ("title", "owner", "purpose", "refresh", "review_every", "retire_on")
REVIEW_EVERY = (3, 6, 12)   # months between owner reviews; 6 unless the owner picks another


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
                                           31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]))


def lifecycle_problems(fields: dict) -> list[str]:
    """Checks the review and retirement fields: review every 3, 6 or 12 months; a retire date in the future."""
    problems = []
    if fields.get("review_every") not in (None, "") and str(fields["review_every"]) not in map(str, REVIEW_EVERY):
        problems.append("Review every must be 3, 6 or 12 months.")
    if fields.get("retire_on"):
        try:
            if date.fromisoformat(str(fields["retire_on"])) <= date.today():
                problems.append("The retire date must be in the future.")
        except ValueError:
            problems.append("The retire date must be a date like 2027-06-30.")
    return problems
AGGREGATE_WORDS = {"count": "number of", "count_distinct": "number of different", "sum": "total", "avg": "average",
                   "min": "lowest", "max": "highest"}
OP_WORDS = {"=": "is", "!=": "is not", ">": "is more than", ">=": "is at least", "<": "is less than",
            "<=": "is at most", "in": "is one of"}


def plain(name: str) -> str:
    """A table or column name in words, for business readers: slv_hse_hours_worked → hours worked, site_id → site."""
    words = str(name).split(".")[-1].split("_")
    if len(words) > 2 and words[0] in ("brz", "slv", "gld"):
        words = words[2:]
    if len(words) > 1 and words[-1] == "id":
        words = words[:-1]
    return " ".join(words)


RATE_WORDS = ("rate", "ratio", "frequency", "per 200", "per 1", "per million", "per hundred", "share", "percent",
              "%", "compliance", "proportion")


def asks_for_rate(words: str, entry: dict) -> bool:
    """Whether the user asked for a rate (or named this library entry), rather than a count or total."""
    named = {entry["name"].replace("_", " "), entry["name"], entry["title"].lower()} | set(
        re.findall(r"\(([a-z]+)\)", entry["title"].lower()))
    return any(word in words for word in RATE_WORDS) or any(n and n in words for n in named)


def approver_of(step: str | None) -> str:
    """Who approves a change: the data owner retires a data product (or an old version of it); everything else (a new
    product, a change, an owner review, a version switch) is the data product owner's to approve."""
    return "data owner" if step in ("deprecate", "remove", "drop_version") else "data product owner"


def day(iso) -> str:
    """A date for business readers: 2027-01-08 → 8 Jan 2027."""
    when = date.fromisoformat(str(iso)[:10])
    return f"{when.day} {when:%b %Y}"


def joined(words: list[str]) -> str:
    """["site", "month"] → "site and month"; three or more get commas."""
    return " and ".join(words) if len(words) < 3 else ", ".join(words[:-1]) + " and " + words[-1]


class Builder:
    def __init__(self, settings: Settings, engine: Engine):
        self.settings, self.engine = settings, engine
        repo.configure(settings.github_repo, lambda: settings.github_token)
        self.runner = dbt.Runner(work=settings.work_dir, target=settings.dbt_target,
                                 warehouse_id=settings.warehouse_id, catalog=settings.uc_catalog,
                                 schemas={"bronze_schema": settings.bronze_schema,
                                          "silver_schema": settings.silver_schema,
                                          "gold_schema": settings.gold_schema})
        from .gold_sync import GoldSync
        from .lifecycle import Lifecycle
        self.lifecycle = Lifecycle(self)
        self.gold = GoldSync(self)

    # --- what the agent reads --------------------------------------------------------------------------------

    def catalog_for(self, token: str | None) -> catalog.Catalog:
        if self.settings.catalog_source == "sample":
            return catalog.SampleCatalog()
        return catalog.DatabricksCatalog(token=token, warehouse_id=self.settings.warehouse_id or None)

    def library(self) -> dict[str, dict]:
        """The KPI library: the repo's kpi_library.yaml on main when there is one, else the one the app ships."""
        try:
            text = repo.read("kpi_library.yaml")
        except RuntimeError:
            text = None
        return kpi.library(text)

    def silver_models(self, request_id: str | None = None) -> set[str]:
        """The silver models a data product can be built from: in the request's dbt project, or in every project."""
        project = store.get(self.engine, request_id)["details"].get("dbt_project") if request_id else None
        found = set()
        for name in [project] if project else repo.projects():
            folder = self.runner.fetch(name)
            found |= {path.stem for path in (folder / "models" / "silver").glob("*.sql")}
        return found

    def source_tables(self) -> list[dict]:
        """The silver tables data products can be built from (every dbt project's silver models), with their domain and
        what each holds, from the models' YAML. For the agent, so it never has to guess table names. Cached per
        version of main."""
        try:
            sha = repo.head()
            if getattr(self, "_sources", (None,))[0] == sha:
                return self._sources[1]
            found = []
            for project in repo.projects():
                silver = self.runner.fetch(project) / "models" / "silver"
                holds = {m["name"]: m.get("description", "") for yml in silver.glob("*.yml")
                         for m in (yaml.safe_load(yml.read_text()) or {}).get("models", []) if "name" in m}
                for path in sorted(silver.glob("*.sql")):
                    named = conventions.parts(path.stem)
                    found.append({"table": path.stem, "domain": named[1] if named else None,
                                  "holds": holds.get(path.stem, "")[:200]}
                                 | ({"full_name": f"{self.settings.uc_catalog}.{self.settings.silver_schema}."
                                                  f"{path.stem}"} if self.settings.catalog_source == "databricks"
                                    else {}))
            self._sources = (sha, found)
            return found
        except RuntimeError:   # GitHub isn't reachable or set up yet: the agent finds tables with browse_catalog
            return []

    def facts(self, request_id: str) -> dict:
        """What the agent needs each turn: the state, what's known, what's missing, the card on screen."""
        request = store.get(self.engine, request_id)
        details = request["details"]
        missing = [name for name, present in (
            ("inputs", details.get("inputs")), ("kpi", details.get("kpi")),
            ("owner", details.get("output", {}).get("owner")),
            ("purpose", details.get("output", {}).get("purpose"))) if not present]
        card = request.get("card") or {}
        first = next((m["text"] for m in store.conversation(self.engine, request_id) if m["role"] == "user"), "")
        if details.get("kind") in ("retire", "review", "promote", "drop_version"):
            return {"state": request["state"], "kind": details["kind"], "product_id": details.get("product_id"),
                    "request_in_users_words": first or request["title"],
                    "card_on_screen": {key: card.get(key) for key in ("kind", "number", "confirm", "decline")}
                    if card else None}
        sources = {"source_tables": self.source_tables()} if not details.get("inputs") else {}
        return sources | {"state": request["state"], "request_in_users_words": first or request["title"], "missing": missing,
                "inputs": details.get("inputs", []), "domain": details.get("domain"),
                "dbt_project": details.get("dbt_project"), "kpi": details.get("kpi"),
                "output": details.get("output", {}), "edits": request["edits"],
                "card_on_screen": {key: card.get(key) for key in ("kind", "number", "confirm", "decline")}
                if card else None}

    # --- collecting the details ------------------------------------------------------------------------------

    def set_inputs(self, request_id: str, actor: str, tables: list[str], token: str | None = None,
                   dbt_project: str | None = None) -> dict:
        """The input tables (catalog.schema.table), checked as the user, and the dbt project they belong to."""
        problems, columns = [], {}
        home = ".".join((self.settings.uc_catalog, self.settings.silver_schema))
        if self.settings.catalog_source == "databricks":
            # the build reads the dbt project's silver models in UC_CATALOG.SILVER_SCHEMA, not what was picked
            elsewhere = [t for t in tables if len(t.split(".")) == 3 and t.rsplit(".", 1)[0] != home]
            if elsewhere:
                return {"problems": [f"{', '.join(elsewhere)} isn't in {home}, where this app builds data products "
                                     f"from. Pick the source table in {home}."]}
        reader = self.catalog_for(token)
        for full_name in tables:
            parts = full_name.split(".")
            if len(parts) != 3:
                problems.append(f"{full_name}: name it as catalog.schema.table.")
                continue
            try:
                detail = reader.table(*parts)
            except catalog.NotPermitted:
                problems.append(f"{full_name} isn't there, or you can't read it.")
                continue
            except catalog.PiiUnknown as error:   # fail closed: unknown personal data means not usable yet
                problems.append(f"{full_name} couldn't be checked for personal data, so it can't be used yet "
                                f"({error}). Nothing changed; please try again in a minute.")
                continue
            columns[parts[2]] = {c.name: {"data_type": c.type, "pii": c.pii, "description": c.comment}
                                 for c in detail.columns}
        domains = {conventions.parts(name)[1] for name in columns if conventions.parts(name)}
        if len(domains) > 1:
            problems.append(f"The tables are from different domains ({', '.join(sorted(domains))}); pick one domain.")
        if problems or not columns:
            return {"problems": problems or ["Pick at least one table."]}
        domain = domains.pop() if domains else None
        projects = repo.projects()
        project = dbt_project or (f"dbt_{domain}" if f"dbt_{domain}" in projects else None)
        if project not in projects:
            return {"problems": [f"Which dbt project do these tables belong to? There's {', '.join(projects)}. Ask the "
                                 "user, with those as buttons, then call this again with dbt_project."],
                    "dbt_projects": projects}
        folder = self.runner.fetch(project)
        models = {path.stem for path in (folder / "models" / "silver").glob("*.sql")}
        missing = [name for name in columns if name not in models]
        if missing:
            return {"problems": [f"{', '.join(missing)} isn't a silver model in {project}, so a data product can't be "
                                 "built from it. Pick silver tables."]}
        request = store.get(self.engine, request_id)
        details = request["details"] | {"inputs": tables, "tables": columns, "domain": domain,
                                        "dbt_project": project}
        store.update_details(self.engine, request_id, actor, details=details, domain=domain, dbt_project=project)
        return {"inputs": tables, "domain": domain, "dbt_project": project,
                "columns": {name: {c: info["data_type"] for c, info in cols.items()} for name, cols in columns.items()}}

    def choose_kpi(self, request_id: str, actor: str, name: str) -> dict:
        """A library KPI, by its name ("trir") or its title ("Total Recordable Incident Rate (TRIR)"), since the user
        sees titles on the buttons."""
        library, wanted = self.library(), name.strip().lower()
        entry = library.get(wanted) or next((e for e in library.values() if e["title"].lower() == wanted
                                             or e["name"] == wanted.replace(" ", "_").replace("-", "_")), None)
        if not entry:
            return {"problems": [f"There's no KPI called {name} in the library. Build a custom one instead."]}
        request = store.get(self.engine, request_id)
        asked = (" ".join(m["text"] for m in store.conversation(self.engine, request_id) if m["role"] == "user")
                 or request["title"]).lower()
        if entry["shape"] == "ratio" and not asks_for_rate(asked, entry):
            # "number of recordable incidents" is a count, not TRIR: a library rate only when asked for
            return {"problems": [f"The user asked for a count or total, not a rate, so {entry['title']} doesn't fit. "
                                 "Build a custom aggregate with set_custom_kpi (count or sum per grain) instead."]}
        spec = kpi.substitute(kpi.from_library(entry, request["details"].get("domain") or ""),
                              request["details"].get("tables", {}))
        return self._set_kpi(request, actor, spec, from_library=True)

    def set_custom_kpi(self, request_id: str, actor: str, spec: dict) -> dict:
        request = store.get(self.engine, request_id)
        spec = deepcopy(spec) | {"domain": request["details"].get("domain") or spec.get("domain", "")}
        spec.pop("library", None)
        return self._set_kpi(request, actor, spec, from_library=False)

    def _set_kpi(self, request: dict, actor: str, spec: dict, from_library: bool) -> dict:
        tables = request["details"].get("tables", {})
        problems = kpi.check(spec, tables)
        if problems:
            sources = {part.get("source") for part in (spec.get("numerator"), spec.get("denominator"))
                       if isinstance(part, dict)} | {spec.get("source")} | {m.get("source") for m in spec.get(
                           "measures", [])}
            needed = sorted(source for source in sources if source and source not in tables)
            other = {conventions.parts(name)[1] for name in needed if conventions.parts(name)} - {request["details"].get(
                "domain")}
            if tables and spec.get("library") and other:
                # a library KPI is defined on one domain's tables (TRIR on slv_hse_*); on another domain's data it's
                # built as a custom KPI with the same formula, from these inputs' columns
                return {"problems": [
                    f"{spec.get('title') or spec['name']} in the library is defined on other tables "
                    f"({', '.join(needed)}). For the user's data ({', '.join(tables)}), build it with set_custom_kpi "
                    f"using the same formula, with these tables' columns: {self.describe(spec)}. Keep the same "
                    "constant and the same null rule. Don't switch to other data."]}
            absent = sorted({name.split(".")[-1] for name in needed} - self.silver_models(request["id"])) if needed else []
            if absent:
                data = joined([plain(name) for name in absent])
                return {"problems": [
                    f"{spec.get('title') or spec['name']} needs {data} data, and that isn't in the catalog yet. Say so "
                    "plainly and politely, then ask, with ask_user (input_type text, one option \"Cancel request\"), "
                    "whether they know where that data is: its catalog, schema and table. If they name one, call "
                    "set_inputs with it and then choose_kpi again. If they choose Cancel request, call cancel. Don't "
                    "offer other KPIs or waiting."], "missing_data": absent}
            hint = [f"It needs {', '.join(needed)} as an input too."] if needed else []
            return {"problems": problems + hint}
        details = request["details"] | {"kpi": spec, "inputs_used": kpi.used_columns(spec)}
        if not details.get("output", {}).get("title"):
            details["output"] = details.get("output", {}) | {"title": spec.get("title") or spec["name"].replace(
                "_", " ").capitalize()}
        if request["state"] == State.CONTRACT_REVIEW:   # a change while the contract is on screen is an edit
            return self.edit(request["id"], actor, {"kpi": spec})
        store.update_details(self.engine, request["id"], actor, details=details,
                             product_id=conventions.product_id(spec["domain"], spec["name"]))
        return {"kpi": spec["name"], "shape": spec["shape"], "library": from_library,
                "columns": list(kpi.output_columns(spec, request["details"]["tables"]))}

    def set_output(self, request_id: str, actor: str, **fields) -> dict:
        problems = lifecycle_problems(fields)
        if fields.get("refresh") and fields["refresh"] not in REFRESH:
            problems.append(f"Refresh must be one of {', '.join(REFRESH)}.")
        if problems:
            return {"problems": problems}
        request = store.get(self.engine, request_id)
        output = request["details"].get("output", {}) | {k: str(v).strip() for k, v in fields.items() if v}
        output.setdefault("refresh", "daily")
        output.setdefault("review_every", "6")
        store.update_details(self.engine, request_id, actor, details=request["details"] | {"output": output})
        return {"output": output}

    # --- step 2: the contract ----------------------------------------------------------------------------------

    def product(self, details: dict) -> dict:
        spec, output = details["kpi"], details["output"]
        return {"id": conventions.product_id(spec["domain"], spec["name"]), "title": output["title"],
                "domain": spec["domain"], "gold": conventions.model_name("gold", spec["domain"], spec["name"]),
                "owner": output["owner"], "purpose": output["purpose"], "refresh": output.get("refresh", "daily"),
                "kpi": spec, "sources": sorted({t.split(".")[-1] for t in details["inputs"]} & set(details["tables"])),
                "dbt_project": details["dbt_project"], "quality": details.get("quality", []),
                "review_every": int(output.get("review_every") or 6),
                "review_date": add_months(date.today(), int(output.get("review_every") or 6)).isoformat(),
                "retire_on": output.get("retire_on") or None,
                "version_n": (details.get("versioning") or {}).get("n"),
                # where its files live: its own folder, models/gold/<kpi>/ (older products: models/gold/ and
                # data_products/, until they're moved)
                "folder": (details.get("location") or {}).get("folder") or f"models/gold/{spec['name']}",
                "odps_path": (details.get("location") or {}).get("odps")}

    def contract_card(self, request_id: str, actor: str, show: bool = True,
                      what_changed: list[str] | None = None) -> dict:
        """Writes and checks the contract, saves it as a new version, and shows its card. With show=False (a change
        asked for at the results step) the new version is saved without a card: the results card follows."""
        request = store.get(self.engine, request_id)
        facts = self.facts(request_id)
        if facts["missing"]:
            return {"problems": [f"Still needed: {', '.join(facts['missing'])}."]}
        if request["state"] not in ((State.DRAFT, State.CONTRACT_REVIEW) if show else (State.MODEL_GENERATING,)):
            return {"problems": [f"The contract can't change now: the request is {request['state']}."]}
        details = request["details"]
        product = self.product(details)
        tables = details["tables"]
        problems = kpi.check(product["kpi"], tables)
        if problems:
            return {"problems": problems}
        holder = store.claim_product(self.engine, request_id, product["id"])
        if holder:
            return {"problems": [
                f"{product['title']} is already being prepared in another request, and only one request at a time can "
                "change a data product. Say so plainly: they can follow that request under My requests, or cancel this "
                "one. Offer \"Cancel request\" (then call cancel). Don't promise to notify them or keep this pending: "
                "the app doesn't send notifications."]}
        open_pr = self.open_pr_for(product["id"])
        if open_pr:
            link = open_pr.split(" ", 1)[-1]
            return {"problems": [
                f"{product['title']} already has a version waiting for its data product owner's approval ({link}). Say so "
                "plainly and share that link as \"the review request\". A new change can start once that one is "
                "approved or closed. Offer \"Cancel request\" (then call cancel); don't offer start over or hand-off."],
                "waiting_for_approval": link}
        columns = kpi.output_columns(product["kpi"], tables)
        folder = self.runner.fetch(product["dbt_project"])
        merged = self.merged(folder, product)
        version, change, note = "1.0.0", "1.0.0 (new data product)", "New data product, version 1.0.0"
        versioning, moves, ports = None, {}, None
        if merged and merged["location"] != details.get("location"):   # a change keeps the product where it is
            details = details | {"location": merged["location"]}
            store.update_details(self.engine, request_id, actor, details=details)
            product = self.product(details)
        if merged:
            before, gold = merged["version"], product["gold"]
            compared = contract.compare(merged["contract"], contract.dump(contract.odcs(product, columns, before)))
            same_sql = kpi.same_calculation(merged["sql"], product["kpi"], tables)
            if not compared["changes"] and same_sql:
                return {"problems": [f"That's the same as the live {product['title']} {before}. Nothing changed."]}
            live = merged["versions"] or [1]
            if compared["breaking"] or not same_sql:
                # A new calculation (or a breaking change) is a new version beside the old one, never an overwrite:
                # everyone reading the product keeps the old numbers until the owner switches them over.
                if len(live) >= versions.MOST_LIVE:
                    return {"problems": [
                        f"{product['title']} already has {versions.MOST_LIVE} versions live ({' and '.join(map(str, live))})."
                        " Say so plainly: the older one has to be retired before a new version can be added. Offer "
                        "\"Cancel request\"; they can retire the older version from the Data products page."]}
                n, current = max(live) + 1, merged["latest"] or max(live)
                version = f"{int(before.split('.')[0]) + 1}.0.0"
                if not merged["versions"]:   # the first new version: today's model becomes version 1, unchanged
                    base = merged["location"]["folder"]
                    moves = {merged["sql_path"]: None, f"{base}/{gold}_v1.sql": merged["sql"],
                             merged["contract_path"]: None, f"{base}/{gold}-v1.odcs.yaml": merged["contract"]}
                if not (folder / versions.MACRO_PATH).exists():
                    moves[versions.MACRO_PATH] = versions.MACRO
                versioning = {"n": n, "live": live, "latest": current, "retire_on": versions.retire_date()}
                ports = [dict(port, name=f"{gold}_v1") if port.get("name") == gold else port
                         for port in merged["ports"]] + [{"name": f"{gold}_v{n}", "version": version,
                                                          "type": "dbt model", "contractId": product["id"]}]
                when = day(versioning['retire_on'])
                note = (f"New version {n} ({version}), side by side with version {current}. Everyone using "
                        f"{product['title']} keeps version {current} until it retires on {when}; version {n} is "
                        "available alongside it.")
                change = f"{before} → {version} · version {n} beside version {current} · the calculation changed"
            else:
                version = contract.next_version(before, False)
                if merged["versions"]:   # a small change to a versioned product updates its newest version
                    versioning = {"n": max(live), "live": live, "latest": merged["latest"] or max(live)}
                    ports = [dict(port, version=version) if port.get("name") == f"{gold}_v{max(live)}" else port
                             for port in merged["ports"]]
                note = f"Update to version {version} (now {before})"
                change = f"{before} → {version} · {', '.join(compared['changes']) or 'details changed'}"
        if versioning != details.get("versioning"):   # the paths below (and the model and PR later) follow it
            details = details | {"versioning": versioning}
            store.update_details(self.engine, request_id, actor, details=details)
            product = self.product(details)
        odcs_yaml = contract.dump(contract.odcs(product, columns, version))
        odps_doc = contract.odps(product, version, ports)
        failed = [note for note in (contract.lint_odcs(odcs_yaml), contract.check_odps(odps_doc)) if note]
        if failed:
            return {"problems": failed}
        paths = self.paths(product)
        artifacts = {paths["contract"]: odcs_yaml, paths["odps"]: contract.dump(odps_doc)} | moves
        previous = store.latest_version(self.engine, request_id, "contract")
        saved = store.save_version(self.engine, request_id, "contract", artifacts, [])
        if request["state"] == State.DRAFT:
            store.move(self.engine, request_id, Event.DETAILS_COMPLETE, actor)
        personal = [plain(n) for n, c in columns.items() if c["pii"]]
        checks = [{"name": "Follows the data contract standard (ODCS)", "passed": True},
                  {"name": "Follows the data product standard (ODPS)", "passed": True},
                  {"name": "Its name follows the naming rules", "passed": True},
                  {"name": f"Personal data is marked: {joined(personal)}" if personal else "No personal data",
                   "passed": True}]
        spec = product["kpi"]
        card = {"kind": "contract", "type": "contract", **saved, "confirm": "Approve contract", "decline": "Decline",
                "say": f"I've drafted the data contract for **{product['title']}**. It sets out what the data product "
                       "provides, who owns it, and the checks it must pass.\n\nPlease review it below, then approve it, "
                       "edit it, or decline.",
                "title": product["title"], "product_id": product["id"], "gold": product["gold"],
                "dbt_project": product["dbt_project"], "version_label": change, "version": version,
                "version_note": note, "custom": not spec.get("library"),
                "rows": [{"label": "What it means", "value": spec["definition"]},
                         {"label": "How it's calculated", "value": self.explain(spec)},
                         {"label": "One row per", "value": joined([plain(g) for g in kpi.grain_names(spec)])
                          or "one row" if spec["shape"] != "detail" else "each record"},
                         {"label": "Owner review", "value": f"Every {product['review_every']} months, next by "
                                                            f"{day(product['review_date'])}"},
                         {"label": "Retires", "value": day(product['retire_on'])
                          if product["retire_on"] else "No date set: kept until the owner retires it"},
                         {"label": "Built from", "value": joined([plain(t) for t in product["sources"]]) + " data"},
                         {"label": "Columns", "value": ", ".join(columns)}]
                + ([{"label": "Extra checks", "value": "\n".join(kpi.rule_text(r) for r in product["quality"])}]
                   if product["quality"] else []),
                "technical": [{"label": "Data product id", "value": product["id"]},
                              {"label": "Table", "value": product["gold"]},
                              {"label": "Formula", "value": self.describe(spec)},
                              {"label": "Source tables", "value": ", ".join(product["sources"])},
                              {"label": "dbt project", "value": f"{product['dbt_project']} on "
                                                                f"{self.settings.github_repo}"},
                              {"label": "Version", "value": change}],
                "fields": {name: str(details["output"].get(name, "") or ("6" if name == "review_every" else ""))
                           for name in OUTPUT_FIELDS},
                "checks": checks,
                "files": [{"path": path, "text": text,
                           "previous": (previous or {}).get("artifacts", {}).get(path)} for path, text in
                          artifacts.items() if text is not None and path.endswith(".yaml")]}
        if what_changed:   # an edit: say what changed, the card shows it at the top
            card["what_changed"] = what_changed
            card["say"] = (f"I've updated the data contract for **{product['title']}** (version {card['number']}).\n\n"
                           + "\n".join(f"- {line}" for line in what_changed)
                           + "\n\nPlease review it below, then approve it, edit it, or decline.")
        if not show:
            return {"saved": card}
        store.show_card(self.engine, request_id, card)
        return {"card": card}

    @staticmethod
    def explain(spec: dict) -> str:
        """The calculation in words, for business readers (describe() has the formula)."""
        def measure(m):
            what = "records" if m.get("column") in (None, "*") or m["aggregate"] in ("count", "count_distinct") \
                and m.get("column", "").endswith("_id") else plain(m["column"])
            where = " where " + " and ".join(f"{plain(f['column'])} {OP_WORDS.get(f.get('op', '='), f.get('op'))} "
                                              f"{f['value']}" for f in m["filters"]) if m.get("filters") else ""
            return f"{AGGREGATE_WORDS.get(m['aggregate'], m['aggregate'])} {what} in {plain(m['source'])}{where}"
        if spec["shape"] == "ratio":
            top, bottom = plain(spec["numerator"]["name"]), plain(spec["denominator"]["name"])
            constant = spec.get("constant", 1)
            scale = f" × {constant:,}" if constant != 1 else ""
            return (f"{top}{scale} ÷ {bottom}, left empty when there are no {bottom}.\n"
                    f"{top.capitalize()}: {measure(spec['numerator'])}.\n"
                    f"{bottom.capitalize()}: {measure(spec['denominator'])}.")
        if spec["shape"] == "aggregate":
            return "\n".join(f"{plain(m['name']).capitalize()}: {measure(m)}." for m in spec["measures"])
        where = " where " + " and ".join(f"{plain(f['column'])} {OP_WORDS.get(f.get('op', '='), f.get('op'))} "
                                          f"{f['value']}" for f in spec["filters"]) if spec.get("filters") else ""
        return f"Each record in {plain(spec['source'])}{where}."

    @staticmethod
    def describe(spec: dict) -> str:
        def measure(m):
            where = " where " + " and ".join(f"{f['column']} {f.get('op', '=')} {f['value']}" for f in m["filters"]) \
                if m.get("filters") else ""
            return f"{m['aggregate']}({m['column']}) from {m['source']}{where}"
        if spec["shape"] == "ratio":
            return (f"{spec['output']} = {spec['numerator']['name']} × {spec.get('constant', 1)} ÷ "
                    f"{spec['denominator']['name']} (null when {spec['denominator']['name']} is 0)\n"
                    f"{spec['numerator']['name']} = {measure(spec['numerator'])}\n"
                    f"{spec['denominator']['name']} = {measure(spec['denominator'])}")
        if spec["shape"] == "aggregate":
            return "\n".join(f"{m['name']} = {measure(m)}" for m in spec["measures"])
        where = " where " + " and ".join(f"{f['column']} {f.get('op', '=')} {f['value']}" for f in spec["filters"]) \
            if spec.get("filters") else ""
        return f"rows of {spec['source']}{where}"

    @staticmethod
    def paths(product: dict) -> dict:
        """The product's files, together in its own folder, models/gold/<kpi>/: the model (SQL), its YAML, the data
        contract and the product description. A versioned product (version_n) has one SQL file and one contract per
        version. The tests dbt runs stay under tests/ (dbt would read SQL in models/ as models)."""
        gold, n = product["gold"], product.get("version_n")
        folder = product.get("folder") or f"models/gold/{product['kpi']['name']}"
        return {"sql": f"{folder}/{gold}_v{n}.sql" if n else f"{folder}/{gold}.sql",
                "yml": f"{folder}/{gold}.yml",
                "contract": f"{folder}/{gold}-v{n}.odcs.yaml" if n else f"{folder}/{gold}.odcs.yaml",
                "odps": product.get("odps_path") or f"{folder}/{product['id']}.odps.yaml",
                "tests": f"tests/datacontract_cli/{product['id'].replace('-', '_')}/"}

    @staticmethod
    def merged(folder: Path, product: dict) -> dict | None:
        """The product as it is on main, if it's there: its newest version's contract and SQL, its versions, and where
        its files live (its own folder, or the older flat layout)."""
        gold = product["gold"]
        own = f"models/gold/{product['kpi']['name']}"
        if (folder / own / f"{product['id']}.odps.yaml").exists():
            location = {"folder": own, "odps": f"{own}/{product['id']}.odps.yaml"}
        else:
            location = {"folder": "models/gold", "odps": f"data_products/{product['id']}.odps.yaml"}
        odps_path = folder / location["odps"]
        live = versions.live(folder, gold)
        base = location["folder"]
        contract_path = f"{base}/{gold}-v{max(live)}.odcs.yaml" if live else f"{base}/{gold}.odcs.yaml"
        sql_path = f"{base}/{gold}_v{max(live)}.sql" if live else f"{base}/{gold}.sql"
        if not odps_path.exists() or not (folder / contract_path).exists():
            return None
        odps = yaml.safe_load(odps_path.read_text())
        return {"version": odps["version"], "contract": (folder / contract_path).read_text(),
                "sql": (folder / sql_path).read_text(), "versions": live, "latest": versions.latest(folder, gold),
                "contract_path": contract_path, "sql_path": sql_path, "ports": odps.get("outputPorts", []),
                "location": location}

    def prepare(self, request_id: str, product: dict, project: Path, files: dict) -> Path:
        """The product's copy of the project with its files, and its model YAML synced from its contract(s). A
        versioned product syncs one contract per version, then keeps latest_version where it was and dates the
        older version's retirement (versions.finish)."""
        folder = self.runner.scaffold(project, request_id, files)
        plan = store.get(self.engine, request_id)["details"].get("versioning")
        if not plan:
            self.runner.sync(folder, self.paths(product)["contract"])
            self.enforce(folder, product)
            return self.keep_others(project, folder, product, files)
        everyone = sorted(set(plan["live"]) | {plan["n"]})
        for v in everyone:
            self.runner.sync(folder, f"{product.get('folder') or 'models/gold'}/{product['gold']}-v{v}.odcs.yaml")
        yml = folder / self.paths(product)["yml"]
        older = [v for v in everyone if v < plan["n"]] if plan["n"] not in plan["live"] else []
        yml.write_text(versions.finish(yml.read_text(), product["gold"], plan["latest"], older,
                                       plan.get("retire_on") or versions.retire_date()))
        self.enforce(folder, product)
        return self.keep_others(project, folder, product, files)

    @staticmethod
    def enforce(folder: Path, product: dict) -> None:
        """dbt contract enforcement on the gold model: dbt refuses to build it if a column's name or type differs from
        the contract (vendored skill working-with-dbt-mesh, model contracts)."""
        path = folder / Builder.paths(product)["yml"]
        document = yaml.safe_load(path.read_text())
        for model in document.get("models", []):
            if model.get("name") == product["gold"]:
                model.setdefault("config", {})["contract"] = {"enforced": True}
        path.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True))

    def keep_others(self, project: Path, folder: Path, product: dict, files: dict) -> Path:
        """A product changes only its own files. Tools can touch others as a side effect (datacontract dbt sync
        rewrote a silver YAML it parsed); those are put back exactly as main has them, so the pull request carries only
        the product and a side effect is never mistaken for a conflict."""
        paths = self.paths(product)
        own = {paths["sql"], paths["yml"], paths["contract"], paths["odps"], *files}
        for path in (folder / "models").rglob("*"):
            relative = str(path.relative_to(folder))
            if not path.is_file() or relative in own or relative.startswith(paths["tests"]):
                continue
            original = project / relative
            if not original.exists():
                path.unlink()
            elif original.read_bytes() != path.read_bytes():
                path.write_bytes(original.read_bytes())
        return folder

    def open_pr_for(self, product_id: str) -> str | None:
        """An open pull request for exactly this product. Its branch is dp/<id>-<4 hex>, or dp/<id>-<step>-<4 hex>
        for a review or retirement; a prefix match would also catch a different product whose id starts the same
        (hse-hours-worked vs hse-hours-worked-by-region)."""
        mine = re.compile(rf"dp/{re.escape(product_id)}-(?:(?:keep|deprecate|remove|promote|drop_version)-)?"
                          r"[0-9a-f]{4}")
        for pull in repo.open_pull_requests():
            if mine.fullmatch(pull["head"]["ref"]):
                return f"#{pull['number']} {pull['html_url']}"
        return None

    def again(self, request_id: str, checked, button: str | None = None) -> dict:
        """A tap on a card that other messages came after: the card is shown again (fresh), so the next tap counts.
        Nothing was done. button: the words tapped (Decline, say); the card's confirm button otherwise."""
        card = {k: v for k, v in checked.card.items() if k != "event_id"}
        card["say"] = f"Nothing was done yet: we talked after this card. Here it is again. Please tap " \
                      f"{button or card['confirm']} to go ahead."
        store.show_card(self.engine, request_id, card)
        return {"card": card}

    def approve_contract(self, request_id: str, actor: str, message: str, token: str | None = None) -> dict:
        checked = gate.check(self.engine, request_id, "approve_contract", message)
        if checked.stale:
            return self.again(request_id, checked)
        if not checked.ok:
            return {"not_done": checked.reason}
        _, first = gate.once(self.engine, request_id, "approve_contract", checked.card["hash"], actor,
                             lambda: store.move(self.engine, request_id, Event.APPROVE_CONTRACT, actor) and
                             {"status": "approved"})
        if not first:
            return {"card": store.get(self.engine, request_id).get("card")}
        return self.model_card(request_id, actor, token)

    # --- step 3: the dbt model and its preview -------------------------------------------------------------------

    def model_card(self, request_id: str, actor: str, token: str | None = None, changed: str = "",
                   what_changed: list[str] | None = None, new_checks: list[str] | None = None,
                   contract_files: list[dict] | None = None) -> dict:
        request = store.get(self.engine, request_id)
        if request["state"] not in (State.MODEL_GENERATING, State.PREVIEW_FAILED):
            return {"problems": [f"The model can't be generated now: the request is {request['state']}."]}
        details = request["details"]
        product = self.product(details)
        paths = self.paths(product)
        approved = store.latest_version(self.engine, request_id, "contract")
        sql = kpi.render(product["kpi"], details["tables"])
        project = self.runner.fetch(product["dbt_project"])
        try:
            folder = self.prepare(request_id, product, project, approved["artifacts"] | {paths["sql"]: sql})
        except RuntimeError as error:
            return {"problems": [str(error)]}
        yml = (folder / paths["yml"]).read_text() if (folder / paths["yml"]).exists() else ""
        if request["state"] == State.MODEL_GENERATING:
            store.move(self.engine, request_id, Event.MODEL_GENERATED, actor)
        else:
            store.move(self.engine, request_id, Event.RETRY, actor)
        columns = kpi.output_columns(product["kpi"], details["tables"])
        try:
            preview = self.runner.preview(folder, product["gold"], product["kpi"], columns, token, product["quality"],
                                          product.get("version_n"))
        except Exception as error:   # noqa: BLE001, shown to the user; they can retry or edit
            store.move(self.engine, request_id, Event.PREVIEW_FAILED, actor, data={"error": str(error)[:500]})
            return {"problems": [f"The preview didn't run: {error}"]}
        store.move(self.engine, request_id, Event.PREVIEW_DONE, actor)
        store.update_details(self.engine, request_id, actor,
                             details=store.get(self.engine, request_id)["details"] | {"main_sha": repo.head()})
        artifacts = {paths["sql"]: sql, paths["yml"]: yml}
        saved = store.save_version(self.engine, request_id, "model", artifacts, preview["checks"])
        spec = product["kpi"]
        check_name = lambda name: self.check_words(product, name)
        card = {"kind": "model", "type": "model", **saved, "confirm": "Approve model", "decline": "Decline",
                "change": "Request changes",
                "say": f"Here's a preview of **{product['title']}** from your live data. Nothing is saved yet.\n\n"
                       "- Check the numbers and the quality checks below.\n"
                       "- If something should change, choose **Request changes**.\n\n"
                       "When it looks right, approve it and I'll build it and send it for approval.",
                "title": product["title"], "gold": product["gold"],
                "preview": {key: preview[key] for key in ("columns", "rows", "hidden")},
                "checks": [{"name": check_name(c["name"]), "passed": c["passed"],
                            **({"new": True} if check_name(c["name"]) in (new_checks or []) else {})}
                           for c in preview["checks"]],
                "files": [{"path": paths["sql"], "text": sql}, {"path": paths["yml"], "text": yml},
                          *(contract_files or [])],
                "technical": [{"label": "Table", "value": product["gold"]},
                              {"label": "dbt project", "value": product["dbt_project"]}],
                "note": "A preview from the real data. Nothing is saved until you approve.",
                "changed": changed}
        if what_changed:
            card["what_changed"] = what_changed
            card["say"] = (f"I've updated **{product['title']}** (version {card['number']}).\n\n"
                           + "\n".join(f"- {line}" for line in what_changed)
                           + "\n\nThe new results are below, with the change marked. Please review them, then "
                             "approve.")
        elif changed:
            card["say"] = f"Done. {changed} Here are the updated results. Please check them, then approve."
        store.show_card(self.engine, request_id, card)
        return {"card": card}

    def request_model_change(self, request_id: str, actor: str, rules: list[dict] | None = None,
                             token: str | None = None, remove: list[dict] | None = None) -> dict:
        """Checks asked for at the results step ("Request changes"): rules to add (kpi.RULES), and extra checks to
        remove. They go into the contract (a new version, saved without a card) and become dbt tests; the results
        card comes back with them. The checks that come with the measure itself can't be removed: every row's key
        (dbt Labs' testing guidance: always test a primary key), and a ratio's own rules. Counts against the edit cap
        for this step."""
        rules, remove = rules or [], remove or []
        request = store.get(self.engine, request_id)
        if request["state"] != State.MODEL_REVIEW:
            return {"problems": [f"Changes can be asked for while the results are on screen; the request is "
                                 f"{request['state']}."]}
        if not rules and not remove:
            return {"problems": ["Nothing to change: say which check to add or remove."]}
        details = deepcopy(request["details"])
        columns = kpi.output_columns(details["kpi"], details["tables"])
        problems = kpi.check_rules(rules, columns)
        extra = details.get("quality", [])
        same = lambda a, b: (a["rule"], a.get("column")) == (b["rule"], b.get("column"))
        for gone in remove:
            column = gone.get("column")
            if gone.get("rule") in ("not_null", "unique") and columns.get(column, {}).get("key"):
                keys = joined([plain(k) for k, c in columns.items() if c.get("key")])
                problems.append(f"The check that every row has a {plain(column)} can't be removed: {keys} is what "
                                f"identifies each row, so it's required. Say so plainly; nothing changed.")
            elif not any(same(r, gone) for r in extra):
                listed = "; ".join(kpi.rule_text(r) for r in extra) or "none"
                problems.append(f"There's no extra check \"{gone.get('rule')} on {column}\" to remove. Extra checks "
                                f"added at this step: {listed}. The other checks come with the measure and stay. "
                                "Say so plainly; nothing changed.")
        if problems:
            return {"problems": problems}
        kept = [r for r in extra if not any(same(r, n) for n in rules + remove)]
        details["quality"] = kept + [{k: v for k, v in r.items() if v is not None} for r in rules]
        moved = store.move(self.engine, request_id, Event.EDIT, actor, changes={"details": details},
                           data={"changed": ["quality"], "rules": rules, "removed": remove})
        if moved["state"] == State.CAP_REACHED:
            return {"problems": ["That's the third change at this step. Ask the user to start over or hand this to a "
                                 "data engineer, with those two as buttons."], "cap_reached": True}
        saved = self.contract_card(request_id, actor, show=False)
        if saved.get("problems"):
            return saved
        added = [kpi.rule_text(r) for r in rules]
        dropped = [kpi.rule_text(r) for r in extra if any(same(r, g) for g in remove)]
        what = ([f"Added check: {text}" for text in added] + [f"Removed check: {text}" for text in dropped]
                + ["The data contract was updated to match (see Technical details)."])
        contract_files = [f for f in saved["saved"].get("files", []) if f["path"].endswith(".odcs.yaml")]
        return self.model_card(request_id, actor, token, what_changed=what, new_checks=added,
                               contract_files=contract_files)

    # --- edits, decline, the cap -------------------------------------------------------------------------------

    def edit(self, request_id: str, actor: str, changes: dict) -> dict:
        """A change to the output or the KPI while a card is on screen: a new contract version (the model is made
        from the contract, so a change during model review goes back to the contract)."""
        request = store.get(self.engine, request_id)
        if request["state"] in (State.MODEL_REVIEW, State.PREVIEW_FAILED, State.DEV_BUILD_FAILED):
            if request["state"] == State.MODEL_REVIEW:
                store.move(self.engine, request_id, Event.BACK_TO_CONTRACT, actor)
            else:
                return {"problems": ["Decline this request and start a new one to change it now."]}
            request = store.get(self.engine, request_id)
        if request["state"] != State.CONTRACT_REVIEW:
            return {"problems": [f"Nothing to edit: the request is {request['state']}."]}
        details = deepcopy(request["details"])
        if "kpi" in changes:
            before = details["kpi"]
            if changes["kpi"].get("library") and changes["kpi"]["library"] != before.get("library"):
                return {"problems": ["That's a different KPI, so it would be a different data product. Ask the user "
                                     "whether they'd like to start a new request for it; this one stays as it is."]}
            # the product keeps its name (and so its id and table): a changed measure is a new version of it
            spec = changes["kpi"] | {"domain": details["domain"], "name": before["name"]}
            spec["title"] = before.get("title") or spec.get("title")
            problems = kpi.check(spec, details["tables"])
            if problems:
                return {"problems": problems}
            details["kpi"], details["inputs_used"] = spec, kpi.used_columns(spec)
        problems = lifecycle_problems(changes)
        if problems:
            return {"problems": problems}
        for name in OUTPUT_FIELDS:
            if changes.get(name):
                if name == "refresh" and changes[name] not in REFRESH:
                    return {"problems": [f"Refresh must be one of {', '.join(REFRESH)}."]}
                details.setdefault("output", {})[name] = str(changes[name]).strip()
        before = request["details"].get("output", {})
        labels = {"title": "Name", "owner": "Owner", "purpose": "Purpose", "refresh": "Refresh",
                  "review_every": "Owner review (months)", "retire_on": "Retires"}
        what = [f"{labels[name]}: {before.get(name) or 'not set'} → {details['output'][name]}" for name in OUTPUT_FIELDS
                if changes.get(name) and str(before.get(name) or "") != details["output"][name]]
        if "kpi" in changes:
            what.append(f"How it's calculated: {self.explain(details['kpi'])}")
        moved = store.move(self.engine, request_id, Event.EDIT, actor, changes={"details": details},
                           data={"changed": sorted(changes)})
        if moved["state"] == State.CAP_REACHED:
            return {"problems": ["That's the third edit at this step. Ask the user to start over or hand this to a "
                                 "data engineer, with those two as buttons."], "cap_reached": True}
        return self.contract_card(request_id, actor, what_changed=what or None)

    def decline(self, request_id: str, actor: str, message: str, reason: str | None) -> dict:
        checked = gate.check(self.engine, request_id, "decline", message)
        if checked.stale:
            return self.again(request_id, checked, checked.card["decline"])
        if not checked.ok:
            return {"not_done": checked.reason}
        if not (reason or "").strip():   # the card goes back on screen, so the next tap (with a reason) counts
            store.show_card(self.engine, request_id, {k: v for k, v in checked.card.items() if k != "event_id"})
            return {"problems": ["A decline needs a reason for the record: ask the user to tap Decline again and say "
                                 "why."]}

        def close():
            store.move(self.engine, request_id, Event.DECLINE, actor, data={"reason": reason})
            store.release_claims(self.engine, request_id)
            return {"status": "declined"}

        gate.once(self.engine, request_id, "decline", checked.card["hash"], actor, close, reason=reason)
        card = {"type": "receipt", "title": "Request closed", "tone": "neutral",
                "say": "**Request closed.** Nothing was built, and your reason has been recorded.",
                "rows": [{"label": "Reason", "value": reason}], "links": []}
        return {"card": card}

    def cancel(self, request_id: str, actor: str, reason: str) -> dict:
        """The user chose Cancel request before any card was approved (the data isn't there, say)."""
        request = store.get(self.engine, request_id)
        if request["state"] not in (State.DRAFT, State.CONTRACT_REVIEW, State.LIFECYCLE_REVIEW):
            return {"problems": [f"It can't be cancelled now: the request is {request['state']}."]}
        store.move(self.engine, request_id, Event.CANCEL, actor, data={"reason": reason})
        store.release_claims(self.engine, request_id)
        return {"card": {"type": "receipt", "title": "Request cancelled", "tone": "neutral",
                         "say": "**Request cancelled.** Nothing was built or changed.\n\nYou can start a new data "
                                "product at any time.",
                         "rows": [{"label": "Reason", "value": reason}], "links": []}}

    def start_over(self, request_id: str, actor: str) -> dict:
        store.move(self.engine, request_id, Event.START_OVER, actor)
        store.update_details(self.engine, request_id, actor, edits={}, card=None)
        return {"started_over": True}

    def hand_off(self, request_id: str, actor: str) -> dict:
        store.move(self.engine, request_id, Event.HAND_OFF, actor)
        store.release_claims(self.engine, request_id)
        return {"card": {"type": "receipt", "title": "Handed to a data engineer", "tone": "neutral",
                         "say": "**Handed to a data engineer.** They'll pick this up and contact you.", "rows": [],
                         "links": []}}

    # --- steps 4–5: DEV, then the pull request -----------------------------------------------------------------

    def approve_model(self, request_id: str, actor: str, message: str, token: str | None = None) -> dict:
        checked = gate.check(self.engine, request_id, "approve_model", message)
        if checked.stale:
            return self.again(request_id, checked)
        if not checked.ok:
            return {"not_done": checked.reason}
        outcome, _ = gate.once(self.engine, request_id, "approve_model", checked.card["hash"], actor,
                               lambda: self.deliver(request_id, actor))
        if outcome.get("problems"):   # a step failed: the card comes back, live, and the same tap tries again
            gate.forget(self.engine, request_id, "approve_model", checked.card["hash"])
            return self.try_again(request_id, checked.card, outcome["problems"][0])
        return outcome

    def try_again(self, request_id: str, card: dict, problem: str) -> dict:
        """After a failed final step (the build, GitHub): the card is shown again as a new message with what went
        wrong, so its button is live and one tap tries again from where it stopped."""
        card = {k: v for k, v in card.items() if k != "event_id"}
        card["say"] = f"{problem} Nothing was sent for approval yet. Please tap {card['confirm']} to try again."
        store.show_card(self.engine, request_id, card)
        return {"card": card}

    def deliver(self, request_id: str, actor: str) -> dict:
        """Precheck, DEV build, then the branch, the commit and the pull request. Each step moves the state, so a
        failure stops at a state that says what failed."""
        state = store.get(self.engine, request_id)["state"]
        if state in (State.MODEL_REVIEW, State.PRECHECK):
            if state == State.MODEL_REVIEW:
                store.move(self.engine, request_id, Event.APPROVE_MODEL, actor)
        elif state == State.DEV_BUILD_FAILED:
            store.move(self.engine, request_id, Event.RETRY, actor)
        elif state == State.PR_FAILED:
            store.move(self.engine, request_id, Event.RETRY, actor)
        else:
            return {"problems": [f"It can't be delivered now: the request is {state}."]}
        request = store.get(self.engine, request_id)
        details = request["details"]
        product = self.product(details)
        paths = self.paths(product)
        contract_version = store.latest_version(self.engine, request_id, "contract")
        model_version = store.latest_version(self.engine, request_id, "model")
        files = contract_version["artifacts"] | {paths["sql"]: model_version["artifacts"][paths["sql"]]}

        # precheck: main may have moved since the preview; a pull request may have appeared
        project = self.runner.fetch(product["dbt_project"])
        folder = self.runner.work / "products" / request_id
        if repo.head() != details.get("main_sha") or not folder.exists():
            folder = self.prepare(request_id, product, project, files)
        own = {paths["sql"], paths["yml"], paths["contract"], paths["odps"]} | set(contract_version["artifacts"])
        plan = self.runner.changes(project, folder, own, paths["tests"])
        review = self.review_schema(product)
        dev_table = (f"{self.settings.uc_catalog}.{review}.{product['gold']}" if review
                     else f"{self.settings.gold_schema}.{product['gold']} (local DuckDB)")
        summary = request["external"].get("dev_build", "")
        if request["state"] == State.PRECHECK:
            open_pr = self.open_pr_for(product["id"])
            if plan["conflict"] or open_pr:
                reason = (f"{product['title']} already has a change waiting for approval ({open_pr.split(' ', 1)[-1]})."
                          if open_pr else "Someone changed the same files in the dbt project since the preview "
                          f"({', '.join(plan['conflict'])}).")
                store.move(self.engine, request_id, Event.PRECHECK_FAILED, actor, data={"reason": reason})
                return {"problems": [reason]}
            store.move(self.engine, request_id, Event.PRECHECK_PASSED, actor)

        if store.get(self.engine, request_id)["state"] == State.DEV_BUILD_RUNNING:   # step 4: DEV
            built, summary = self.runner.build(folder, product["gold"], schema=review)
            if not built:
                store.move(self.engine, request_id, Event.DEV_BUILD_FAILED, actor, data={"error": summary})
                return {"problems": [f"The DEV build failed: {summary}"]}
            if review:   # the requester (and the reviewers' group, if set) can query what they're approving
                try:
                    self.share_review_schema(review, [actor, self.settings.review_readers])
                except warehouse.QueryFailed as error:
                    message = f"Built, but the review table couldn't be shared with you: {error}"
                    store.move(self.engine, request_id, Event.DEV_BUILD_FAILED, actor, data={"error": message})
                    return {"problems": [message]}
            pii = [n for n, info in kpi.output_columns(product["kpi"], details["tables"]).items() if info["pii"]]
            if pii and self.settings.dbt_target == "databricks":
                try:
                    self.tag_pii(product["gold"], pii, review)
                except warehouse.QueryFailed as error:   # not marked = not done: the step fails, and can be retried
                    message = f"Built, but the personal-data columns couldn't be marked: {error}"
                    store.move(self.engine, request_id, Event.DEV_BUILD_FAILED, actor, data={"error": message})
                    return {"problems": [message]}
            store.move(self.engine, request_id, Event.DEV_BUILD_SUCCEEDED, actor, data={"dbt": summary},
                       changes={"external": request["external"] | {"dev_build": summary, "dev_table": dev_table,
                                                                   "review_schema": review}})
            store.move(self.engine, request_id, Event.PR_REQUESTED, actor)

        # step 5: the branch, one commit, the pull request
        branch = f"dp/{product['id']}-{uuid4().hex[:4]}"
        prefix = product["dbt_project"]
        try:
            repo.new_branch(branch)
            repo.commit(branch, {f"{prefix}/{path}": text for path, text in plan["files"].items()} |
                        {f"{prefix}/{path}": None for path in plan["remove"]},
                        f"{product['gold']} v{self.version_of(contract_version)}: data product {product['id']}")
            pull = repo.raise_pull_request(branch, f"{product['gold']} v{self.version_of(contract_version)}: data "
                                                   f"product {product['id']}",
                                           self.description(product, details, plan, model_version, dev_table,
                                                            summary, actor, branch, contract_version))
        except RuntimeError as error:
            store.move(self.engine, request_id, Event.PR_FAILED, actor, data={"error": str(error)[:500]})
            return {"problems": [f"Built in DEV, but GitHub didn't take the pull request: {error}"]}
        store.move(self.engine, request_id, Event.PR_RAISED, actor,
                   changes={"external": store.get(self.engine, request_id)["external"] | {
                       "branch": branch, "pr_number": pull["number"], "pr_url": pull["url"], "dev_table": dev_table}})
        version = self.version_of(contract_version)
        card = {"type": "receipt", "title": "Sent for approval", "tone": "ok",
                "say": f"**{product['title']}** has been built and tested, and is now with its data product owner for "
                       "approval.\n\n- You can open the review version in Databricks before it's approved.\n"
                       "- Once it's approved, I'll publish it and confirm here.",
                "rows": [{"label": "Data product", "value": product["title"]},
                         {"label": "Version", "value": version},
                         {"label": "Owner", "value": product["owner"]},
                         {"label": "What happens next", "value": "The data product owner reviews it. Once they "
                                                                 "approve, it goes live automatically."}],
                "links": [{"label": "View the review request", "url": pull["url"]}],
                "technical": [{"label": "Review request", "value": f"Pull request #{pull['number']}"},
                              {"label": "Branch", "value": branch},
                              {"label": "Development table", "value": dev_table},
                              {"label": "Build result", "value": f"dbt {summary}"},
                              {"label": "Files", "value": "\n".join(plan["files"])}]}
        return {"card": card}

    # --- after the pull request: approved (merged) or not (closed) ---------------------------------------------

    def review_outcome(self, request: dict):
        """What became of the request's pull request: (PR_MERGED | PR_CLOSED, data), or None while it's open."""
        number = request["external"].get("pr_number")
        if not number:
            return None
        pull = repo.pull_request(number)
        if pull["merged"]:
            return Event.PR_MERGED, {"pr_number": number, "merged_at": pull["merged_at"]}
        if pull["state"] == "closed":
            return Event.PR_CLOSED, {"pr_number": number}
        return None

    def deployed(self, request: dict):
        """After the merge: (PROD_DEPLOYED | PROD_DEPLOY_FAILED, data) once gold has been brought in line with main
        (gold_sync.py), else None. A removal, or a laptop (no gold to build), is done at once."""
        details = request["details"]
        step = (details.get("lifecycle") or {}).get("step")
        if not self.gold.enabled or step:   # a review, retirement or version switch: said in full when it's approved
            return Event.PROD_DEPLOYED, {"gold": "nothing to wait for"}
        product_id = details.get("product_id") or self.product(details)["id"]
        status = self.gold.status.get(product_id)
        if not status or status["state"] not in ("live", "failed"):
            return None
        merged_at = repo.pull_request(request["external"]["pr_number"])["merged_at"] if request["external"].get(
            "pr_number") else None
        if merged_at and status["seen"] < datetime.fromisoformat(merged_at.replace("Z", "+00:00")):
            return None   # the last pass looked at main before the merge
        if status["state"] == "live":
            return Event.PROD_DEPLOYED, {"checks": status.get("checks")}
        return Event.PROD_DEPLOY_FAILED, {"error": status.get("error"), "failing": status.get("failing")}

    def reviewed(self, request_id: str, event: Event) -> None:
        """The approver decided (the data product owner; the data owner for a retirement), and then gold caught up:
        the conversation says what happened at each step, and ends with a way to start the next one. The data
        product is free for other requests again once the review is decided."""
        request = store.get(self.engine, request_id)
        details, external = request["details"], request["external"]
        name = details.get("output", {}).get("title") or request["title"]
        link = [{"label": "View the review", "url": external["pr_url"]}] if external.get("pr_url") else []
        lifecycle = (details.get("lifecycle") or {}).get("step")
        if lifecycle:   # the request's title is the user's words ("Retire TRIR"): the product's own name reads better
            name = re.sub(r"^(Review|Retire|Remove version \d+ of|Switch everyone to version \d+ of)\s+", "", name)
        approver = approver_of(lifecycle)
        builds = self.gold.enabled and not lifecycle   # a new or changed product, which is then built into gold
        where = f"{self.settings.uc_catalog}.{self.settings.gold_schema}"
        settings = details.get("lifecycle") or {}
        if event == Event.PR_MERGED and lifecycle:
            when = day(settings["retire_on"]) if settings.get("retire_on") else None
            days = (date.fromisoformat(settings["retire_on"]) - date.today()).days if when else None
            every = (self.lifecycle.product(details.get("product_id", "")) or {}).get("review_every", 6)
            title, say, rows = {
                "keep": ("Review recorded", f"**{name} stays live.** The data product owner has approved your "
                         f"review.\n\n- Its next review is due in {every} months.", []),
                "deprecate": ("Retiring", f"**{name} is now retiring.** The data owner has approved it.\n\n"
                              f"- It stays available for a {days}-day retention period, until **{when}**.\n"
                              "- Anyone still using it is told it's retiring, so they have time to switch.\n"
                              f"- On or after {when}, choose **Remove** on the Data products page to finish.",
                              [{"label": "Retention period", "value": f"{days} days, until {when}"}]),
                "remove": ("Removed", f"**{name} has been removed.** The data owner has approved it.\n\n"
                           "- It's no longer published or listed as live; its record is kept as retired.\n"
                           "- Its table stays in Databricks until an administrator removes it.", []),
                "promote": ("Switched", f"**Everyone now uses the newer version of {name}.** The data product owner "
                            "has approved the switch.", []),
                "drop_version": ("Older version removed", f"**The older version of {name} has been removed.** The "
                                 "newer version stays live.", []),
            }.get(lifecycle, ("Approved", f"**{name}: the change is approved.**", []))
            card = {"type": "receipt", "title": title, "tone": "ok", "next": "Start a new data product",
                    "say": f"{say}\n\nThis request is complete.",
                    "rows": [{"label": "Data product", "value": name}, *rows], "links": link}
        elif event == Event.PR_MERGED:
            if builds:   # a short note; the card comes when it's live
                store.record_reply(self.engine, request_id,
                                   f"**{name} is approved.** The data product owner has signed it off, and I'm "
                                   "publishing it now. This takes a few minutes; I'll confirm here when it's live.",
                                   None)
                store.release_claims(self.engine, request_id)
                self.drop_review_schema(request)
                return
            card = {"type": "receipt", "title": "Approved", "tone": "ok", "next": "Start a new data product",
                    "say": f"**{name} is approved.** The data product owner has signed it off.\n\nThis request is "
                           "complete.",
                    "rows": [{"label": "Data product", "value": name}], "links": link}
        elif event == Event.PROD_DEPLOYED:
            if not builds:
                return   # said when it was approved
            checks = (self.gold.status.get(details.get("product_id") or self.product(details)["id"]) or {}).get(
                "checks")
            passed = f"All {checks.split(' of ')[-1]} quality checks passed, and" if checks else "It's published, and"
            card = {"type": "receipt", "title": "Live", "tone": "ok", "next": "Start a new data product",
                    "say": f"**{name} is live.** {passed} your team can use it now.\n\nThis request is complete.",
                    "rows": [{"label": "Data product", "value": name},
                             *([{"label": "Quality checks", "value": f"{checks} passed"}] if checks else [])],
                    "technical": [{"label": "Published to", "value": where}],
                    "links": link}
        elif event == Event.PROD_DEPLOY_FAILED:
            status = self.gold.status.get(details.get("product_id") or self.product(details)["id"]) or {}
            failing = ", ".join(plain(f) for f in status.get("failing") or []) or "the build"
            card = {"type": "receipt", "title": "Approved, not yet live", "tone": "neutral",
                    "next": "Start a new data product",
                    "say": f"**{name} is approved, but it couldn't be published yet.**\n\n"
                           f"- What failed: {failing}.\n"
                           "- It's tried again automatically once its files are corrected.\n\n"
                           "Please ask your data engineer to take a look.",
                    "rows": [{"label": "Data product", "value": name},
                             {"label": "What failed", "value": failing}],
                    "technical": [{"label": "Build result", "value": str(status.get("error") or "")}],
                    "links": link}
        else:
            card = {"type": "receipt", "title": "Not approved", "tone": "neutral", "next": "Start a new data product",
                    "say": f"**{name} wasn't approved.** The {approver} closed the review request, so nothing "
                           "changed.\n\nThis request is complete.",
                    "rows": [{"label": "Data product", "value": name}], "links": link}
        store.record_reply(self.engine, request_id, card["say"], card)
        if event in (Event.PR_MERGED, Event.PR_CLOSED):
            store.release_claims(self.engine, request_id)
            self.drop_review_schema(request)

    def check_review(self, request_id: str) -> dict:
        """Looks at the request's pull request now (the page asks when it opens a request that's waiting)."""
        request = store.get(self.engine, request_id)
        if request["state"] in (State.PR_OPEN, State.MERGED):
            look = self.review_outcome if request["state"] == State.PR_OPEN else self.deployed
            try:
                outcome = look(request)
            except RuntimeError:   # GitHub didn't answer: the next look will tell
                outcome = None
            if outcome:
                try:
                    store.move(self.engine, request_id, outcome[0], "reconciler",
                               expected_version=request["row_version"], data=outcome[1])
                    self.reviewed(request_id, outcome[0])
                except store.Conflict:
                    pass   # the background check got there first
        return store.get(self.engine, request_id)

    @staticmethod
    def version_of(contract_version: dict) -> str:
        odps_text = next(text for path, text in contract_version["artifacts"].items() if path.endswith(".odps.yaml"))
        return yaml.safe_load(odps_text)["version"]

    def review_schema(self, product: dict) -> str | None:
        """On Databricks, where the product is built before its pull request: its own review schema
        (review_<domain>_<kpi>), so reviewers can query exactly what they approve without touching the shared gold
        tables. Dropped when the pull request is merged or closed. Locally: none (the product's own DuckDB)."""
        if self.settings.dbt_target != "databricks":
            return None
        name = "review_" + product["id"].replace("-", "_")
        return name if conventions.WORDS.fullmatch(name) else None

    def share_review_schema(self, schema: str, readers: list[str | None]) -> None:
        """The app owns the review schema (it built it), so nobody else can read it until it's shared: read access for
        the requester and, if REVIEW_READERS names one, the reviewers' group. Not shared = not usable for review, so a
        failure stops the step."""
        from databricks.sdk import WorkspaceClient
        client = WorkspaceClient()
        for reader in filter(None, readers):
            if "`" in reader or not re.fullmatch(r"[\w.@+ -]{1,200}", reader):
                raise warehouse.QueryFailed(f"{reader!r} isn't a name that can be granted access safely.")
            warehouse.run(client, self.settings.warehouse_id, seconds=60, what=f"Sharing the review table with {reader}",
                          statement=f"grant use schema, select on schema `{self.settings.uc_catalog}`.{schema} "
                                    f"to `{reader}`")

    def drop_review_schema(self, request: dict) -> None:
        """The review schema, once the pull request is decided: merged (the release process builds the product for
        real) or closed (nothing to keep). The evidence stays in the request's history and the pull request."""
        schema = request["external"].get("review_schema")
        if not schema or not conventions.WORDS.fullmatch(schema) or not schema.startswith("review_"):
            return
        from databricks.sdk import WorkspaceClient
        try:
            WorkspaceClient().schemas.delete(full_name=f"{self.settings.uc_catalog}.{schema}", force=True)
            store.log_event(self.engine, request["id"], "review_schema_dropped", "reconciler", {"schema": schema})
        except Exception as error:   # noqa: BLE001, a leftover schema is tidied later; the request still completes
            log.warning("Couldn't drop review schema %s: %s", schema, error)

    def tag_pii(self, gold: str, columns: list[str], schema: str | None = None) -> None:
        """Marks personal-data columns in the DEV table. Each statement must succeed (warehouse.run raises
        otherwise), so a build is never reported done with its personal data unmarked."""
        from databricks.sdk import WorkspaceClient
        client = WorkspaceClient()
        for column in columns:
            if not (conventions.WORDS.fullmatch(column) and conventions.MODEL.fullmatch(gold)):
                raise warehouse.QueryFailed(f"{gold}.{column} isn't a name that can be tagged safely.")
            warehouse.run(client, self.settings.warehouse_id, catalog=self.settings.uc_catalog, seconds=60,
                          what=f"Marking {column} as personal data",
                          statement=f"alter table `{self.settings.uc_catalog}`.{schema or self.settings.gold_schema}.{gold} alter column {column} "
                                    "set tags ('pii' = 'true')")

    @staticmethod
    def check_words(product: dict, name: str) -> str:
        """A quality check's name in plain words, the same on the results card and in the pull request."""
        spec = product["kpi"]
        grain = joined([plain(g) for g in kpi.grain_names(spec)])
        bottom = plain(spec["denominator"]["name"]) if spec["shape"] == "ratio" else ""
        names = {"has_rows": "The data has rows for this", "grain_unique": f"Each {grain} appears once",
                 "ratio_null_when_no_denominator": f"Left empty when there are no {bottom}",
                 "ratio_not_negative": "Never below zero", "columns_match_contract": "Columns match the contract"}
        if name.startswith("rule_"):
            return kpi.rule_text(product["quality"][int(name.removeprefix("rule_"))])
        if name.endswith("_not_empty"):
            return f"Every row has a {plain(name.removesuffix('_not_empty'))}"
        return names.get(name, name.replace("_", " ").capitalize())

    def description(self, product, details, plan, model_version, dev_table, summary, actor, branch,
                    contract_version) -> str:
        spec = product["kpi"]
        checks = "\n".join(f"- {'✅' if c['passed'] else '❌'} {self.check_words(product, c['name'])}"
                           for c in model_version["checks"])
        passed = sum(1 for c in model_version["checks"] if c["passed"])
        files = lambda paths: "\n".join(f"- [ ] `{product['dbt_project']}/{p}`" for p in paths) or "- none"
        contract_files = [p for p in plan["files"] if p.endswith((".odcs.yaml", ".odps.yaml"))]
        model_files = [p for p in plan["files"] if p not in contract_files]
        origin = ("From the KPI library." if spec.get("library") else
                  "**A custom measure**, not from the KPI library: please check the definition with care.")
        return f"""## {product['title']}

**{product['title']}** is ready for your approval as its data product owner. It has been built and tested, and
{passed} of {len(model_version['checks'])} quality checks passed.

| | |
|---|---|
| What it measures | {spec['definition']} |
| Purpose | {product['purpose']} |
| Owner | {product['owner']} |
| Requested by | {actor} |
| Version | {self.version_of(contract_version)} |

{origin}

### Quality checks

{checks}

### How to approve

1. Check the definition above. To see the numbers, open the review table in Databricks: `{dev_table}`.
2. If it's right, **merge** this pull request. The app then publishes it and runs its checks again.
3. If it isn't, close this pull request and say why: nothing is published.

<details>
<summary>For the data engineer</summary>

**How it's calculated**<br>
{self.describe(spec).replace(chr(10), '<br>')}

| | |
|---|---|
| Data product id | `{product['id']}` in `{product['dbt_project']}` |
| Review build | `{dev_table}` (dbt {summary}) |
| Branch | `{branch}` |

**The contract**
{files(contract_files)}

**The dbt model**
{files(model_files)}

</details>

---
Raised by the Data Product Builder. The app never merges: only the data product owner does.
"""
