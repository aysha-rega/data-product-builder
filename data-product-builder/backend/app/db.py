"""The app's own data: requests, the versions of their cards, approvals, product claims, and the event log.

By default it's in memory (SQLite, lost on restart). With DATABASE_URL it's kept in Lakebase (Databricks' managed
Postgres) or any Postgres; the tables are the same, written with SQLAlchemy Core.

  requests        one per data product request: its state, details, the card on screen, ids of outside steps
  versions        every version of a contract or model card, with its content hash
  approvals       one row per approve or decline, tied to the version hash it was for (never twice)
  product_claims  at most one active request per data product
  events          everything that happened, in order: the audit trail
  folders         a user's folders for their requests (the sidebar)
  filing          where a request sits in its owner's sidebar (a folder), and whether they deleted it from view
"""

import json
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine, event, text)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

metadata = MetaData()


def now() -> datetime:
    return datetime.now(timezone.utc)


requests = Table(
    "requests", metadata,
    Column("id", String(36), primary_key=True),
    Column("title", Text, nullable=False),
    Column("requester", String(320), nullable=False),
    Column("state", String(32), nullable=False, index=True),
    Column("row_version", Integer, nullable=False, default=1),   # every state change checks and bumps it
    Column("domain", String(64)),
    Column("product_id", String(128), index=True),                # set once the output is named
    Column("dbt_project", String(128)),
    Column("details", JSON, nullable=False, default=dict),        # inputs and outputs collected in step 1
    Column("card", JSON),                                         # the card on screen: kind, version, hash, confirm
    Column("edits", JSON, nullable=False, default=dict),          # edits per stage, for the cap: {"contract": 2}
    Column("external", JSON, nullable=False, default=dict),       # statement id, job run id, branch, PR number
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=now, onupdate=now),
)

versions = Table(
    "versions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("request_id", String(36), ForeignKey("requests.id"), nullable=False, index=True),
    Column("kind", String(16), nullable=False),                   # contract | model
    Column("number", Integer, nullable=False),
    Column("hash", String(64), nullable=False),
    Column("artifacts", JSON, nullable=False),                    # file path → text
    Column("checks", JSON, nullable=False, default=list),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    UniqueConstraint("request_id", "kind", "number"),
)

approvals = Table(
    "approvals", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("request_id", String(36), ForeignKey("requests.id"), nullable=False, index=True),
    Column("action", String(32), nullable=False),                 # approve_contract | approve_model | decline
    Column("version_hash", String(64), nullable=False),
    Column("actor", String(320), nullable=False),
    Column("reason", Text),
    Column("outcome", JSON, nullable=False, default=dict),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    UniqueConstraint("request_id", "action", "version_hash"),     # the same tap twice gets the first outcome
)

folders = Table(
    "folders", metadata,
    Column("id", String(36), primary_key=True),
    Column("owner", String(320), nullable=False, index=True),
    Column("name", String(80), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
)

# A deleted request only leaves its owner's list: its versions, approvals and events stay (the audit trail).
filing = Table(
    "filing", metadata,
    Column("request_id", String(36), ForeignKey("requests.id"), primary_key=True),
    Column("folder_id", String(36), ForeignKey("folders.id")),
    Column("deleted_at", DateTime(timezone=True)),
)

product_claims = Table(
    "product_claims", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("product_id", String(128), nullable=False),
    Column("request_id", String(36), ForeignKey("requests.id"), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
)
Index("one_active_claim_per_product", product_claims.c.product_id, unique=True,
      postgresql_where=product_claims.c.active, sqlite_where=product_claims.c.active)

events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("request_id", String(36), ForeignKey("requests.id"), nullable=False, index=True),
    Column("type", String(48), nullable=False),
    Column("actor", String(320), nullable=False),
    Column("data", JSON, nullable=False, default=dict),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
)


def connect(url: str) -> Engine:
    """An engine for this database, with the tables created if they aren't there yet."""
    in_memory = url in ("sqlite://", "sqlite:///:memory:")
    engine = create_engine(url, json_serializer=lambda value: json.dumps(value, default=str), future=True,
                           # in memory: one shared connection, so every request and thread sees the same database
                           **({"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
                              if in_memory else {}))
    if url.startswith("sqlite"):
        event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
    metadata.create_all(engine)
    return engine


def ping(engine: Engine) -> bool:
    with engine.connect() as connection:
        return connection.execute(text("select 1")).scalar() == 1
