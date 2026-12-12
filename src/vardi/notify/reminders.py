"""Telegram reminders before deadlines (T-7, T-3, T-1 at 09:00 IST).

Reminders are ordinary outbox rows with a future ``next_attempt_at``. The idempotency
key contains the deadline itself, so after a corrigendum (new last date) the new
reminders get new keys, and unsent reminders for the old date are deleted.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from html import escape
from typing import NamedTuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from vardi.db.models import Outbox, utcnow
from vardi.exams.facts import current_facts
from vardi.notify.outbox import enqueue

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # no DST; needs no tz database
OFFSETS_DAYS = (7, 3, 1)
SEND_AT = time(9, 0)
REMINDER_FIELDS = {"apply_end": "Last date to apply", "exam_date": "Exam date"}


class ReminderPlan(NamedTuple):
    queued: int
    cancelled: int


def _key_prefix(exam_key: str, field: str, chat_id: str) -> str:
    return f"reminder:{chat_id}:{exam_key}:{field}:"


def reminder_text(exam_key: str, field: str, on: date, days_left: int) -> str:
    when = "tomorrow" if days_left == 1 else f"in {days_left} days"
    return (f"⏰ Reminder · {exam_key}\n"
            f"{REMINDER_FIELDS[field]}: {on:%d %b %Y} ({when}).\n"
            "Use only the official website. ⚠️ Vardi is unofficial.")


def schedule_reminders(session: Session, exam_key: str, chat_id: str, *,
                       now: datetime | None = None) -> ReminderPlan:
    """Bring this chat's reminders for ``exam_key`` in line with the current facts."""
    now = now or utcnow()
    facts = current_facts(session, exam_key)
    queued = cancelled = 0
    for field in REMINDER_FIELDS:
        prefix = _key_prefix(exam_key, field, chat_id)
        wanted: set[str] = set()
        fact = facts.get(field)
        if fact is not None:
            on = date.fromisoformat(json.loads(fact.value))
            for n in OFFSETS_DAYS:
                send_at = datetime.combine(on - timedelta(days=n), SEND_AT, IST).astimezone(UTC)
                if send_at <= now:
                    continue  # never send a "3 days left" message late
                key = f"{prefix}{on.isoformat()}:T-{n}"
                wanted.add(key)
                # outbox messages are sent with parse_mode=HTML
                if enqueue(session, key=key, chat_id=chat_id, kind="reminder",
                           text=escape(reminder_text(exam_key, field, on, n), quote=False),
                           send_at=send_at):
                    queued += 1
        stale = session.scalars(
            select(Outbox.id).where(Outbox.idempotency_key.startswith(prefix, autoescape=True),
                                    Outbox.sent_at.is_(None),
                                    Outbox.idempotency_key.not_in(wanted))
        ).all()
        if stale:
            session.execute(delete(Outbox).where(Outbox.id.in_(stale)))
            cancelled += len(stale)
    return ReminderPlan(queued, cancelled)
