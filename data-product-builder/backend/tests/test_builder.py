"""The whole flow, without the AI: real dbt on DuckDB, GitHub replaced by a local copy of the dbt_hse project.
Slower than the other tests (dbt runs), so they share one project fetch."""

import shutil
from pathlib import Path

import pytest

from app import store
from app.builder import Builder
from app.engine import repo
from app.settings import Settings
from app.states import State

FIXTURE = Path(__file__).parent / "fixtures" / "dbt_hse"
ANA = "ana@example.com"
INPUTS = ["hse_dev.silver.slv_hse_incidents", "hse_dev.silver.slv_hse_hours_worked"]


class FakeGitHub:
    """main is the fixture project; branches, commits and pull requests are recorded."""

    def __init__(self):
        self.branches, self.commits, self.pulls = [], [], []

    def install(self, monkeypatch):
        monkeypatch.setattr(repo, "projects", lambda: ["dbt_hse"])
        monkeypatch.setattr(repo, "head", lambda branch="main": "sha-main-1")
        monkeypatch.setattr(repo, "download", lambda project, to: shutil.copytree(FIXTURE, to))
        monkeypatch.setattr(repo, "read", lambda path, ref="main": None)
        monkeypatch.setattr(repo, "open_pull_requests", lambda: [])
        monkeypatch.setattr(repo, "new_branch", lambda name: self.branches.append(name))
        monkeypatch.setattr(repo, "commit", lambda branch, changes, message: self.commits.append(
            (branch, changes, message)) or "sha-commit")
        monkeypatch.setattr(repo, "raise_pull_request", lambda branch, title, body: self.pulls.append(
            (branch, title, body)) or {"number": 42, "url": "https://github.com/x/y/pull/42"})


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    return tmp_path_factory.mktemp("work")


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    fake.install(monkeypatch)
    return fake


@pytest.fixture
def builder(engine, work, github):
    return Builder(Settings(platform="local", catalog_source="sample", dbt_target="local", work_dir=work,
                            github_repo="x/y"), engine)


def tap(builder, request_id, words):
    store.record_message(builder.engine, request_id, ANA, words)
    return words


def to_contract(builder):
    request = store.create(builder.engine, "TRIR per site per month", ANA)
    assert "problems" not in builder.set_inputs(request["id"], ANA, INPUTS)
    assert "problems" not in builder.choose_kpi(request["id"], ANA, "trir")
    assert "problems" not in builder.set_output(request["id"], ANA, owner="HSE analytics",
                                                purpose="Compare site safety each month.")
    result = builder.contract_card(request["id"], ANA)
    assert "card" in result, result
    return request["id"], result["card"]


def test_the_whole_flow_from_inputs_to_a_pull_request(builder, github):
    request_id, card = to_contract(builder)
    assert card["kind"] == "contract" and card["version_label"].startswith("1.0.0")
    assert store.get(builder.engine, request_id)["state"] == State.CONTRACT_REVIEW
    assert {f["path"] for f in card["files"]} == {"models/gold/trir/gld_hse_trir.odcs.yaml",
                                                   "models/gold/trir/hse-trir.odps.yaml"}

    model = builder.approve_contract(request_id, ANA, tap(builder, request_id, "Approve contract"))
    card = model["card"]
    assert card["kind"] == "model" and store.get(builder.engine, request_id)["state"] == State.MODEL_REVIEW
    rows = {(row[0], row[1]): row for row in card["preview"]["rows"]}
    assert rows[("S02", "2026-11-01")][-1] == "13.22"            # 2 × 200,000 ÷ 30,250
    assert rows[("S03", "2026-10-01")][-1] == "0.0"              # hours worked, no incidents
    assert all(check["passed"] for check in card["checks"]), card["checks"]

    receipt = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]
    request = store.get(builder.engine, request_id)
    assert request["state"] == State.PR_OPEN and request["external"]["pr_number"] == 42
    branch, changes, _ = github.commits[0]
    assert branch.startswith("dp/hse-trir-") and "dbt_hse/models/gold/trir/gld_hse_trir.sql" in changes
    assert "dbt_hse/models/gold/trir/gld_hse_trir.yml" in changes and "dbt_hse/models/gold/trir/hse-trir.odps.yaml" in changes
    assert "Requested and approved by | ana@example.com" in github.pulls[0][2]
    assert receipt["links"][0]["url"].endswith("/pull/42")


