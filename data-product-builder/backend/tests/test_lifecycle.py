"""A live product's owner review and retirement, without the AI: real dbt on DuckDB for the build that puts the
product on "main", GitHub replaced by a local copy. Its own work folder: merging into main here mustn't leak."""

from datetime import date, timedelta

import pytest
import yaml

from app import store
from app.builder import Builder
from app.lifecycle import attention
from app.settings import Settings
from app.states import State

from .test_builder import ANA, FakeGitHub, tap, to_contract


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    return tmp_path_factory.mktemp("lifecycle")


SHARED = FakeGitHub()   # one "GitHub" for the file: each test builds on the last one's merged pull request


@pytest.fixture
def github(monkeypatch):
    SHARED.install(monkeypatch)
    return SHARED


@pytest.fixture
def builder(engine, work, github):
    return Builder(Settings(platform="local", catalog_source="sample", dbt_target="local", work_dir=work,
                            github_repo="x/y"), engine)


def merge(builder, github):
    """The last pull request is merged: its files land on main (the fetched project)."""
    main = builder.runner.work / "projects" / "dbt_hse"
    for path, text in github.commits[-1][1].items():
        target = main / path.removeprefix("dbt_hse/")
        if text is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)


def live_trir(builder, github):
    request_id, _ = to_contract(builder)
    builder.approve_contract(request_id, ANA, tap(builder, request_id, "Approve contract"))
    assert builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))["card"]["type"] == "receipt"
    merge(builder, github)
    store.release_claims(builder.engine, request_id)   # merged: the build request no longer holds the product


def about(builder, kind):
    return store.create(builder.engine, f"{kind} TRIR", ANA, {"kind": kind, "product_id": "hse-trir"})["id"]


def main_odps(builder):
    return yaml.safe_load((builder.runner.work / "projects/dbt_hse/models/gold/trir/hse-trir.odps.yaml").read_text())


def test_a_merged_product_is_live_with_its_next_review_date(builder, github):
    live_trir(builder, github)
    product = builder.lifecycle.product("hse-trir")
    assert product["status"] == "active" and product["attention"] == "ok"
    assert date.fromisoformat(product["review_date"]) > date.today() + timedelta(days=150)


def test_keep_it_moves_the_next_review_through_a_pull_request(builder, github):
    request_id = about(builder, "review")
    card = builder.lifecycle.review_card(request_id, ANA)["card"]
    assert card["kind"] == "review" and card["confirm"] == "Keep it" and card["decline"] == "Retire it"
    receipt = builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "Keep it"), "keep_product")["card"]
    assert receipt["title"] == "Sent for approval" and store.get(builder.engine, request_id)["state"] == State.PR_OPEN
    odps = yaml.safe_load(github.commits[-1][1]["dbt_hse/models/gold/trir/hse-trir.odps.yaml"])
    props = {p["property"]: p["value"] for p in odps["customProperties"]}
    assert odps["version"] == "1.0.1" and props["lastReviewed"] == date.today().isoformat()
    store.release_claims(builder.engine, request_id)


def test_a_typed_keep_does_not_count(builder):
    request_id = about(builder, "review")
    builder.lifecycle.review_card(request_id, ANA)
    assert "not_done" in builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "yes keep"), "keep_product")
    store.release_claims(builder.engine, request_id)


def test_retiring_needs_a_reason_and_step_one_deprecates_with_dbt_warning(builder, github):
    request_id = about(builder, "retire")
    assert "why" in builder.lifecycle.retire_card(request_id, ANA, "")["problems"][0]
    card = builder.lifecycle.retire_card(request_id, ANA, "Replaced by the regional dashboard")["card"]
    assert card["confirm"] == "Retire data product" and card["decline"] == "Cancel request"
    builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "Retire data product"), "approve_retire")
    changes = github.commits[-1][1]
    odps = yaml.safe_load(changes["dbt_hse/models/gold/trir/hse-trir.odps.yaml"])
    model = yaml.safe_load(changes["dbt_hse/models/gold/trir/gld_hse_trir.yml"])["models"][0]
    assert odps["status"] == "deprecated" and str(model["deprecation_date"]) == (
        date.today() + timedelta(days=30)).isoformat()
    assert not any(text is None for text in changes.values())          # nothing is removed in step 1
    store.release_claims(builder.engine, request_id)


