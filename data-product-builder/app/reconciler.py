"""Resumes requests whose step runs outside the app, after a restart or a lost connection.

A preview query, a dev build or a pull request keeps running (or finishes) while the app restarts. Each request in one
of those states has the outside id saved on it (statement id, job run id, PR number). The reconciler asks each step's
checker what happened, and moves the request on. It also abandons requests left idle too long.

Checkers are registered per state; Phase 3 adds the preview checker, Phase 4 the dev build and pull request checkers.
"""

import logging
from datetime import timedelta
from typing import Callable

from sqlalchemy import select
from sqlalchemy.engine import Engine

from . import db, store
from .states import ABANDON_AFTER_DAYS, FINAL, NEVER_ABANDONED, RUNNING, Event, State

log = logging.getLogger(__name__)

# A checker looks at a request and says what happened: (event, data), or None when it's still running.
Checker = Callable[[dict], tuple[Event, dict] | None]


class Reconciler:
    def __init__(self, engine: Engine, checkers: dict[State, Checker] | None = None,
                 after: Callable[[str, Event], None] | None = None):
        self.engine = engine
        self.checkers = dict(checkers or {})
        self.after = after   # what happens once a request has moved (the closing message in its conversation)

    def run_once(self) -> list[tuple[str, str]]:
        """One pass: every running request with a checker, then idle ones. Returns (request id, what happened)."""
        happened = []
        with self.engine.connect() as connection:
            running = [dict(row) for row in connection.execute(
                select(db.requests).where(db.requests.c.state.in_([str(state) for state in RUNNING]))).mappings()]
        for request in running:
            checker = self.checkers.get(State(request["state"]))
            if not checker:
                continue
            try:
                result = checker(request)
                if result:
                    event, data = result
                    store.move(self.engine, request["id"], event, "reconciler",
                               expected_version=request["row_version"], data=data)
                    if self.after:
                        self.after(request["id"], event)
                    happened.append((request["id"], str(event)))
            except store.Conflict:
                continue   # someone moved it meanwhile; the next pass sees the new state
            except Exception:   # noqa: BLE001, one failing check mustn't stop the others
                log.exception("Reconciling request %s failed", request["id"])
        happened += self.abandon_idle()
        return happened

    def abandon_idle(self) -> list[tuple[str, str]]:
        cutoff = db.now() - timedelta(days=ABANDON_AFTER_DAYS)
        with self.engine.connect() as connection:
            idle = [dict(row) for row in connection.execute(
                select(db.requests).where(db.requests.c.state.not_in([str(state) for state in FINAL | NEVER_ABANDONED]),
                                          db.requests.c.updated_at < cutoff)).mappings()]
        done = []
        for request in idle:
            try:
                store.move(self.engine, request["id"], Event.ABANDON, "reconciler",
                           expected_version=request["row_version"], data={"idle_days": ABANDON_AFTER_DAYS})
                store.release_claims(self.engine, request["id"])
                done.append((request["id"], str(Event.ABANDON)))
            except (store.Conflict, store.NotAllowed):
                continue
        return done