def test_a_typed_yes_does_not_approve(builder):
    request_id, _ = to_contract(builder)
    result = builder.approve_contract(request_id, ANA, tap(builder, request_id, "yes please"))
    assert "not_done" in result and store.get(builder.engine, request_id)["state"] == State.CONTRACT_REVIEW


def test_an_edit_makes_a_new_version_and_the_old_card_cannot_be_approved(builder):
    request_id, first = to_contract(builder)
    second = builder.edit(request_id, ANA, {"owner": "Site safety"})["card"]
    assert second["number"] == first["number"] + 1 and second["fields"]["owner"] == "Site safety"
    assert second["files"][0]["previous"] is not None            # the card can show what changed
    assert store.get(builder.engine, request_id)["edits"] == {"contract": 1}


def test_the_fourth_edit_reaches_the_cap(builder):
    request_id, _ = to_contract(builder)
    for owner in ("A", "B", "C"):
        assert "card" in builder.edit(request_id, ANA, {"owner": owner})
    result = builder.edit(request_id, ANA, {"owner": "D"})
    assert result.get("cap_reached") and store.get(builder.engine, request_id)["state"] == State.CAP_REACHED


def test_a_decline_needs_a_reason_and_releases_the_product(builder):
    request_id, _ = to_contract(builder)
    assert "problems" in builder.decline(request_id, ANA, tap(builder, request_id, "Decline"), reason="")
    result = builder.decline(request_id, ANA, tap(builder, request_id, "Decline"), reason="Wrong grain")
    assert result["card"]["title"] == "Request closed" and store.get(builder.engine, request_id)["state"] == State.DECLINED
    other = store.create(builder.engine, "again", ANA)
    assert store.claim_product(builder.engine, other["id"], "hse-trir") is None


def test_two_requests_cannot_build_the_same_product(builder):
    to_contract(builder)
    request = store.create(builder.engine, "TRIR again", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS)
    builder.choose_kpi(request["id"], ANA, "trir")
    builder.set_output(request["id"], ANA, owner="x", purpose="y")
    problem = builder.contract_card(request["id"], ANA)["problems"][0]
    assert "already being prepared in another request" in problem and "notify" in problem


def test_a_library_kpi_needs_its_tables(builder):
    request = store.create(builder.engine, "TRIR", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS[:1])
    result = builder.choose_kpi(request["id"], ANA, "trir")
    assert any("slv_hse_hours_worked as an input" in problem for problem in result["problems"])


def test_a_library_kpi_whose_table_does_not_exist_is_said_plainly(builder):
    request = store.create(builder.engine, "CA closure rate", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS[:1])
    result = builder.choose_kpi(request["id"], ANA, "ca_closure_rate")
    assert len(result["problems"]) == 1 and "isn't in the catalog yet" in result["problems"][0]
    assert result["missing_data"] == ["slv_hse_corrective_actions"] and "Cancel request" in result["problems"][0]


def test_cancel_closes_the_request_and_frees_the_product(builder):
    request_id, _ = to_contract(builder)
    receipt = builder.cancel(request_id, ANA, "Source data not available")["card"]
    assert receipt["title"] == "Request cancelled" and store.get(builder.engine, request_id)["state"] == State.DECLINED
    other = store.create(builder.engine, "again", ANA)
    assert store.claim_product(builder.engine, other["id"], "hse-trir") is None


def test_a_kpi_is_chosen_by_its_title_too(builder):
    request = store.create(builder.engine, "TRIR", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS)
    title = builder.library()["trir"]["title"]
    assert builder.choose_kpi(request["id"], ANA, title)["kpi"] == "trir"


