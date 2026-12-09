"""Requests: creating them, moving them through the state machine, and what happened to them.

Every state change is a guarded update: it only applies if the request is still in the state, and at the row version,
it was read in. Two people (or two browser tabs) acting on the same request at once can't both win; the second gets
Conflict and reloads. The event log is written in the same transaction as the change.
"""

import hashlib
import json
from uuid import uuid4

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from . import db
from .states import EDIT_CAP, FINAL, STAGE_OF, Event, State, allowed_events, next_state


class NotAllowed(Exception):
    """The event isn't a move from the request's current state."""


class Conflict(Exception):
    """The request changed since it was read: reload and try again."""


class NotFound(Exception):
    pass


def create(engine: Engine, title: str, requester: str, details: dict | None = None) -> dict:
    """A new request. details may say what kind it is: {"kind": "retire" | "review", "product_id": ...} for a
    request about a live product (a build request has no kind)."""
    request_id = str(uuid4())
    with engine.begin() as connection:
        connection.execute(insert(db.requests).values(id=request_id, title=title.strip()[:200], requester=requester,
                                                      state=State.DRAFT, row_version=1, details=details or {},
                                                      edits={}, external={}))
        log(connection, request_id, "created", requester, {"title": title})
    return get(engine, request_id)


def get(engine: Engine, request_id: str) -> dict:
    with engine.connect() as connection:
        row = connection.execute(select(db.requests).where(db.requests.c.id == request_id)).mappings().first()
    if not row:
        raise NotFound(request_id)
    return dict(row) | {"allowed_events": [str(event) for event in allowed_events(row["state"])]}


def list_requests(engine: Engine, requester: str | None = None, limit: int = 100) -> list[dict]:
    """The requests in the sidebar, newest first, each with its folder_id; deleted ones left out."""
    query = (select(db.requests, db.filing.c.folder_id)
             .select_from(db.requests.outerjoin(db.filing, db.filing.c.request_id == db.requests.c.id))
             .where(db.filing.c.deleted_at.is_(None))
             .order_by(db.requests.c.updated_at.desc()).limit(limit))
    if requester:
        query = query.where(db.requests.c.requester == requester)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings()]


# --- the sidebar: folders, filing, deleting from view ------------------------------------------------------------

def folders(engine: Engine, owner: str) -> list[dict]:
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            select(db.folders).where(db.folders.c.owner == owner).order_by(db.folders.c.name)).mappings()]


def create_folder(engine: Engine, owner: str, name: str) -> dict:
    folder = {"id": str(uuid4()), "owner": owner, "name": name.strip()[:80]}
    with engine.begin() as connection:
        connection.execute(insert(db.folders).values(**folder))
    return folder


def rename_folder(engine: Engine, owner: str, folder_id: str, name: str) -> None:
    with engine.begin() as connection:
        if not connection.execute(update(db.folders).where(and_(db.folders.c.id == folder_id,
                                                                db.folders.c.owner == owner))
                                  .values(name=name.strip()[:80])).rowcount:
            raise NotFound(folder_id)


def delete_folder(engine: Engine, owner: str, folder_id: str) -> None:
    """The folder goes; its requests stay, outside any folder."""
    with engine.begin() as connection:
        if not connection.execute(select(db.folders.c.id).where(and_(db.folders.c.id == folder_id,
                                                                     db.folders.c.owner == owner))).first():
            raise NotFound(folder_id)
        connection.execute(update(db.filing).where(db.filing.c.folder_id == folder_id).values(folder_id=None))
        connection.execute(delete(db.folders).where(db.folders.c.id == folder_id))


def _file(connection, request_id: str, **values) -> None:
    if connection.execute(select(db.filing.c.request_id).where(db.filing.c.request_id == request_id)).first():
        connection.execute(update(db.filing).where(db.filing.c.request_id == request_id).values(**values))
    else:
        connection.execute(insert(db.filing).values(request_id=request_id, **values))


