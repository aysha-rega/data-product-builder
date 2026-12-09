"""A data product after it's live: the owner's periodic review, and retiring it. In code, like the build (builder.py);
the agent's tools call these, and nothing here uses AI. Every change is a pull request: the app never drops or
deletes anything itself.

  catalogue        the products on main, with where each is in its life (review due, retiring, ...)
  review_card      the owner's review: Keep it (a PR moving the next review date) · Retire it
  retire_card      retiring, in two steps, each a PR:
                     deprecate  status deprecated, a retirement date, dbt deprecation_date (anyone still using it
                                gets a warning); the table stays
                     remove     on or after that date: the model, contract and tests are removed, the product record
                                stays as retired, and retirements/<table>.yml asks CI/CD to archive, then drop, the
                                table in PROD (the app drops nothing)
  approve          the tap on Keep it / Retire data product / Remove data product (through the gate) → the PR

Guidance followed (vendored skills): dbt Labs working-with-dbt-mesh (deprecation_date, retire in stages, check what
depends on it first) and Databricks databricks-unity-catalog (system.access.table_lineage for who reads a table).
"""

import re
from datetime import date, timedelta
from uuid import uuid4

import yaml

from . import gate, store, warehouse
from .engine import contract, repo, versions
from .states import Event, State


def day(iso) -> str:
    from .builder import day as as_words
    return as_words(iso)


def approver_of(step):
    from .builder import approver_of as who
    return who(step)

RETIRE_NOTICE_DAYS = 30     # default time between "retiring" and "can be removed"
DUE_SOON_DAYS = 14          # a review shows as due this long before its date
OVERDUE_DAYS = 30           # and as overdue this long after
STEPS = {"deprecate": "Retire data product", "remove": "Remove data product", "keep": "Keep it",
         "promote": "Switch everyone over", "drop_version": "Remove old version"}


def properties(document: dict) -> dict:
    return {p["property"]: p.get("value") for p in document.get("customProperties", []) if "property" in p}


def set_property(document: dict, name: str, value) -> None:
    kept = [p for p in document.get("customProperties", []) if p.get("property") != name]
    document["customProperties"] = kept + ([{"property": name, "value": value}] if value is not None else [])


def gold_of(document: dict) -> str:
    """The product's model name: its one output port, or, with versions, the port names without _v<n>."""
    names = [port["name"] for port in document.get("outputPorts", [])]
    return re.sub(r"_v\d+$", "", names[0]) if len(names) > 1 else names[0]


def next_patch(version: str) -> str:
    major, minor, patch = (int(part) for part in version.split("."))
    return f"{major}.{minor}.{patch + 1}"


def attention(status: str, review_date: str | None, retirement_date: str | None, today: date) -> str:
    """Where the product is in its life, for the Data products page: ok, review_due, overdue, retiring,
    ready_to_remove or retired."""
    if status == "retired":
        return "retired"
    if status == "deprecated":
        return "ready_to_remove" if retirement_date and date.fromisoformat(retirement_date) <= today else "retiring"
    if not review_date:
        return "review_due"   # made before review dates existed: needs its first review
    due = date.fromisoformat(review_date)
    if due < today - timedelta(days=OVERDUE_DAYS):
        return "overdue"
    return "review_due" if due <= today + timedelta(days=DUE_SOON_DAYS) else "ok"