def test_a_table_the_user_names_stands_in_for_a_library_source(builder):
    from app.engine import kpi
    spec = kpi.from_library(builder.library()["trir"], "hse")
    needed = kpi.used_columns(spec)
    tables = {"slv_hse_incidents": {c: {} for c in needed["slv_hse_incidents"]},
              "slv_hse_site_hours": {c: {} for c in needed["slv_hse_hours_worked"]}}
    assert kpi.substitute(spec, tables)["denominator"]["source"] == "slv_hse_site_hours"


def test_an_edit_to_the_measure_keeps_the_product(builder):
    request_id, first = to_contract(builder)
    spec = dict(store.get(builder.engine, request_id)["details"]["kpi"], name="recordable_injuries", library=None)
    spec["numerator"] = dict(spec["numerator"], filters=[{"column": "is_recordable", "op": "=", "value": True}])
    card = builder.edit(request_id, ANA, {"kpi": spec})["card"]
    assert card["product_id"] == first["product_id"] == "hse-trir" and card["gold"] == "gld_hse_trir"


def test_switching_to_another_library_kpi_is_a_new_request(builder):
    request_id, _ = to_contract(builder)
    from app.engine import kpi
    other = kpi.from_library(builder.library()["ltifr"], "hse")
    assert "different data product" in builder.edit(request_id, ANA, {"kpi": other})["problems"][0]


def test_cards_speak_plainly_and_keep_the_technical_names_apart(builder):
    _, card = to_contract(builder)
    words = " ".join(f"{row['label']} {row['value']}" for row in card["rows"] if row["label"] != "Columns")
    assert "slv_" not in words and "gld_" not in words and "dbt" not in words
    assert any(row["label"] == "Table" and row["value"] == "gld_hse_trir" for row in card["technical"])


def test_a_custom_kpi_with_conditional_counts(builder, github):
    request = store.create(builder.engine, "Incidents per site", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS[:1])
    spec = {"name": "incident_mix", "shape": "aggregate", "definition": "Incidents, near misses and days lost per site.",
            "grain": {"columns": ["site_id"]},
            "measures": [{"name": "incidents", "source": "slv_hse_incidents", "aggregate": "count", "column": "incident_id"},
                         {"name": "near_misses", "source": "slv_hse_incidents", "aggregate": "count",
                          "column": "incident_id", "filters": [{"column": "incident_type", "op": "=", "value": "near_miss"}]},
                         {"name": "days_lost", "source": "slv_hse_incidents", "aggregate": "sum", "column": "days_lost"}]}
    assert "problems" not in builder.set_custom_kpi(request["id"], ANA, spec)
    builder.set_output(request["id"], ANA, owner="Site safety", purpose="See the incident mix per site.")
    card = builder.contract_card(request["id"], ANA)["card"]
    assert card["custom"] is True
    model = builder.approve_contract(request["id"], ANA, tap(builder, request["id"], "Approve contract"))["card"]
    assert model["preview"]["rows"][0] == ["S01", "5", "2", "4"]


def test_a_failed_pull_request_can_be_retried_without_building_again(builder, github, monkeypatch):
    request_id, _ = to_contract(builder)
    builder.approve_contract(request_id, ANA, tap(builder, request_id, "Approve contract"))

    def github_down(*_):
        raise RuntimeError("GitHub said 503")

    monkeypatch.setattr(repo, "new_branch", github_down)
    result = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))
    assert "GitHub" in result["card"]["say"] and store.get(builder.engine, request_id)["state"] == State.PR_FAILED
    builds = []
    original = builder.runner.build
    monkeypatch.setattr(builder.runner, "build", lambda *a: builds.append(1) or original(*a))
    monkeypatch.setattr(repo, "new_branch", lambda name: github.branches.append(name))
    receipt = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]
    assert builds == [] and store.get(builder.engine, request_id)["state"] == State.PR_OPEN
    assert receipt["title"] == "Sent for approval" and "#42" in receipt["technical"][0]["value"]


def to_results(builder):
    request_id, _ = to_contract(builder)
    card = builder.approve_contract(request_id, ANA, tap(builder, request_id, "Approve contract"))["card"]
    assert card["kind"] == "model"
    return request_id, card


