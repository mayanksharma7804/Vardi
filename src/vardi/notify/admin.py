"""Daily admin summary (08:00 IST) for the private admin chat: is everything healthy?"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from html import escape

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vardi.catalog.entries import CatalogueFile
from vardi.catalog.mismatch import render_catalogue_check
from vardi.db.models import (
    FetchRun,
    Item,
    Outbox,
    ResultList,
    SourceState,
    Subscription,
    User,
    utcnow,
)
from vardi.eval.latency import dur, percentile, pipeline_latency
from vardi.notify.outbox import MAX_ATTEMPTS, enqueue
from vardi.notify.reminders import IST
from vardi.users.usage import command_line, counts

SUMMARY_AT = time(8, 0)
STALE_AFTER = timedelta(hours=6)  # a source with no success for this long needs a look


@dataclass(frozen=True)
class SourceHealth:
    id: str
    status: str
    last_success_at: datetime | None
    runs_24h: int
    errors_24h: int
    last_error: str | None


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _count(session: Session, stmt) -> int:
    return session.scalar(stmt) or 0


def source_health(session: Session, since: datetime) -> list[SourceHealth]:
    out = []
    for st in session.scalars(select(SourceState).order_by(SourceState.id)):
        runs = _count(session, select(func.count()).select_from(FetchRun)
                      .where(FetchRun.source_id == st.id, FetchRun.started_at >= since))
        errors = _count(session, select(func.count()).select_from(FetchRun)
                        .where(FetchRun.source_id == st.id, FetchRun.started_at >= since,
                               FetchRun.error.is_not(None)))
        out.append(SourceHealth(st.id, st.status, _aware(st.last_success_at), runs, errors, st.last_error))
    return out


def build_admin_summary(session: Session, now: datetime | None = None, *,
                        catalogue: Callable[[], CatalogueFile] | None = None) -> str:
    """``catalogue`` loads config/entries.yaml; its disagreements with notices are listed."""
    now = now or utcnow()
    since = now - timedelta(hours=24)
    lines = [f"🛠️ Vardi daily check · {now.astimezone(IST):%d %b %Y %H:%M} IST"]

    problems = []
    for h in source_health(session, since):
        stale = h.last_success_at is None or now - h.last_success_at > STALE_AFTER
        if h.status in ("error", "degraded") or stale or h.errors_24h:
            last = f"{h.last_success_at.astimezone(IST):%d %b %H:%M}" if h.last_success_at else "never"
            detail = f" — {h.last_error[:80]}" if h.last_error else ""
            problems.append(f"• {h.id}: {h.status}, last ok {last}, errors {h.errors_24h}/{h.runs_24h}{detail}")
    lines.append("\nSources: all healthy" if not problems else f"\nSources needing a look ({len(problems)}):")
    lines += problems

    new_items = _count(session, select(func.count()).select_from(Item)
                       .where(Item.first_seen_at >= since, Item.is_baseline.is_(False)))
    sent = _count(session, select(func.count()).select_from(Outbox).where(Outbox.sent_at >= since))
    waiting = _count(session, select(func.count()).select_from(Outbox)
                     .where(Outbox.sent_at.is_(None), Outbox.attempts > 0, Outbox.attempts < MAX_ATTEMPTS))
    dead = _count(session, select(func.count()).select_from(Outbox)
                  .where(Outbox.sent_at.is_(None), Outbox.attempts >= MAX_ATTEMPTS, Outbox.created_at >= since))
    lines.append(f"\nLast 24 h: {new_items} new notices, {sent} messages sent")
    if lat := pipeline_latency(session, since):
        lines.append(f"Alert latency: p50 {dur(percentile(lat, 50))}, p95 {dur(percentile(lat, 95))} "
                     f"({len(lat)} alerts)")
    if waiting or dead:
        lines.append(f"⚠️ Messages retrying: {waiting}, given up: {dead}")

    bad_lists = session.scalars(select(ResultList).where(ResultList.created_at >= since,
                                                         ResultList.status != "ok")).all()
    for rl in bad_lists:
        why = f": {rl.problems[:80]}" if rl.problems else ""
        lines.append(f"⚠️ List {rl.kind} ({rl.exam_key or 'no exam'}) is {rl.status}{why}")

    users = _count(session, select(func.count()).select_from(User))
    subs = _count(session, select(func.count()).select_from(Subscription))
    lines.append(f"Users: {users}, subscriptions: {subs}")
    yesterday = now.astimezone(IST).date() - timedelta(days=1)
    used = counts(session, yesterday, yesterday)
    if used:
        risky = f"; risky /check {used.get('check:risky', 0)}/{used['check']}" if used.get("check") else ""
        lines.append(f"Bot use yesterday: {command_line(used)}{risky}")

    if catalogue is not None:
        try:
            cat = catalogue()
        except Exception as e:  # a broken catalogue must not stop the summary
            lines.append(f"📚 config/entries.yaml could not be loaded: {str(e)[:200]}")
        else:
            lines += render_catalogue_check(session, cat, now)
    return "\n".join(lines)


def queue_admin_summary(session: Session, chat_id: str, *, now: datetime | None = None,
                        catalogue: Callable[[], CatalogueFile] | None = None) -> bool:
    """Queue today's summary once it is past 08:00 IST. Idempotent per day."""
    now = now or utcnow()
    local = now.astimezone(IST)
    if local.time() < SUMMARY_AT:
        return False
    key = f"admin-daily:{local.date().isoformat()}:{chat_id}"
    if session.scalar(select(Outbox.id).where(Outbox.idempotency_key == key)) is not None:
        return False  # skip building the text again on every tick
    text = escape(build_admin_summary(session, now, catalogue=catalogue), quote=False)  # outbox uses parse_mode=HTML
    return enqueue(session, key=key, chat_id=chat_id, kind="admin", text=text)