def file_request(engine: Engine, owner: str, request_id: str, folder_id: str | None) -> None:
    """Puts the owner's request in one of their folders (None: no folder)."""
    with engine.begin() as connection:
        request = connection.execute(select(db.requests.c.requester).where(db.requests.c.id == request_id)).first()
        if not request or request.requester != owner:
            raise NotFound(request_id)
        if folder_id and not connection.execute(select(db.folders.c.id).where(and_(
                db.folders.c.id == folder_id, db.folders.c.owner == owner))).first():
            raise NotFound(folder_id)
        _file(connection, request_id, folder_id=folder_id)


def log_event(engine: Engine, request_id: str, kind: str, actor: str, data: dict) -> None:
    """Something that happened to the request outside a state change (a review schema dropped, say)."""
    with engine.begin() as connection:
        log(connection, request_id, kind, actor, data)


def delete_request(engine: Engine, owner: str, request_id: str) -> None:
    """Removes the owner's request from their list. One still in progress is closed first (abandoned) and lets go of
    its data product. Nothing is erased: its history stays for the audit trail."""
    request = get(engine, request_id)
    if request["requester"] != owner:
        raise NotFound(request_id)
    if request["state"] not in FINAL:
        move(engine, request_id, Event.ABANDON, owner, data={"why": "deleted by its owner"})
    release_claims(engine, request_id)
    with engine.begin() as connection:
        _file(connection, request_id, deleted_at=db.now())
        log(connection, request_id, "deleted", owner, {})


def move(engine: Engine, request_id: str, event: Event, actor: str, *, expected_version: int | None = None,
         changes: dict | None = None, data: dict | None = None) -> dict:
    """Moves the request on by this event, applying changes (other columns) with it. An edit past the cap moves it
    to CAP_REACHED instead. Raises NotAllowed, Conflict or NotFound."""
    current = get(engine, request_id)
    if expected_version is not None and expected_version != current["row_version"]:
        raise Conflict(f"Request {request_id} is at version {current['row_version']}, not {expected_version}.")
    event, values = Event(event), dict(changes or {})
    if event == Event.EDIT and current["state"] in STAGE_OF:
        stage = STAGE_OF[current["state"]]
        edits = dict(current["edits"])
        if edits.get(stage, 0) >= EDIT_CAP:
            event = Event.CAP_REACHED
        else:
            edits[stage] = edits.get(stage, 0) + 1
            values["edits"] = edits
    target = next_state(current["state"], event)
    if target is None:
        raise NotAllowed(f"{event} isn't allowed when the request is {current['state']}.")
    with engine.begin() as connection:
        done = connection.execute(
            update(db.requests)
            .where(and_(db.requests.c.id == request_id, db.requests.c.state == current["state"],
                        db.requests.c.row_version == current["row_version"]))
            .values(state=target, row_version=current["row_version"] + 1, updated_at=db.now(), **values))
        if done.rowcount != 1:
            raise Conflict(f"Request {request_id} changed while {event} was being applied.")
        log(connection, request_id, str(event), actor,
            {"from": current["state"], "to": str(target)} | (data or {}))
    return get(engine, request_id)


def update_details(engine: Engine, request_id: str, actor: str, **values) -> dict:
    """Changes columns that aren't the state (details, product id, external ids), with the same version guard."""
    current = get(engine, request_id)
    with engine.begin() as connection:
        done = connection.execute(
            update(db.requests)
            .where(and_(db.requests.c.id == request_id, db.requests.c.row_version == current["row_version"]))
            .values(row_version=current["row_version"] + 1, updated_at=db.now(), **values))
        if done.rowcount != 1:
            raise Conflict(f"Request {request_id} changed while it was being updated.")
        log(connection, request_id, "updated", actor, {"fields": sorted(values)})
    return get(engine, request_id)


def content_hash(artifacts: dict) -> str:
    return hashlib.sha256(json.dumps(artifacts, sort_keys=True).encode()).hexdigest()