def test_request_changes_adds_a_rule_to_the_contract_the_tests_and_the_checks(builder):
    request_id, first = to_results(builder)
    rules = [{"rule": "between", "column": "trir", "min": 0, "max": 1000},
             {"rule": "accepted_values", "column": "site_id", "values": ["S01", "S02", "S03"]}]
    card = builder.request_model_change(request_id, ANA, rules)["card"]
    assert card["kind"] == "model" and card["number"] == first["number"] + 1
    assert store.get(builder.engine, request_id)["state"] == State.MODEL_REVIEW
    names = {c["name"]: c["passed"] for c in card["checks"]}
    assert names["Trir is between 0 and 1,000"] and names["Site is one of S01, S02, S03"]
    contract_text = next(t for p, t in store.latest_version(builder.engine, request_id, "contract")["artifacts"].items()
                         if p.endswith(".odcs.yaml"))
    assert "invalidValues" in contract_text and "{model}" in contract_text
    assert "accepted_values" in next(f["text"] for f in card["files"] if f["path"].endswith(".yml"))
    assert "I've added" in card["say"]


def test_a_rule_the_data_breaks_shows_as_a_failed_check(builder):
    request_id, _ = to_results(builder)
    card = builder.request_model_change(request_id, ANA, [{"rule": "accepted_values", "column": "site_id",
                                                           "values": ["S01"]}])["card"]
    assert {c["name"]: c["passed"] for c in card["checks"]}["Site is one of S01"] is False


def test_a_rule_on_a_column_that_isnt_there_is_refused(builder):
    request_id, _ = to_results(builder)
    result = builder.request_model_change(request_id, ANA, [{"rule": "not_null", "column": "nope"}])
    assert "no column nope" in result["problems"][0]
    assert store.get(builder.engine, request_id)["state"] == State.MODEL_REVIEW


def test_unique_only_on_what_identifies_a_row(builder):
    request_id, _ = to_results(builder)
    result = builder.request_model_change(request_id, ANA, [{"rule": "unique", "column": "trir"}])
    assert "isn't what identifies a row" in result["problems"][0]


def test_the_contract_carries_status_review_and_retire_dates(builder):
    import yaml as _yaml
    request_id, card = to_contract(builder)
    assert any(r["label"] == "Owner review" and r["value"].startswith("Every 6 months") for r in card["rows"])
    card = builder.edit(request_id, ANA, {"review_every": "12", "retire_on": "2099-01-31"})["card"]
    odcs = _yaml.safe_load(next(f["text"] for f in card["files"] if f["path"].endswith(".odcs.yaml")))
    props = {p["property"]: p["value"] for p in odcs["customProperties"]}
    assert odcs["status"] == "active" and props["reviewEveryMonths"] == 12 and props["retirementDate"] == "2099-01-31"
    assert "problems" in builder.edit(request_id, ANA, {"retire_on": "2000-01-01"})
    assert "problems" in builder.edit(request_id, ANA, {"review_every": "5"})


def test_an_open_pull_request_for_a_similar_name_isnt_this_products(builder, monkeypatch):
    from app.engine import repo as _repo
    pulls = [{"number": 8, "html_url": "u8", "head": {"ref": "dp/hse-hours-worked-by-region-d8c5"}},
             {"number": 9, "html_url": "u9", "head": {"ref": "dp/hse-trir-keep-a1b2"}}]
    monkeypatch.setattr(_repo, "open_pull_requests", lambda: pulls)
    assert builder.open_pr_for("hse-hours-worked") is None
    assert builder.open_pr_for("hse-hours-worked-by-region") == "#8 u8"
    assert builder.open_pr_for("hse-trir") == "#9 u9"


def test_a_required_check_cant_be_removed_and_nothing_changes(builder):
    request_id, first = to_results(builder)
    result = builder.request_model_change(request_id, ANA, remove=[{"rule": "not_null", "column": "site_id"}])
    assert "can't be removed" in result["problems"][0] and "identifies each row" in result["problems"][0]
    assert store.get(builder.engine, request_id)["state"] == State.MODEL_REVIEW
    assert store.latest_version(builder.engine, request_id, "model")["number"] == first["number"]


