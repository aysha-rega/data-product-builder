"""The single door: the only way an approve or decline takes effect.

An action goes through only when all of these hold (the money movement harness's send_to_bank checks):
  1. a card is on the user's screen, and it's for this action (a contract card for approve_contract, ...);
  2. the user's message is exactly that card's button words: a typed "yes" is not a tap;
  3. the card was the last thing shown before that message: nothing else came in between;
  4. the card is the newest version of its kind: an older card's tap doesn't approve the newer one.
Then it's recorded once per version: the same tap again (a double click, a retry) gets the first outcome back, and the
action doesn't run twice.
"""

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from . import db, store

KIND_OF = {"approve_contract": "contract", "approve_model": "model", "approve_retire": "retire",
           "keep_product": "review", "approve_version": "version"}


@dataclass
class Check:
    ok: bool
    reason: str = ""
    card: dict | None = None
    stale: bool = False   # the right button, but other messages came after the card: show it again


def check(engine: Engine, request_id: str, action: str, message: str) -> Check:
    """Whether the user's current message is a tap on the right card for this action."""
    request = store.get(engine, request_id)
    card = request.get("card")
    if not card:
        return Check(False, "No card is on the user's screen.")
    if action in KIND_OF and card["kind"] != KIND_OF[action]:
        return Check(False, f"The card on screen is a {card['kind']} card, not a {KIND_OF[action]} card.")
    button = card.get("decline") if action == "decline" else card.get("confirm")
    if (message or "").strip() != button:
        return Check(False, f"The user's message isn't the card's \"{button}\" button.", card)
    with engine.connect() as connection:
        messages_since = connection.execute(
            select(db.events.c.id).where(and_(db.events.c.request_id == request_id, db.events.c.type == "user_message",
                                              db.events.c.id > card["event_id"]))).all()
    if len(messages_since) != 1:   # only the tap itself may come after the card
        return Check(False, "Something else was said after the card was shown; show it again.", card, stale=True)
    newest = store.latest_version(engine, request_id, card["kind"])
    if not newest or newest["hash"] != card["hash"]:
        return Check(False, "That card is out of date: a newer version exists.", card)
    return Check(True, "", card)


def once(engine: Engine, request_id: str, action: str, version_hash: str, actor: str,
         do: Callable[[], dict], reason: str | None = None) -> tuple[dict, bool]:
    """Runs do() once for this action on this version. Returns (outcome, first_time). The approval row is written
    before do() runs, so a second tap arriving at the same moment can't run it too."""
    try:
        with engine.begin() as connection:
            approval_id = connection.execute(insert(db.approvals).values(
                request_id=request_id, action=action, version_hash=version_hash, actor=actor, reason=reason,
                outcome={"status": "running"})).inserted_primary_key[0]
    except IntegrityError:
        with engine.connect() as connection:
            outcome = connection.execute(select(db.approvals.c.outcome).where(and_(
                db.approvals.c.request_id == request_id, db.approvals.c.action == action,
                db.approvals.c.version_hash == version_hash))).scalar()
        return outcome, False
    try:
        outcome = do()
    except Exception as error:   # noqa: BLE001, logged, then raised for the caller to show
        with engine.begin() as connection:   # a failed attempt doesn't count: the same tap can try again
            connection.execute(delete(db.approvals).where(db.approvals.c.id == approval_id))
            store.log(connection, request_id, "action_failed", actor, {"action": action, "error": str(error)[:500]})
        raise
    with engine.begin() as connection:
        connection.execute(update(db.approvals).where(db.approvals.c.id == approval_id).values(outcome=outcome))
    return outcome, True


def forget(engine: Engine, request_id: str, action: str, version_hash: str) -> None:
    """Drops a recorded action whose steps failed, so the same tap can try again."""
    with engine.begin() as connection:
        connection.execute(delete(db.approvals).where(and_(
            db.approvals.c.request_id == request_id, db.approvals.c.action == action,
            db.approvals.c.version_hash == version_hash)))