def save_version(engine: Engine, request_id: str, kind: str, artifacts: dict, checks: list) -> dict:
    """A new version of the contract or model card: numbered, hashed, kept for good."""
    digest = content_hash(artifacts)
    with engine.begin() as connection:
        number = (connection.execute(
            select(db.versions.c.number).where(and_(db.versions.c.request_id == request_id, db.versions.c.kind == kind))
            .order_by(db.versions.c.number.desc()).limit(1)).scalar() or 0) + 1
        connection.execute(insert(db.versions).values(request_id=request_id, kind=kind, number=number, hash=digest,
                                                      artifacts=artifacts, checks=checks))
    return {"kind": kind, "number": number, "hash": digest}


def latest_version(engine: Engine, request_id: str, kind: str) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(
            select(db.versions).where(and_(db.versions.c.request_id == request_id, db.versions.c.kind == kind))
            .order_by(db.versions.c.number.desc()).limit(1)).mappings().first()
    return dict(row) if row else None


def show_card(engine: Engine, request_id: str, card: dict, actor: str = "builder") -> dict:
    """Records that this card is now on the user's screen. The gate only accepts a tap on the card shown last."""
    with engine.begin() as connection:
        event_id = log(connection, request_id, "card_shown", actor,
                       {"kind": card["kind"], "number": card["number"], "hash": card["hash"]})
        connection.execute(update(db.requests).where(db.requests.c.id == request_id)
                           .values(card=card | {"event_id": event_id}, updated_at=db.now()))
    return get(engine, request_id)


def record_message(engine: Engine, request_id: str, actor: str, message: str) -> int:
    """The user's message (typed, or a tap sent as its button's words), logged before the agent acts on it."""
    with engine.begin() as connection:
        return log(connection, request_id, "user_message", actor, {"text": message[:2000]})


def record_reply(engine: Engine, request_id: str, text: str, card: dict | None) -> int:
    """What the assistant showed the user, for the conversation's history."""
    with engine.begin() as connection:
        return log(connection, request_id, "assistant_message", "assistant", {"text": text[:4000], "card": card})


def conversation(engine: Engine, request_id: str) -> list[dict]:
    """The conversation so far: the user's messages and the assistant's replies, with their cards."""
    return [{"role": "user" if event["type"] == "user_message" else "assistant", "text": event["data"].get("text", ""),
             "card": event["data"].get("card"), "at": event["created_at"]}
            for event in history(engine, request_id) if event["type"] in ("user_message", "assistant_message")]


def claim_product(engine: Engine, request_id: str, product_id: str) -> str | None:
    """Claims the data product for this request. Returns None when claimed, or the request that already holds it."""
    with engine.begin() as connection:
        holder = connection.execute(
            select(db.product_claims.c.request_id).where(and_(db.product_claims.c.product_id == product_id,
                                                              db.product_claims.c.active))).scalar()
        if holder:
            return None if holder == request_id else holder
    try:
        with engine.begin() as connection:
            connection.execute(insert(db.product_claims).values(product_id=product_id, request_id=request_id,
                                                                active=True))
            log(connection, request_id, "product_claimed", "builder", {"product_id": product_id})
        return None
    except IntegrityError:   # someone claimed it in between
        with engine.connect() as connection:
            return connection.execute(
                select(db.product_claims.c.request_id).where(and_(db.product_claims.c.product_id == product_id,
                                                                  db.product_claims.c.active))).scalar()


def release_claims(engine: Engine, request_id: str) -> None:
    with engine.begin() as connection:
        connection.execute(update(db.product_claims).where(db.product_claims.c.request_id == request_id)
                           .values(active=False))


def history(engine: Engine, request_id: str) -> list[dict]:
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            select(db.events).where(db.events.c.request_id == request_id).order_by(db.events.c.id)).mappings()]


def log(connection, request_id: str, kind: str, actor: str, data: dict) -> int:
    return connection.execute(insert(db.events).values(request_id=request_id, type=kind, actor=actor,
                                                       data=data)).inserted_primary_key[0]
