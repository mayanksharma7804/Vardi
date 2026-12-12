"""SitRep: the 9 PM daily digest for the public channel.

Lists what was new today (by document type) and the last dates in the next 7 days.
Nothing new and no deadlines → no message (no "nothing happened" spam).
"""

from __future__ import annotations

import json
from collections.abc import Collection
from datetime import UTC, date, datetime, time, timedelta
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.db.models import Fact, Item, utcnow
from vardi.notify.format import _TYPE_LABEL as TYPE_LABEL
from vardi.notify.outbox import enqueue
from vardi.notify.reminders import IST

SITREP_AT = time(21, 0)
DEADLINE_DAYS = 7
MAX_PER_TYPE = 8
MAX_TITLE = 90
FOOTER = "⚠️ Vardi is unofficial. Always verify on the official website."


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), IST).astimezone(UTC)
    return start, start + timedelta(days=1)


def _short(title: str) -> str:
    title = " ".join(title.split())
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1] + "…"


def upcoming_deadlines(session: Session, day: date, days: int = DEADLINE_DAYS) -> list[tuple[date, str]]:
    rows = session.scalars(select(Fact).where(Fact.field == "apply_end", Fact.superseded_by.is_(None)))
    out = []
    for f in rows:
        on = date.fromisoformat(json.loads(f.value))
        if day <= on <= day + timedelta(days=days):
            out.append((on, f.exam_key))
    return sorted(out)


def build_sitrep(session: Session, day: date, *, exclude_sources: Collection[str] = ()) -> str | None:
    start, end = _day_bounds(day)
    items = session.scalars(
        select(Item)
        .where(Item.is_baseline.is_(False), Item.first_seen_at >= start, Item.first_seen_at < end,
               Item.source_id.not_in(list(exclude_sources)))
        .order_by(Item.first_seen_at, Item.id)
    ).all()
    deadlines = upcoming_deadlines(session, day)
    if not items and not deadlines:
        return None

    lines = [f"🗞 Vardi SitRep · {day:%d %b %Y}"]
    if items:
        lines.append(f"\nNew today ({len(items)}):")
        by_type: dict[str, list[Item]] = {}
        for it in items:
            by_type.setdefault(it.type if it.type in TYPE_LABEL else "other", []).append(it)
        for doc_type, (icon, label) in TYPE_LABEL.items():
            group = by_type.get(doc_type, [])
            if not group:
                continue
            lines.append(f"{icon} {label}")
            lines += [f"• {_short(it.title_raw)}" for it in group[:MAX_PER_TYPE]]
            if len(group) > MAX_PER_TYPE:
                lines.append(f"• …and {len(group) - MAX_PER_TYPE} more")
    if deadlines:
        lines.append(f"\nLast dates in the next {DEADLINE_DAYS} days:")
        for on, exam_key in deadlines:
            left = (on - day).days
            when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
            lines.append(f"⏳ {on:%d %b} · {exam_key} ({when})")
    lines.append("\n" + FOOTER)
    return "\n".join(lines)


def queue_sitrep(session: Session, chat_id: str, *, now: datetime | None = None,
                 exclude_sources: Collection[str] = ()) -> bool:
    """Queue today's SitRep once it is past 21:00 IST. Idempotent per day and chat."""
    local = (now or utcnow()).astimezone(IST)
    if local.time() < SITREP_AT:
        return False
    text = build_sitrep(session, local.date(), exclude_sources=exclude_sources)
    if text is None:
        return False
    # outbox messages are sent with parse_mode=HTML; titles can contain & or <
    return enqueue(session, key=f"sitrep:{local.date().isoformat()}:{chat_id}", chat_id=chat_id,
                   kind="sitrep", text=escape(text, quote=False))
