import threading

import pytest

from app import gate, store
from app.states import Event

ANA = "ana@example.com"


def with_contract_card(engine, artifacts=None):
    request = store.create(engine, "TRIR by site", ANA)
    store.move(engine, request["id"], Event.DETAILS_COMPLETE, ANA)
    version = store.save_version(engine, request["id"], "contract", artifacts or {"c.yaml": "v1"}, [])
    store.show_card(engine, request["id"], version | {"confirm": "Approve contract", "decline": "Decline"})
    return request["id"], version


def tap(engine, request_id, words):
    store.record_message(engine, request_id, ANA, words)
    return gate.check(engine, request_id, "approve_contract", words)


def test_the_tap_on_the_card_shown_goes_through(engine):
    request_id, version = with_contract_card(engine)
    result = tap(engine, request_id, "Approve contract")
    assert result.ok and result.card["hash"] == version["hash"]


def test_a_typed_yes_is_not_a_tap(engine):
    request_id, _ = with_contract_card(engine)
    assert not tap(engine, request_id, "yes, approve it").ok


def test_no_card_on_screen(engine):
    request = store.create(engine, "x", ANA)
    store.record_message(engine, request["id"], ANA, "Approve contract")
    assert "No card" in gate.check(engine, request["id"], "approve_contract", "Approve contract").reason


def test_the_wrong_kind_of_card(engine):
    request_id, _ = with_contract_card(engine)
    store.record_message(engine, request_id, ANA, "Approve contract")
    assert not gate.check(engine, request_id, "approve_model", "Approve contract").ok


def test_something_said_after_the_card_blocks_the_tap(engine):
    request_id, _ = with_contract_card(engine)
    store.record_message(engine, request_id, ANA, "hmm, what does recordable mean?")
    assert "Something else" in tap(engine, request_id, "Approve contract").reason


def test_an_older_card_cannot_approve_a_newer_version(engine):
    request_id, _ = with_contract_card(engine)
    store.save_version(engine, request_id, "contract", {"c.yaml": "v2"}, [])   # a new version, not shown yet
    assert "out of date" in tap(engine, request_id, "Approve contract").reason


def test_decline_uses_the_decline_button(engine):
    request_id, _ = with_contract_card(engine)
    store.record_message(engine, request_id, ANA, "Decline")
    assert gate.check(engine, request_id, "decline", "Decline").ok


def test_the_action_runs_once_per_version(engine):
    request_id, version = with_contract_card(engine)
    runs = []
    first, was_first = gate.once(engine, request_id, "approve_contract", version["hash"], ANA,
                                 lambda: runs.append(1) or {"status": "done"})
    again, again_first = gate.once(engine, request_id, "approve_contract", version["hash"], ANA,
                                   lambda: runs.append(1) or {"status": "done twice"})
    assert runs == [1] and was_first and not again_first and again == first == {"status": "done"}


def test_two_taps_at_the_same_moment_run_it_once(engine):
    request_id, version = with_contract_card(engine)
    runs, barrier = [], threading.Barrier(2)

    def tap_now():
        barrier.wait()
        gate.once(engine, request_id, "approve_contract", version["hash"], ANA, lambda: runs.append(1) or {"ok": 1})

    threads = [threading.Thread(target=tap_now) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert runs == [1]


def test_a_failed_action_can_be_tried_again(engine):
    request_id, version = with_contract_card(engine)

    def fails():
        raise RuntimeError("warehouse asleep")

    with pytest.raises(RuntimeError):
        gate.once(engine, request_id, "approve_contract", version["hash"], ANA, fails)
    outcome, first_time = gate.once(engine, request_id, "approve_contract", version["hash"], ANA,
                                    lambda: {"status": "done"})
    assert first_time and outcome == {"status": "done"}
    assert "action_failed" in [event["type"] for event in store.history(engine, request_id)]
