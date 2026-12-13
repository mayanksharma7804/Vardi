"""SQLite storage (SQLAlchemy 2). Schema changes go through Alembic (vardi.db.migrate)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "vardi.db"


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class SourceState(Base):
    """Runtime state per source (the static config lives in config/sources.yaml)."""

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | ok | degraded | error
    baseline_done: Mapped[bool] = mapped_column(Boolean, default=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_item_count: Mapped[int | None] = mapped_column(Integer)
    etag: Mapped[str | None] = mapped_column(String(256))
    last_modified: Mapped[str | None] = mapped_column(String(128))


class FetchRun(Base):
    __tablename__ = "fetch_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    http_status: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    items_parsed: Mapped[int | None] = mapped_column(Integer)
    new_items: Mapped[int | None] = mapped_column(Integer)
    parser_used: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("source_id", "key", name="uq_item_source_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    url: Mapped[str | None] = mapped_column(Text)
    title_raw: Mapped[str] = mapped_column(Text)
    title_norm: Mapped[str] = mapped_column(Text)
    page_date: Mapped[str | None] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    type: Mapped[str] = mapped_column(String(32))
    type_conf: Mapped[float] = mapped_column(Float)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    exam_key: Mapped[str | None] = mapped_column(String(64), index=True)
    document_sha256: Mapped[str | None] = mapped_column(String(64))


def make_engine(db_path: Path | str | None = None) -> Engine:
    if db_path == ":memory:":
        url = "sqlite://"
    else:
        path = Path(db_path) if db_path else DEFAULT_DB_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{path}"
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):  # WAL lets the worker, bot and API share one file
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def init_db(engine: Engine) -> sessionmaker:
    """Session factory for an engine whose schema is ready (see vardi.db.migrate)."""
    if engine.url.database in (None, "", ":memory:"):
        Base.metadata.create_all(engine)  # tests: fresh in-memory database
    else:
        from vardi.db.migrate import ensure_schema

        ensure_schema(engine)
    return sessionmaker(engine, expire_on_commit=False)


class Outbox(Base):
    """Every outgoing message goes through here first (idempotent, crash-safe delivery).

    The idempotency key (e.g. ``item:<id>:channel``) is unique, so the same alert can
    never be queued twice, and a crash between "send" and "mark sent" at worst re-sends
    one message instead of losing it.
    """

    __tablename__ = "outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    chat_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))


class Fact(Base):
    """One extracted value for an exam cycle, versioned.

    A corrigendum never overwrites history: the old row gets ``superseded_by`` and a new
    row becomes current. The diff between the two is what the user is alerted about.
    """

    __tablename__ = "facts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exam_key: Mapped[str] = mapped_column(String(64), index=True)
    field: Mapped[str] = mapped_column(String(32))
    value: Mapped[str] = mapped_column(Text)  # JSON
    page: Mapped[int | None] = mapped_column(Integer)
    snippet: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(32))
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    superseded_by: Mapped[int | None] = mapped_column(ForeignKey("facts.id"))


class Document(Base):
    __tablename__ = "documents"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int | None] = mapped_column(Integer)
    scanned_pages: Mapped[str | None] = mapped_column(Text)  # comma-separated page numbers
    http_last_modified: Mapped[str | None] = mapped_column(String(128))
    pdf_created: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # UTC, from the PDF
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    tg_file_id: Mapped[str | None] = mapped_column(String(256))


# --- Users (bot). Personal data is kept to a minimum and removed by /deleteme. ---


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Telegram user id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("user_id", "family", name="uq_sub_user_family"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    family: Mapped[str] = mapped_column(String(32), index=True)  # exam family id, e.g. "afcat"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserProfile(Base):
    """Inputs for /eligible and /attempts. Never sent to any third party."""

    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    dob: Mapped[date] = mapped_column(Date)
    gender: Mapped[str] = mapped_column(String(8))
    married: Mapped[bool] = mapped_column(Boolean, default=False)
    qualifications: Mapped[str] = mapped_column(Text, default="[]")  # JSON list
    expected: Mapped[str] = mapped_column(Text, default="{}")  # JSON {qualification: iso date}
    cpss: Mapped[str] = mapped_column(String(16), default="not_taken")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CalendarToken(Base):
    """Secret token in a user's private calendar URL. /resetcalendar replaces it."""

    __tablename__ = "calendar_tokens"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserRoll(Base):
    """A roll number a user asked Vardi to watch for in lists of one exam cycle (/myroll)."""

    __tablename__ = "user_rolls"
    __table_args__ = (UniqueConstraint("user_id", "exam_key", name="uq_roll_user_exam"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    exam_key: Mapped[str] = mapped_column(String(64), index=True)
    roll_no: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --- Result / merit lists. No DOB column: the extractor drops it at ingest. ---


class ResultList(Base):
    __tablename__ = "lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), unique=True)
    exam_key: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # DocType value, e.g. final_result
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    stated_total: Mapped[int | None] = mapped_column(Integer)
    parsed_total: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))  # ok | partial | unreadable
    problems: Mapped[str | None] = mapped_column(Text)
    course: Mapped[str | None] = mapped_column(String(64))  # e.g. "course starting Jun 2026"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ListRow(Base):
    __tablename__ = "list_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("lists.id"), index=True)
    serial: Mapped[int | None] = mapped_column(Integer)
    roll: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(128))
    numbers: Mapped[str] = mapped_column(Text, default="[]")  # JSON: marks / ranks as printed
    page: Mapped[int] = mapped_column(Integer)


class CompetitorPost(Base):
    """When another alert channel posted the same notice: logged by hand, to measure
    who was first. Only the channel handle and time are kept, never the post text."""

    __tablename__ = "competitor_posts"
    __table_args__ = (UniqueConstraint("channel", "item_id", name="uq_competitor_channel_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(64))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UsageCount(Base):
    """Anonymous daily counters (command uses, risky /check results). No user ids."""

    __tablename__ = "usage_daily"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class AlertLabel(Base):
    """A hand label for a channel alert, for change-detection precision (plan §10)."""

    __tablename__ = "alert_labels"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), primary_key=True)
    label: Mapped[str] = mapped_column(String(16))  # real | duplicate | cosmetic
    note: Mapped[str | None] = mapped_column(Text)
    labelled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
