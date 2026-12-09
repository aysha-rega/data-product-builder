import pytest

from app import store
from app.states import EDIT_CAP, Event, State


def to_contract_review(engine):
    request = store.create(engine, "Recordable incidents per site", "ana@example.com")
    return store.move(engine, request["id"], Event.DETAILS_COMPLETE, "ana@example.com")


def test_create_logs_and_starts_in_draft(engine):
    request = store.create(engine, "  TRIR by site  ", "ana@example.com")
    assert request["state"] == State.DRAFT and request["row_version"] == 1 and request["title"] == "TRIR by site"
    assert [event["type"] for event in store.history(engine, request["id"])] == ["created"]


def test_move_logs_from_and_to(engine):
    request = to_contract_review(engine)
    assert request["state"] == State.CONTRACT_REVIEW and request["row_version"] == 2
    last = store.history(engine, request["id"])[-1]
    assert last["type"] == "details_complete" and last["data"] == {"from": "DRAFT", "to": "CONTRACT_REVIEW"}


def test_a_move_not_allowed_is_refused_and_changes_nothing(engine):
    request = to_contract_review(engine)
    with pytest.raises(store.NotAllowed):
        store.move(engine, request["id"], Event.APPROVE_MODEL, "ana@example.com")
    assert store.get(engine, request["id"])["row_version"] == 2


def test_a_stale_version_is_a_conflict(engine):
    request = to_contract_review(engine)
    store.move(engine, request["id"], Event.EDIT, "ana@example.com")   # someone else edits first
    with pytest.raises(store.Conflict):
        store.move(engine, request["id"], Event.APPROVE_CONTRACT, "ben@example.com",
                   expected_version=request["row_version"])


def test_edits_are_capped_per_stage(engine):
    request = to_contract_review(engine)
    for n in range(EDIT_CAP):
        request = store.move(engine, request["id"], Event.EDIT, "ana@example.com")
        assert request["state"] == State.CONTRACT_REVIEW and request["edits"] == {"contract": n + 1}
    request = store.move(engine, request["id"], Event.EDIT, "ana@example.com")
    assert request["state"] == State.CAP_REACHED


def test_model_edits_have_their_own_cap(engine):
    request = to_contract_review(engine)
    request = store.move(engine, request["id"], Event.EDIT, "ana@example.com")
    for event in (Event.APPROVE_CONTRACT, Event.MODEL_GENERATED, Event.PREVIEW_DONE, Event.EDIT):
        request = store.move(engine, request["id"], event, "ana@example.com")
    assert request["state"] == State.MODEL_GENERATING and request["edits"] == {"contract": 1, "model": 1}


def test_versions_are_numbered_and_hashed(engine):
    request = to_contract_review(engine)
    first = store.save_version(engine, request["id"], "contract", {"a.yaml": "x"}, [])
    second = store.save_version(engine, request["id"], "contract", {"a.yaml": "y"}, [])
    assert (first["number"], second["number"]) == (1, 2) and first["hash"] != second["hash"]
    assert store.latest_version(engine, request["id"], "contract")["hash"] == second["hash"]
    assert store.content_hash({"b": 1, "a": 2}) == store.content_hash({"a": 2, "b": 1})


def test_one_active_claim_per_product(engine):
    first, second = to_contract_review(engine), to_contract_review(engine)
    assert store.claim_product(engine, first["id"], "hse-trir") is None
    assert store.claim_product(engine, first["id"], "hse-trir") is None   # claiming again is fine
    assert store.claim_product(engine, second["id"], "hse-trir") == first["id"]
    store.release_claims(engine, first["id"])
    assert store.claim_product(engine, second["id"], "hse-trir") is None
