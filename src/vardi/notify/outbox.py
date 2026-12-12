"""Queue messages in the outbox and deliver them with retries and rate limits."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vardi.db.models import Outbox, utcnow
from vardi.notify.telegram import TelegramClient, TelegramError

MAX_ATTEMPTS = 8
# Telegram: ~30 msg/s per bot overall; groups/channels ~20 msg/min. Stay well under both.
GLOBAL_MIN_GAP_S = 0.05
PER_CHAT_MIN_GAP_S = 3.1


def enqueue(session: Session, *, key: str, chat_id: str, kind: str, text: str,
            item_id: int | None = None, send_at: datetime | None = None) -> bool:
    """Queue a message (optionally not before ``send_at``, UTC).

    Returns False if a message with this key was already queued.
    """
    try:
        with session.begin_nested():
            session.add(Outbox(idempotency_key=key, chat_id=chat_id, kind=kind, text=text,
                               item_id=item_id, next_attempt_at=send_at or utcnow()))
        return True
    except IntegrityError:
        return False


def _aware(dt: datetime) -> datetime:
    # SQLite drops tzinfo on read; stored values are UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def pending(session: Session, limit: int = 100) -> list[Outbox]:
    """Unsent messages whose send/retry time has come, oldest first.

    The time filter runs in SQL so that many future-dated reminders can never
    crowd due messages out of the batch. (SQLite stores these UTC values without
    an offset, so the string comparison is chronological.)
    """
    now = utcnow()
    candidates = session.scalars(
        select(Outbox)
        .where(Outbox.sent_at.is_(None), Outbox.attempts < MAX_ATTEMPTS,
               Outbox.next_attempt_at <= now)
        .order_by(Outbox.id)
        .limit(limit)
    )
    return [m for m in candidates if _aware(m.next_attempt_at) <= now]


async def drain(session: Session, client: TelegramClient, *, sleep=asyncio.sleep,
                limit: int = 100) -> dict[str, int]:
    """Send due messages oldest-first. Returns counts of sent / failed."""
    sent = failed = 0
    last_by_chat: dict[str, float] = {}
    last_any = 0.0
    for msg in pending(session, limit):
        now = time.monotonic()
        wait = max(GLOBAL_MIN_GAP_S - (now - last_any),
                   PER_CHAT_MIN_GAP_S - (now - last_by_chat.get(msg.chat_id, -1e9)), 0)
        if wait:
            await sleep(wait)
        msg.attempts += 1
        try:
            await client.send_message(msg.chat_id, msg.text)
            msg.sent_at, msg.error = utcnow(), None
            sent += 1
        except TelegramError as exc:
            msg.error = str(exc)
            delay = exc.retry_after or min(30 * 2 ** (msg.attempts - 1), 3600)
            msg.next_attempt_at = utcnow() + timedelta(seconds=delay)
            failed += 1
        last_any = last_by_chat[msg.chat_id] = time.monotonic()
        session.commit()
    return {"sent": sent, "failed": failed}