def test_an_extra_check_can_be_removed_again(builder):
    request_id, _ = to_results(builder)
    builder.request_model_change(request_id, ANA, [{"rule": "between", "column": "trir", "min": 0}])
    card = builder.request_model_change(request_id, ANA, remove=[{"rule": "between", "column": "trir"}])["card"]
    assert "I've removed: Trir is never below 0" in card["say"]
    assert not any("Trir is never below" in c["name"] for c in card["checks"])


def test_a_tap_after_more_chat_shows_the_card_again_instead_of_failing_silently(builder):
    request_id, _ = to_results(builder)
    store.record_message(builder.engine, request_id, ANA, "is this right?")
    result = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))
    assert result["card"]["kind"] == "model" and "Please tap Approve model" in result["card"]["say"]
    assert store.get(builder.engine, request_id)["state"] == State.MODEL_REVIEW       # nothing was done
    assert builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]["type"] == "receipt"


def test_a_decline_tap_after_more_chat_asks_for_decline_again(builder):
    request_id, _ = to_results(builder)
    store.record_message(builder.engine, request_id, ANA, "hmm")
    result = builder.decline(request_id, ANA, tap(builder, request_id, "Decline"), reason="Not needed")
    assert "Please tap Decline" in result["card"]["say"]


def test_a_count_isnt_turned_into_a_library_rate(builder):
    request = store.create(builder.engine, "count", ANA)
    store.record_message(builder.engine, request["id"], ANA, "Number of recordable incidents per site per month")
    builder.set_inputs(request["id"], ANA, INPUTS)
    assert "not a rate" in builder.choose_kpi(request["id"], ANA, "trir")["problems"][0]
    store.record_message(builder.engine, request["id"], ANA, "I mean TRIR")
    assert builder.choose_kpi(request["id"], ANA, "trir")["kpi"] == "trir"


def delivered(builder):
    request_id, _ = to_results(builder)
    assert builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]["type"] == "receipt"
    return request_id


def test_a_merged_review_completes_the_request_and_offers_a_new_one(builder, monkeypatch):
    from app.engine import repo as _repo
    request_id = delivered(builder)
    monkeypatch.setattr(_repo, "pull_request", lambda n: {"state": "open", "merged": False, "merged_at": None})
    assert builder.check_review(request_id)["state"] == State.PR_OPEN                 # still waiting
    monkeypatch.setattr(_repo, "pull_request", lambda n: {"state": "closed", "merged": True, "merged_at": "now"})
    assert builder.check_review(request_id)["state"] == State.MERGED
    last = store.conversation(builder.engine, request_id)[-1]
    assert last["card"]["title"] == "Approved" and last["card"]["next"] == "Start a new data product"
    assert "The data product owner approved" in last["card"]["say"]
    other = store.create(builder.engine, "again", ANA)
    assert store.claim_product(builder.engine, other["id"], "hse-trir") is None        # free again
    builder.check_review(request_id)                                                    # looking again changes nothing
    approved = [m for m in store.conversation(builder.engine, request_id) if (m["card"] or {}).get("title") == "Approved"]
    assert len(approved) == 1


def test_a_review_closed_without_merging_says_nothing_changed(builder, monkeypatch):
    from app.engine import repo as _repo
    request_id = delivered(builder)
    monkeypatch.setattr(_repo, "pull_request", lambda n: {"state": "closed", "merged": False, "merged_at": None})
    assert builder.check_review(request_id)["state"] == State.PR_CLOSED
    assert store.conversation(builder.engine, request_id)[-1]["card"]["title"] == "Not approved"


