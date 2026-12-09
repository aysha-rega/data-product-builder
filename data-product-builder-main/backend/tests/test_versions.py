"""A changed calculation on a live product becomes version 2 beside version 1 (dbt model versions), never an
overwrite; at most two versions live. Its own work folder and GitHub: merging into main here mustn't leak."""

import duckdb
import pytest
import yaml

from app import store
from app.builder import Builder
from app.settings import Settings
from app.states import State

from .test_builder import ANA, INPUTS, FakeGitHub, tap, to_contract
from .test_lifecycle import merge

SHARED = FakeGitHub()


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    return tmp_path_factory.mktemp("versions")


@pytest.fixture
def github(monkeypatch):
    SHARED.install(monkeypatch)
    return SHARED


@pytest.fixture
def builder(engine, work, github):
    return Builder(Settings(platform="local", catalog_source="sample", dbt_target="local", work_dir=work,
                            github_repo="x/y"), engine)


def deliver(builder, request_id):
    builder.approve_contract(request_id, ANA, tap(builder, request_id, "Approve contract"))
    receipt = builder.approve_model(request_id, ANA, tap(builder, request_id, "Approve model"))
    assert receipt.get("card", {}).get("type") == "receipt", receipt
    store.release_claims(builder.engine, request_id)


def new_trir(builder, filters):
    """A request that changes TRIR's calculation: recordable incidents, but only those matching filters."""
    request = store.create(builder.engine, "TRIR, changed", ANA)
    builder.set_inputs(request["id"], ANA, INPUTS)
    spec = dict(builder.library()["trir"], library=None, title="Total Recordable Incident Rate (TRIR)")
    spec["numerator"] = dict(spec["numerator"], filters=spec["numerator"].get("filters", []) + filters)
    assert "problems" not in builder.set_custom_kpi(request["id"], ANA, spec)
    builder.set_output(request["id"], ANA, owner="HSE analytics", purpose="Compare sites")
    return request["id"], builder.contract_card(request["id"], ANA)


def test_the_first_version_goes_live_unversioned(builder, github):
    request_id, _ = to_contract(builder)
    deliver(builder, request_id)
    merge(builder, github)
    assert (builder.runner.work / "projects/dbt_hse/models/gold/trir/gld_hse_trir.sql").exists()


def test_a_new_calculation_is_version_2_beside_version_1(builder, github):
    request_id, result = new_trir(builder, [{"column": "incident_type", "op": "=", "value": "injury"}])
    card = result["card"]
    assert card["version"] == "2.0.0" and "side by side with version 1" in card["version_note"]
    deliver(builder, request_id)
    changes = github.commits[-1][1]
    assert changes["dbt_hse/models/gold/trir/gld_hse_trir.sql"] is None                    # moved, not lost
    assert "dbt_hse/models/gold/trir/gld_hse_trir_v1.sql" in changes and "dbt_hse/models/gold/trir/gld_hse_trir_v2.sql" in changes
    assert "dbt_hse/models/gold/trir/gld_hse_trir-v2.odcs.yaml" in changes
    model = yaml.safe_load(changes["dbt_hse/models/gold/trir/gld_hse_trir.yml"])["models"][0]
    assert model["latest_version"] == 1                                               # everyone keeps version 1
    assert [v.get("deprecation_date") is not None for v in model["versions"]] == [True, False]
    odps = yaml.safe_load(changes["dbt_hse/models/gold/trir/hse-trir.odps.yaml"])
    assert [p["name"] for p in odps["outputPorts"]] == ["gld_hse_trir_v1", "gld_hse_trir_v2"]
    # the DEV build made both tables and the view everyone reads, still on version 1
    with duckdb.connect(str(builder.runner.work / "products" / request_id / "demo.duckdb"), read_only=True) as db:
        kinds = dict(db.execute("select table_name, table_type from information_schema.tables "
                                "where table_name like 'gld_hse_trir%'").fetchall())
    assert kinds == {"gld_hse_trir": "VIEW", "gld_hse_trir_v1": "BASE TABLE", "gld_hse_trir_v2": "BASE TABLE"}
    merge(builder, github)


def test_a_third_version_waits_until_the_older_one_is_retired(builder):
    _, result = new_trir(builder, [{"column": "incident_type", "op": "=", "value": "illness"}])
    assert "already has 2 versions live" in result["problems"][0]


def about(builder, kind):
    return store.create(builder.engine, f"{kind} TRIR", ANA, {"kind": kind, "product_id": "hse-trir"})["id"]


def test_the_old_version_cant_be_removed_while_everyone_still_gets_it(builder):
    product = builder.lifecycle.product("hse-trir")
    assert product["versions"] == [1, 2] and product["latest_version"] == 1 and product["old_version_retires"]
    request_id = about(builder, "drop_version")
    assert "still what everyone gets" in builder.lifecycle.version_card(request_id, ANA)["problems"][0]
    store.release_claims(builder.engine, request_id)


def test_switching_everyone_to_version_2_moves_latest_version(builder, github):
    request_id = about(builder, "promote")
    card = builder.lifecycle.version_card(request_id, ANA)["card"]
    assert card["confirm"] == "Switch everyone over"
    builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "Switch everyone over"), "approve_version")
    model = yaml.safe_load(github.commits[-1][1]["dbt_hse/models/gold/trir/gld_hse_trir.yml"])["models"][0]
    assert model["latest_version"] == 2
    store.release_claims(builder.engine, request_id)
    merge(builder, github)


def test_removing_version_1_frees_room_for_a_new_version(builder, github):
    request_id = about(builder, "drop_version")
    assert builder.lifecycle.version_card(request_id, ANA)["card"]["confirm"] == "Remove old version"
    builder.lifecycle.approve(request_id, ANA, tap(builder, request_id, "Remove old version"), "approve_version")
    changes = github.commits[-1][1]
    assert changes["dbt_hse/models/gold/trir/gld_hse_trir_v1.sql"] is None
    assert changes["dbt_hse/models/gold/trir/gld_hse_trir-v1.odcs.yaml"] is None
    assert yaml.safe_load(changes["dbt_hse/retirements/gld_hse_trir_v1.yml"])["archive_first"] is True
    model = yaml.safe_load(changes["dbt_hse/models/gold/trir/gld_hse_trir.yml"])["models"][0]
    assert [v["v"] for v in model["versions"]] == [2]
    store.release_claims(builder.engine, request_id)
    merge(builder, github)
    _, result = new_trir(builder, [{"column": "incident_type", "op": "=", "value": "illness"}])
    assert result["card"]["version"] == "3.0.0" and "side by side with version 2" in result["card"]["version_note"]
