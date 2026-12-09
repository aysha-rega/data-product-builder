from datetime import timedelta

from sqlalchemy import update

from app import db, store
from app.reconciler import Reconciler
from app.states import Event, State

ANA = "ana@example.com"


def at_preview_running(engine):
    request = store.create(engine, "TRIR", ANA)
    for event in (Event.DETAILS_COMPLETE, Event.APPROVE_CONTRACT, Event.MODEL_GENERATED):
        request = store.move(engine, request["id"], event, ANA)
    return store.update_details(engine, request["id"], ANA, external={"statement_id": "st-1"})


def test_a_finished_outside_step_moves_the_request_on(engine):
    request = at_preview_running(engine)
    seen = []

    def preview_checker(row):
        seen.append(row["external"]["statement_id"])
        return Event.PREVIEW_DONE, {"rows": 5}

    happened = Reconciler(engine, {State.PREVIEW_RUNNING: preview_checker}).run_once()
    assert seen == ["st-1"] and happened == [(request["id"], "preview_done")]
    assert store.get(engine, request["id"])["state"] == State.MODEL_REVIEW


def test_a_step_still_running_is_left_alone(engine):
    request = at_preview_running(engine)
    assert Reconciler(engine, {State.PREVIEW_RUNNING: lambda row: None}).run_once() == []
    assert store.get(engine, request["id"])["state"] == State.PREVIEW_RUNNING


def test_one_failing_checker_does_not_stop_the_others(engine):
    broken, fine = at_preview_running(engine), at_preview_running(engine)

    def checker(row):
        if row["id"] == broken["id"]:
            raise RuntimeError("API down")
        return Event.PREVIEW_DONE, {}

    happened = Reconciler(engine, {State.PREVIEW_RUNNING: checker}).run_once()
    assert happened == [(fine["id"], "preview_done")]


def test_idle_requests_are_abandoned_and_release_their_claim(engine):
    request = store.create(engine, "old", ANA)
    store.claim_product(engine, request["id"], "hse-old")
    with engine.begin() as connection:
        connection.execute(update(db.requests).where(db.requests.c.id == request["id"])
                           .values(updated_at=db.now() - timedelta(days=15)))
    assert Reconciler(engine).run_once() == [(request["id"], "abandon")]
    assert store.get(engine, request["id"])["state"] == State.ABANDONED
    other = store.create(engine, "new", ANA)
    assert store.claim_product(engine, other["id"], "hse-old") is None
