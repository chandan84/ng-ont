"""Governance records in Postgres (SQLite in development). Approved facts stay in the release store, not here.

Every row carries a tenant, so one deployment can serve one company today and more later.
"""
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text, UniqueConstraint, create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from ngont.config import ROOT

TENANT = os.environ.get("NGONT_TENANT", "default")


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON, datetime: DateTime(timezone=True)}


class Row:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant: Mapped[str] = mapped_column(String(64), default=lambda: TENANT, index=True)
    at: Mapped[datetime] = mapped_column(default=now)


class User(Row, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant", "email"),)
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(16))
    active: Mapped[bool] = mapped_column(default=True)


class Setting(Row, Base):
    __tablename__ = "settings"
    __table_args__ = (UniqueConstraint("tenant", "key"),)
    key: Mapped[str] = mapped_column(String(64))
    value: Mapped[dict] = mapped_column()


class Change(Row, Base):
    """Anything that would alter the live rules. The draft is kept here and never edited, so what was reviewed is what ships."""
    __tablename__ = "changes"
    kind: Mapped[str] = mapped_column(String(16))              # document | code | amendment | restore | retire | links
    doc_id: Mapped[str] = mapped_column(String(200), index=True)
    version: Mapped[str] = mapped_column(String(80), default="")
    title: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="in_review", index=True)
    draft: Mapped[str] = mapped_column(Text, default="")       # TriG
    base: Mapped[str] = mapped_column(Text, default="")        # graph that was live when this was made
    payload: Mapped[dict] = mapped_column(default=dict)
    rejected: Mapped[dict] = mapped_column(default=dict)       # fact -> reason
    risk: Mapped[str] = mapped_column(String(8), default="high")
    created_by: Mapped[str] = mapped_column(String(254))
    release: Mapped[str] = mapped_column(String(80), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    closed_at: Mapped[datetime | None] = mapped_column(default=None)


class Review(Row, Base):
    __tablename__ = "reviews"
    change_id: Mapped[int] = mapped_column(index=True)
    reviewer: Mapped[str] = mapped_column(String(254))
    verdict: Mapped[str] = mapped_column(String(8))
    content_sha: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(16))
    comment: Mapped[str] = mapped_column(Text, default="")


class Audit(Row, Base):
    """Append-only. Each row's hash covers the row before it, so an edit or a deletion shows."""
    __tablename__ = "audit"
    __table_args__ = (UniqueConstraint("tenant", "seq"),)
    seq: Mapped[int] = mapped_column()
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(default=dict)
    stamp: Mapped[str] = mapped_column(String(40))
    prev: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class Connector(Row, Base):
    __tablename__ = "connectors"
    kind: Mapped[str] = mapped_column(String(16))              # confluence | git | database
    name: Mapped[str] = mapped_column(String(120))
    config: Mapped[dict] = mapped_column()
    secret: Mapped[str] = mapped_column(String(200), default="")     # the NAME of a secret, never its value
    nightly: Mapped[bool] = mapped_column(default=False)


class Job(Row, Base):
    __tablename__ = "jobs"
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column()
    status: Mapped[str] = mapped_column(String(12), default="queued", index=True)
    result: Mapped[dict] = mapped_column(default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(254))
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)


class Message(Row, Base):
    __tablename__ = "messages"
    conversation: Mapped[str] = mapped_column(String(40), index=True)
    user: Mapped[str] = mapped_column(String(254), index=True)
    channel: Mapped[str] = mapped_column(String(80))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    citations: Mapped[list] = mapped_column(default=list)
    release: Mapped[str] = mapped_column(String(80), default="")


class Ticket(Row, Base):
    __tablename__ = "tickets"
    kind: Mapped[str] = mapped_column(String(16))              # chat | drift
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(8), default="open", index=True)
    created_by: Mapped[str] = mapped_column(String(254))
    resolution: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(254), default="")


class Usage(Row, Base):
    __tablename__ = "usage"
    purpose: Mapped[str] = mapped_column(String(24))
    model: Mapped[str] = mapped_column(String(80))
    tokens_in: Mapped[int] = mapped_column()
    tokens_out: Mapped[int] = mapped_column()
    cost: Mapped[float] = mapped_column(Float)


class ApiToken(Row, Base):
    __tablename__ = "api_tokens"
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(16))
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column()
    revoked: Mapped[bool] = mapped_column(default=False)
    created_by: Mapped[str] = mapped_column(String(254))


class WidgetSite(Row, Base):
    __tablename__ = "widget_sites"
    name: Mapped[str] = mapped_column(String(120))
    origins: Mapped[list] = mapped_column()
    key_version: Mapped[int] = mapped_column(default=1)
    active: Mapped[bool] = mapped_column(default=True)


@lru_cache(maxsize=1)
def engine():
    url = os.environ.get("DATABASE_URL")
    if not url:
        if os.environ.get("K_SERVICE"):
            raise RuntimeError("DATABASE_URL is not set")
        (ROOT / "data").mkdir(exist_ok=True)
        url = f"sqlite:///{ROOT / 'data' / 'control.db'}"
    lite = url.startswith("sqlite")
    e = create_engine(url, pool_pre_ping=True, **({"connect_args": {"timeout": 30}} if lite else {"pool_size": 4, "max_overflow": 2, "connect_args": {"connect_timeout": 10}}))
    if lite:
        event.listen(e, "connect", lambda c, _: c.execute("PRAGMA journal_mode=WAL"))
    until = time.monotonic() + float(os.environ.get("NGONT_DB_WAIT", 180 if os.environ.get("K_SERVICE") else 0))
    while True:                                            # a fresh server's private network, or a waking database, can need a minute
        try:
            with e.begin() as c:
                lock(c, 1)                                 # two new servers must not create tables at once
                Base.metadata.create_all(c)
            return e
        except OperationalError:
            if time.monotonic() > until:
                raise
            time.sleep(3)


def lock(conn, key: int) -> None:
    """Held until the transaction ends. SQLite is a single writer already."""
    if (conn.get_bind() if hasattr(conn, "get_bind") else conn).dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 7_260_000 + key})


@contextmanager
def session():
    with Session(engine(), expire_on_commit=False) as s, s.begin():
        yield s


def aware(d: datetime) -> datetime:
    """SQLite forgets the time zone."""
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