class Lifecycle:
    def __init__(self, builder):
        self.b = builder

    @property
    def engine(self):
        return self.b.engine

    # --- what's live ---------------------------------------------------------------------------------------------

    def catalogue(self) -> list[dict]:
        found, today = [], date.today()
        for project in repo.projects():
            folder = self.b.runner.fetch(project)
            # each product in its own folder (models/gold/<kpi>/), or, for older ones, data_products/ + models/gold/
            for path in sorted((folder / "models" / "gold").glob("*/*.odps.yaml")) + sorted(
                    (folder / "data_products").glob("*.odps.yaml")):
                document = yaml.safe_load(path.read_text())
                own = path.parent.name != "data_products"
                p = properties(document)
                status = document.get("status") if document.get("status") in ("deprecated", "retired") else "active"
                found.append({"id": document["id"], "title": document.get("name"), "version": document["version"],
                              "owner": document.get("team", {}).get("name"), "dbt_project": project,
                              "purpose": document.get("description", {}).get("purpose"),
                              "gold": gold_of(document), "status": status,
                              "review_every": p.get("reviewEveryMonths") or 6, "review_date": p.get("reviewDate"),
                              "last_reviewed": p.get("lastReviewed"), "retirement_date": p.get("retirementDate"),
                              "attention": attention(status, p.get("reviewDate"), p.get("retirementDate"), today),
                              "folder": str(path.parent.relative_to(folder)) if own else "models/gold",
                              "odps_path": str(path.relative_to(folder)),
                              **self.version_facts(folder, gold_of(document))})
        return found

    @staticmethod
    def version_facts(folder, gold: str) -> dict:
        """A versioned product's versions, which one everyone gets, and when the older one retires."""
        live = versions.live(folder, gold)
        if not live:
            return {"versions": [], "latest_version": None, "old_version_retires": None}
        model = next(m for m in yaml.safe_load(versions.model_yaml(folder, gold).read_text())["models"]
                     if m.get("name") == gold)
        dates = [str(v["deprecation_date"])[:10] for v in model["versions"] if v.get("deprecation_date")]
        return {"versions": live, "latest_version": versions.latest(folder, gold),
                "old_version_retires": min(dates) if dates else None}

    def product(self, product_id: str) -> dict | None:
        return next((p for p in self.catalogue() if p["id"] == product_id), None)

    def usage(self, gold: str) -> str:
        """Who read the table in the last 90 days, from Databricks' lineage system table (as the app)."""
        if self.b.settings.dbt_target != "databricks":
            return "Not available on a laptop (it comes from Databricks' system tables)."
        from databricks.sdk import WorkspaceClient
        try:
            _, rows = warehouse.run(
                WorkspaceClient(), self.b.settings.warehouse_id, seconds=60, what="Reading who uses it",
                statement="select count(distinct created_by), cast(max(event_time) as date) "
                          "from system.access.table_lineage where source_table_full_name = :table "
                          "and event_time >= current_timestamp() - interval 90 days",
                parameters={"table": f"{self.b.settings.uc_catalog}.{self.b.settings.gold_schema}.{gold}"})
        except warehouse.QueryFailed:
            return "Not available in this workspace yet"
        readers, last = (rows[0] if rows else (0, None))
        return (f"{readers} people or jobs read it in the last 90 days, most recently on {last}." if int(readers or 0)
                else "Nobody has read it in the last 90 days.")

    @staticmethod
    def dependents(folder, gold: str) -> list[str]:
        """Other models in the dbt project that build on this one (they'd break if it went)."""
        uses = re.compile(r"ref\(\s*['\"]%s['\"]" % re.escape(gold))
        return sorted(path.stem for path in (folder / "models").rglob("*.sql")
                      if path.stem != gold and not path.stem.startswith(f"{gold}_v") and uses.search(path.read_text()))

    # --- the cards -----------------------------------------------------------------------------------------------

    def _start(self, request_id: str) -> tuple[dict, dict | None, list[str]]:
        """The request and the product it's about, claimed for this request; or the problems."""
        request = store.get(self.engine, request_id)
        if request["state"] not in (State.DRAFT, State.LIFECYCLE_REVIEW):
            return request, None, [f"That can't be done now: the request is {request['state']}."]
        product_id = request["details"].get("product_id")
        product = self.product(product_id) if product_id else None
        if not product:
            return request, None, ["Which data product? This request isn't about one that's live; start it from the "
                                   "Data products page."]
        if store.claim_product(self.engine, request_id, product["id"]):
            return request, None, [f"{product['title']} is already being changed in another request. Say so plainly; "
                                   "they can follow it under My requests. Offer \"Cancel request\"."]
        open_pr = self.b.open_pr_for(product["id"])
        if open_pr:
            return request, None, [f"{product['title']} already has a change waiting for approval "
                                   f"({open_pr.split(' ', 1)[-1]}). Say so plainly and share the link; a new change "
                                   "can start once that one is approved or closed. Offer \"Cancel request\"."]
        return request, product, []

    def _show(self, request_id: str, actor: str, request: dict, product: dict, step: str, card: dict,
              plan: dict, settings: dict) -> dict:
        saved = store.save_version(self.engine, request_id, card["kind"],
                                   {path: text if text is not None else "(removed)" for path, text in plan.items()}, [])
        store.update_details(self.engine, request_id, actor, product_id=product["id"],
                             details=request["details"] | {"lifecycle": {"step": step, **settings}})
        store.move(self.engine, request_id, Event.SHOW_LIFECYCLE, actor)
        card = card | saved | {"confirm": STEPS[step]}
        store.show_card(self.engine, request_id, card)
        return {"card": card}

    def review_card(self, request_id: str, actor: str) -> dict:
        request, product, problems = self._start(request_id)
        if problems:
            return {"problems": problems}
        folder = self.b.runner.fetch(product["dbt_project"])
        plan = self.plan(product, folder, "keep", actor=actor)
        users = self.dependents(folder, product["gold"])
        due = product["review_date"]
        card = {"kind": "review", "type": "review", "decline": "Retire it", "plain_decline": True,
                "title": f"Owner review: {product['title']}",
                "say": f"**{product['title']}** is ready for its owner review.\n\nPlease check how it's used below, "
                       "then choose **Keep it** or **Retire it**.",
                "rows": [{"label": "Purpose", "value": product["purpose"] or "—"},
                         {"label": "Owner", "value": product["owner"] or "—"},
                         {"label": "Version", "value": product["version"]},
                         {"label": "Review due", "value": day(due) if due
                          else "Not reviewed yet"},
                         {"label": "Used", "value": self.usage(product["gold"])},
                         {"label": "Used by other data products", "value": ", ".join(users) if users else "None"},
                         {"label": "If you keep it", "value": f"The next review is due in {product['review_every']} "
                                                              "months. The change goes to the data product owner to approve."}],
                "technical": [{"label": "Data product id", "value": product["id"]},
                              {"label": "Table", "value": product["gold"]},
                              {"label": "Files", "value": "\n".join(plan)}]}
        return self._show(request_id, actor, request, product, "keep", card, plan, {})

    def retire_card(self, request_id: str, actor: str, reason: str, retire_on: str | None = None) -> dict:
        if not (reason or "").strip():
            return {"problems": ["Ask the user, in one sentence, why it's being retired: it's kept in the record."]}
        request, product, problems = self._start(request_id)
        if problems:
            return {"problems": problems}
        today = date.today()
        if product["status"] == "retired":
            return {"problems": [f"{product['title']} is already retired."]}
        if product["status"] == "deprecated":
            if product["attention"] != "ready_to_remove":
                return {"problems": [f"{product['title']} is already retiring: it can be removed from "
                                     f"{day(product['retirement_date'])}. Say so plainly."]}
            step, retire_on = "remove", product["retirement_date"]
        else:
            step = "deprecate"
            try:
                when = date.fromisoformat(retire_on) if retire_on else today + timedelta(days=RETIRE_NOTICE_DAYS)
            except ValueError:
                return {"problems": ["The retire date must be a date like 2027-06-30."]}
            if when <= today:
                return {"problems": ["The retire date must be in the future, so anyone using it has notice."]}
            retire_on = when.isoformat()
        folder = self.b.runner.fetch(product["dbt_project"])
        users = self.dependents(folder, product["gold"])
        if users:
            return {"problems": [f"{product['title']} can't be retired yet: {', '.join(users)} build on it, and they "
                                 "would break. Say so plainly; those need changing first (offer to hand it to a data "
                                 "engineer)."]}
        plan = self.plan(product, folder, step, retire_on=retire_on, reason=reason, actor=actor)
        when = day(retire_on)
        days = (date.fromisoformat(retire_on) - today).days
        next_step = (f"Retiring takes {days} days: a retention period, so anyone still using it has time to move off "
                     f"it. Until {when} it stays available and its users are warned that it's retiring. After that, "
                     "it can be removed (step 2 of 2)." if step == "deprecate" else
                     "Step 2 of 2: it's no longer built or listed as live, and its model, contract and checks are "
                     "removed; its record is kept as retired. Its table stays in gold until an admin removes it.")
        card = {"kind": "retire", "type": "retire", "decline": "Cancel request", "plain_decline": True,
                "title": f"{'Retire' if step == 'deprecate' else 'Remove'}: {product['title']}",
                "say": (f"Here's what retiring **{product['title']}** involves; the details are below.\n\nPlease "
                        "confirm to send it to its data owner for approval, or cancel."
                        if step == "deprecate" else
                        f"**{product['title']}** has completed its retention period and is ready to be removed.\n\n"
                        "Please confirm to send the removal to its data owner for approval, or cancel."),
                "rows": [{"label": "Data product", "value": product["title"]},
                         {"label": "Version", "value": product["version"]},
                         {"label": "Owner", "value": product["owner"] or "—"},
                         {"label": "Why", "value": reason.strip()},
                         {"label": "Approved by", "value": "Data owner"},
                         {"label": "Retention period" if step == "deprecate" else "Retired on",
                          "value": f"{days} days, until {when}" if step == "deprecate" else when},
                         {"label": "Used", "value": self.usage(product["gold"])},
                         {"label": "Used by other data products", "value": "None"},
                         {"label": "What happens", "value": next_step}],
                "technical": [{"label": "Data product id", "value": product["id"]},
                              {"label": "Table", "value": product["gold"]},
                              {"label": "Files", "value": "\n".join(f"{path} (removed)" if text is None else path
                                                                   for path, text in plan.items())}]}
        return self._show(request_id, actor, request, product, step, card, plan,
                          {"retire_on": retire_on, "reason": reason.strip()})

    def version_card(self, request_id: str, actor: str) -> dict:
        """For a product with two versions: switch everyone to the newer one (promote), or remove the older one
        (drop_version). The request's kind says which."""
        request, product, problems = self._start(request_id)
        if problems:
            return {"problems": problems}
        step, live, latest = request["details"]["kind"], product["versions"], product["latest_version"]
        if len(live) < 2:
            return {"problems": [f"{product['title']} has only one version, so there's nothing to switch or remove."]}
        old, new = min(live), max(live)
        if step == "promote" and latest == new:
            return {"problems": [f"Everyone already gets version {new} of {product['title']}."]}
        if step == "drop_version" and latest == old and product["old_version_retires"] and \
                date.fromisoformat(product["old_version_retires"]) > date.today():
            return {"problems": [f"Version {old} is still what everyone gets, until "
                                 f"{day(product['old_version_retires'])}. Say so plainly: "
                                 f"switch everyone to version {new} first (from the Data products page), or wait "
                                 "until then. Offer \"Cancel request\"."]}
        folder = self.b.runner.fetch(product["dbt_project"])
        plan = self.plan(product, folder, step, actor=actor)
        what = (f"Everyone reading {product['title']} gets version {new} from now on. Version {old} stays available "
                f"under its own name until it's removed." if step == "promote" else
                f"Version {old} is removed: its table is archived, then dropped, after approval. Everyone gets "
                f"version {new}.")
        card = {"kind": "version", "type": "retire", "decline": "Cancel request", "plain_decline": True,
                "title": f"{'Switch to version' if step == 'promote' else 'Remove version'} "
                         f"{new if step == 'promote' else old}: {product['title']}",
                "say": f"Here's what this change means for **{product['title']}**; the details are below.\n\n"
                       "Please confirm to send it for approval, or cancel.",
                "rows": [{"label": "Data product", "value": product["title"]},
                         {"label": "Versions", "value": f"{old} and {new}; everyone gets {latest}"},
                         {"label": "Used", "value": self.usage(f"{product['gold']}_v{old}")},
                         {"label": "What happens", "value": what}],
                "technical": [{"label": "Data product id", "value": product["id"]},
                              {"label": "Files", "value": "\n".join(f"{path} (removed)" if text is None else path
                                                                   for path, text in plan.items())}]}
        return self._show(request_id, actor, request, product, step, card, plan, {})

    # --- the files the pull request changes ----------------------------------------------------------------------

    def plan(self, product: dict, folder, step: str, retire_on: str | None = None, reason: str = "",
             actor: str = "") -> dict:
        """{path in the project: new text, or None to delete}. Deterministic from main and the step's settings."""
        gold, today, base = product["gold"], date.today(), product.get("folder") or "models/gold"
        paths = {"odps": product.get("odps_path") or f"data_products/{product['id']}.odps.yaml",
                 "odcs": f"{base}/{gold}.odcs.yaml", "yml": f"{base}/{gold}.yml", "sql": f"{base}/{gold}.sql"}
        documents = {key: yaml.safe_load((folder / path).read_text()) for key, path in paths.items()
                     if key in ("odps", "odcs") and (folder / path).exists()}
        live = versions.live(folder, gold)
        old, new = (min(live), max(live)) if live else (None, None)
        version = next_patch(documents["odps"]["version"])
        changes: dict[str, str | None] = {}
        for key, document in documents.items():
            document["version"] = version
            if step == "keep":
                set_property(document, "reviewDate",
                             _add_months(today, int(product["review_every"])).isoformat())
                set_property(document, "lastReviewed", today.isoformat())
                set_property(document, "lastReviewedBy", actor)
            elif step == "deprecate":
                document["status"] = "deprecated"
                set_property(document, "retirementDate", retire_on)
                set_property(document, "retirementReason", reason)
            elif step == "remove":
                document["status"] = "retired"
                set_property(document, "retiredOn", today.isoformat())
            elif step == "promote":
                set_property(document, "currentVersion", new)
            elif step == "drop_version":
                set_property(document, "currentVersion", new)
                document["outputPorts"] = [p for p in document.get("outputPorts", [])
                                           if p.get("name") != f"{gold}_v{old}"]
            for port in document.get("outputPorts", []):
                port["version"] = version
            changes[paths[key]] = contract.dump(document)
        if step in ("deprecate", "promote", "drop_version") and (folder / paths["yml"]).exists():
            model_yaml = yaml.safe_load((folder / paths["yml"]).read_text())
            for model in model_yaml.get("models", []):
                if model.get("name") != gold:
                    continue
                if step == "deprecate":   # dbt warns every model and job still using it (each version, if any)
                    for target in model.get("versions") or [model]:
                        target["deprecation_date"] = retire_on
                else:   # promote, or drop the old version: everyone gets the newer one
                    model["latest_version"] = new
                    if step == "drop_version":
                        model["versions"] = [v for v in model["versions"] if int(v["v"]) != old]
            changes[paths["yml"]] = yaml.safe_dump(model_yaml, sort_keys=False, allow_unicode=True)
        if step == "drop_version":
            for path in (f"{base}/{gold}_v{old}.sql", f"{base}/{gold}-v{old}.odcs.yaml"):
                if (folder / path).exists():
                    changes[path] = None
            semver = yaml.safe_load((folder / f"{base}/{gold}-v{old}.odcs.yaml").read_text())["version"] \
                if (folder / f"{base}/{gold}-v{old}.odcs.yaml").exists() else ""
            tests = folder / "tests" / "datacontract_cli" / product["id"].replace("-", "_")
            for path in sorted(tests.glob(f"*__{semver.replace('.', '_')}__*")) if semver and tests.exists() else []:
                changes[str(path.relative_to(folder))] = None
            changes[f"retirements/{gold}_v{old}.yml"] = yaml.safe_dump(
                {"table": f"gold.{gold}_v{old}", "data_product": product["id"], "retired_on": today.isoformat(),
                 "requested_by": actor, "archive_first": True,
                 "note": "CI/CD archives this table, then drops it, after merge. The Data Product Builder never drops "
                         "tables."}, sort_keys=False)
        if step == "remove":
            changes.pop(paths["odcs"], None)
            for path in sorted((folder / base).glob(f"{gold}*")):   # every version's files too (not the record)
                if path.stem.split(".")[0].split("-")[0] in (gold, *(f"{gold}_v{v}" for v in live)):
                    changes[str(path.relative_to(folder))] = None
            tests = folder / "tests" / "datacontract_cli" / product["id"].replace("-", "_")
            for path in sorted(tests.rglob("*")) if tests.exists() else []:
                if path.is_file():
                    changes[str(path.relative_to(folder))] = None
            changes[f"retirements/{gold}.yml"] = yaml.safe_dump(
                {"table": f"gold.{gold}", "tables": [f"gold.{gold}_v{v}" for v in live], "data_product": product["id"],
                 "retired_on": today.isoformat(),
                 "retire_date": retire_on, "reason": reason, "requested_by": actor, "archive_first": True,
                 "note": "CI/CD archives this table (deep clone into the archive schema), then drops it, after merge. "
                         "The Data Product Builder never drops tables."}, sort_keys=False)
        return changes

    # --- the tap → the pull request -----------------------------------------------------------------------------

    def approve(self, request_id: str, actor: str, message: str, action: str) -> dict:
        checked = gate.check(self.engine, request_id, action, message)
        if checked.stale:
            return self.b.again(request_id, checked)
        if not checked.ok:
            return {"not_done": checked.reason}
        outcome, _ = gate.once(self.engine, request_id, action, checked.card["hash"], actor,
                               lambda: self.deliver(request_id, actor))
        if outcome.get("problems"):   # GitHub failed: the card comes back, live, and the same tap tries again
            gate.forget(self.engine, request_id, action, checked.card["hash"])
            return self.b.try_again(request_id, checked.card, outcome["problems"][0])
        return outcome

    def deliver(self, request_id: str, actor: str) -> dict:
        request = store.get(self.engine, request_id)
        if request["state"] == State.LIFECYCLE_REVIEW:
            store.move(self.engine, request_id, Event.APPROVE_LIFECYCLE, actor)
        elif request["state"] == State.PR_FAILED:
            store.move(self.engine, request_id, Event.RETRY, actor)
        else:
            return {"problems": [f"It can't be sent now: the request is {request['state']}."]}
        settings = request["details"]["lifecycle"]
        step = settings["step"]
        product = self.product(request["details"]["product_id"])
        folder = self.b.runner.fetch(product["dbt_project"])
        plan = self.plan(product, folder, step, retire_on=settings.get("retire_on"),
                         reason=settings.get("reason", ""), actor=actor)
        when = settings.get("retire_on")
        versions_live = product.get("versions") or [None]
        title = {"keep": f"Owner review: keep {product['title']}",
                 "deprecate": f"Retire {product['title']} on {when} (step 1 of 2: deprecate)",
                 "remove": f"Remove {product['title']} (step 2 of 2)",
                 "promote": f"Switch {product['title']} to version {max(versions_live) if versions_live[0] else ''}",
                 "drop_version": f"Remove version {min(versions_live) if versions_live[0] else ''} of "
                                 f"{product['title']}"}[step]
        branch = f"dp/{product['id']}-{step}-{uuid4().hex[:4]}"
        prefix = product["dbt_project"]
        try:
            repo.new_branch(branch)
            repo.commit(branch, {f"{prefix}/{path}": text for path, text in plan.items()}, title)
            pull = repo.raise_pull_request(branch, title, self.description(product, step, settings, plan, actor))
        except RuntimeError as error:
            store.move(self.engine, request_id, Event.PR_FAILED, actor, data={"error": str(error)[:500]})
            return {"problems": [f"GitHub didn't take the change: {error}"]}
        store.move(self.engine, request_id, Event.PR_RAISED, actor,
                   changes={"external": request["external"] | {"branch": branch, "pr_number": pull["number"],
                                                               "pr_url": pull["url"]}})
        what = {"keep": f"Your review of {product['title']}", "deprecate": f"The retirement of {product['title']}",
                "remove": f"The removal of {product['title']}",
                "promote": f"The switch to the newer version of {product['title']}",
                "drop_version": f"The removal of {product['title']}'s older version"}[step]
        return {"card": {"type": "receipt", "title": "Sent for approval", "tone": "ok",
                         "say": f"**Sent for approval.** {what} is now with its {approver_of(step)}.\n\nOnce "
                                "they approve it, it takes effect and I'll confirm here.",
                         "rows": [{"label": "Data product", "value": product["title"]},
                                  {"label": "Approved by", "value": approver_of(step).capitalize()},
                                  {"label": "What happens next", "value": f"The {approver_of(step)} reviews it. Once "
                                                                          "they approve, it takes effect."}],
                         "links": [{"label": "View the review request", "url": pull["url"]}],
                         "technical": [{"label": "Review request", "value": f"Pull request #{pull['number']}"},
                                       {"label": "Branch", "value": branch},
                                       {"label": "Files", "value": "\n".join(plan)}]}}

    @staticmethod
    def description(product: dict, step: str, settings: dict, plan: dict, actor: str) -> str:
        files = "\n".join(f"- [ ] `{product['dbt_project']}/{path}`{' (removed)' if text is None else ''}"
                          for path, text in plan.items())
        when = day(settings["retire_on"]) if settings.get("retire_on") else ""
        title = product["title"]
        what = {
            "promote": (f"**Everyone will use the newer version of {title}.** The older version stays available by its "
                        "own name until it's removed.", "`latest_version` moves; the latest-version view follows."),
            "drop_version": (f"**The older version of {title} will be removed.** Its notice period has passed; the newer "
                             "version stays live.", "The version's files are removed; its table stays for an admin."),
            "keep": (f"**{title} stays live.** Its owner has reviewed it, and its next review date moves forward.",
                     "Only the review dates in the product description change."),
            "deprecate": (f"**{title} will start retiring.** It stays available for a 30-day retention period, until "
                          f"**{when}**, and anyone still using it is told it's retiring.",
                          "Status becomes `deprecated`; dbt's `deprecation_date` warns anyone still using the model."),
            "remove": (f"**{title} will be removed.** Its retention period has passed. It will no longer be published or "
                       "listed as live; its record is kept as retired, and its table stays until an admin removes it.",
                       "The model, contract and checks are removed; the product description keeps status `retired`."),
        }[step]
        reason = f"\n\n**Why:** {settings['reason']}" if settings.get("reason") else ""
        return (f"## {title}\n\n{what[0]}{reason}\n\nRequested by {actor}.\n\n### How to approve\n\n"
                f"As its {approver_of(step)}, check the change above, then **merge** this pull request. To turn it "
                "down, close it and say why: nothing changes.\n\n<details>\n<summary>For the data engineer</summary>"
                f"\n\n{what[1]}\n\n{files}\n\n</details>\n\n---\nRaised by the Data Product Builder. The app "
                "never merges: only the approver does.")


def _add_months(day: date, months: int) -> date:
    from .builder import add_months
    return add_months(day, months)