def test_step_two_removes_the_model_and_asks_ci_cd_to_archive_then_drop(builder, github):
    merge(builder, github)                                              # step 1 merged
    odps_path = builder.runner.work / "projects/dbt_hse/models/gold/trir/hse-trir.odps.yaml"
    odps = yaml.safe_load(odps_path.read_text())
    for p in odps["customProperties"]:
        if p["property"] == "retirementDate":
            p["value"] = (date.today() - timedelta(days=1)).isoformat()   # its date has passed
    odps_path.write_text(yaml.safe_dump(odps, sort_keys=False))
    assert builder.lifecycle.product("hse-trir")["attention"] == "ready_to_remove"
    request_id = about(builder, "retire")
    card = builder.lifecycle.retire_card(request_id, ANA, "Retire date reached")["card"]
    assert card["confirm"] == "Remove data product"
    builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "Remove data product"), "approve_retire")
    changes = github.commits[-1][1]
    assert changes["dbt_hse/models/gold/trir/gld_hse_trir.sql"] is None
    assert yaml.safe_load(changes["dbt_hse/models/gold/trir/hse-trir.odps.yaml"])["status"] == "retired"
    assert yaml.safe_load(changes["dbt_hse/retirements/gld_hse_trir.yml"])["archive_first"] is True
    store.release_claims(builder.engine, request_id)


def test_a_product_others_build_on_cannot_be_retired(builder, github):
    folder = builder.runner.work / "projects" / "dbt_hse"
    (folder / "models/gold/trir/gld_hse_trir.sql").write_text("select 1 as x")       # back on main for this test
    (folder / "models/gold/gld_hse_site_scorecard.sql").write_text("select * from {{ ref('gld_hse_trir') }}")
    odps_path = folder / "models/gold/trir/hse-trir.odps.yaml"
    odps = yaml.safe_load(odps_path.read_text())
    odps["status"] = "active"
    odps_path.write_text(yaml.safe_dump(odps, sort_keys=False))
    request_id = about(builder, "retire")
    assert "gld_hse_site_scorecard" in builder.lifecycle.retire_card(request_id, ANA, "Unused")["problems"][0]


@pytest.mark.parametrize("status,review,retire,expected", [
    ("active", (date.today() + timedelta(days=100)).isoformat(), None, "ok"),
    ("active", (date.today() + timedelta(days=5)).isoformat(), None, "review_due"),
    ("active", (date.today() - timedelta(days=40)).isoformat(), None, "overdue"),
    ("active", None, None, "review_due"),
    ("deprecated", None, (date.today() + timedelta(days=5)).isoformat(), "retiring"),
    ("deprecated", None, (date.today() - timedelta(days=1)).isoformat(), "ready_to_remove"),
    ("retired", None, None, "retired"),
])
def test_where_a_product_is_in_its_life(status, review, retire, expected):
    assert attention(status, review, retire, date.today()) == expected


def test_who_approves_what():
    from app.builder import approver_of
    assert approver_of(None) == approver_of("keep") == approver_of("promote") == "data product owner"
    assert approver_of("deprecate") == approver_of("remove") == approver_of("drop_version") == "data owner"


def test_products_in_the_older_flat_layout_are_still_found(builder, github):
    folder = builder.runner.work / "projects" / "dbt_hse"
    (folder / "data_products").mkdir(exist_ok=True)
    (folder / "data_products" / "hse-old-kpi.odps.yaml").write_text(yaml.safe_dump(
        {"apiVersion": "v1.1.0", "kind": "DataProduct", "id": "hse-old-kpi", "name": "Old KPI", "version": "1.0.0",
         "status": "active", "outputPorts": [{"name": "gld_hse_old_kpi", "version": "1.0.0"}]}))
    old = builder.lifecycle.product("hse-old-kpi")
    assert old["folder"] == "models/gold" and old["odps_path"] == "data_products/hse-old-kpi.odps.yaml"