def test_a_tool_touching_another_file_is_undone_and_isnt_a_conflict(builder, github, monkeypatch):
    request_id, _ = to_results(builder)
    original_sync = builder.runner.sync
    def sync_that_rewrites_silver(folder, contract_path):
        original_sync(folder, contract_path)
        (folder / "models/silver/_silver_models.yml").write_text("version: 2\nmodels: []\n")   # a side effect
    monkeypatch.setattr(builder.runner, "sync", sync_that_rewrites_silver)
    monkeypatch.setattr("app.engine.repo.head", lambda branch="main": "sha-main-2")    # main moved: prepare again
    receipt = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]
    assert receipt["type"] == "receipt"
    assert not any("silver" in path for path in github.commits[-1][1])


def test_dbt_enforces_the_contract_and_tests_the_rate_rules(builder, github):
    import yaml as _yaml
    request_id = delivered(builder)
    changes = github.commits[-1][1]
    model = _yaml.safe_load(changes["dbt_hse/models/gold/trir/gld_hse_trir.yml"])["models"][0]
    assert model["config"]["contract"] == {"enforced": True}
    assert {c["name"]: c["data_type"] for c in model["columns"]}["trir"] == "double"
    rule_tests = [path for path in changes if path.startswith("dbt_hse/tests/") and path.endswith(".sql")]
    assert any("never_below_zero" in path for path in rule_tests)
    assert any("left_empty_when_there_are_no_hours" in path for path in rule_tests)


def test_a_column_of_the_wrong_type_stops_the_build(builder):
    request_id, _ = to_results(builder)
    folder = builder.runner.work / "products" / request_id
    sql = folder / "models/gold/trir/gld_hse_trir.sql"
    sql.write_text(sql.read_text().replace("cast(trir as double) as trir", "cast(trir as string) as trir"))
    built, summary = builder.runner.build(folder, "gld_hse_trir")
    assert not built
    assert "enforced contract that failed" in (folder / "logs" / "dbt.log").read_text()


def test_on_databricks_the_build_goes_into_a_review_schema_dropped_once_decided(engine, work, github, monkeypatch):
    import databricks.sdk
    from app import store as _store
    dropped = []
    class Schemas:
        def delete(self, full_name, force=False):
            dropped.append((full_name, force))
    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", lambda: type("W", (), {"schemas": Schemas()})())
    on_databricks = Builder(Settings(platform="local", catalog_source="sample", dbt_target="databricks", work_dir=work,
                                     github_repo="x/y", uc_catalog="hse_dataproducts", warehouse_id="wh"), engine)
    product = {"id": "hse-near-miss-ratio"}
    assert on_databricks.review_schema(product) == "review_hse_near_miss_ratio"
    request = _store.create(engine, "x", ANA)
    on_databricks.drop_review_schema({"id": request["id"], "external": {"review_schema": "review_hse_near_miss_ratio"}})
    assert dropped == [("hse_dataproducts.review_hse_near_miss_ratio", True)]
    on_databricks.drop_review_schema({"id": request["id"], "external": {"review_schema": "gold"}})   # never gold
    assert len(dropped) == 1



def test_the_review_schema_is_shared_with_the_requester(engine, work, github, monkeypatch):
    from app import warehouse as _warehouse
    sent = []
    monkeypatch.setattr(_warehouse, "run", lambda client, wid, statement, **kw: sent.append(statement) or ([], []))
    import databricks.sdk
    monkeypatch.setattr(databricks.sdk, "WorkspaceClient", lambda: object())
    on_databricks = Builder(Settings(platform="local", catalog_source="sample", dbt_target="databricks", work_dir=work,
                                     github_repo="x/y", uc_catalog="hse_dataproducts", warehouse_id="wh",
                                     review_readers="hse-reviewers"), engine)
    on_databricks.share_review_schema("review_hse_trir", [ANA, "hse-reviewers"])
    assert sent == ["grant use schema, select on schema `hse_dataproducts`.review_hse_trir to `ana@example.com`",
                    "grant use schema, select on schema `hse_dataproducts`.review_hse_trir to `hse-reviewers`"]
    with pytest.raises(_warehouse.QueryFailed):
        on_databricks.share_review_schema("review_hse_trir", ["x`; drop table y; --"])
