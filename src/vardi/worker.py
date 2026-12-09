"""The watcher worker: run due sources, queue alerts, drain the outbox.

Scheduling is a simple asyncio loop: each source runs every ``interval_min`` minutes
with random jitter, so requests never line up on the minute.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time

import httpx
from sqlalchemy.orm import Session

from vardi.config import Source, load_sources
from vardi.fetch.client import PoliteFetcher
from vardi.notify.format import format_degraded_alert, format_item_alert
from vardi.notify.outbox import drain, enqueue
from vardi.notify.telegram import TelegramClient
from vardi.pipeline import CycleResult, run_source_once
from vardi.settings import Settings

log = logging.getLogger("vardi.worker")

# Sources that are only cross-checks never alert the public channel.
NO_ALERT_SOURCES = {"employment-news"}


def queue_alerts(session: Session, result: CycleResult, source: Source, settings: Settings) -> int:
    queued = 0
    if settings.channel_id and source.id not in NO_ALERT_SOURCES:
        for item in result.new_items:
            queued += enqueue(session, key=f"item:{item.id}:channel", chat_id=settings.channel_id,
                              kind="item", text=format_item_alert(item, source), item_id=item.id)
    if settings.admin_chat_id and result.status == "degraded":
        reason = (result.diff.suspicious if result.diff and result.diff.suspicious
                  else "parser fell back to generic")
        day = time.strftime("%Y-%m-%d")
        queued += enqueue(session, key=f"degraded:{source.id}:{day}", chat_id=settings.admin_chat_id,
                          kind="admin", text=format_degraded_alert(source, reason))
    session.commit()
    return queued


async def run_cycle(session: Session, fetcher: PoliteFetcher, sources: list[Source],
                    settings: Settings, telegram: TelegramClient | None) -> list[CycleResult]:
    results = await asyncio.gather(*(run_source_once(fetcher, session, s) for s in sources))
    by_id = {s.id: s for s in sources}
    for r in results:
        queue_alerts(session, r, by_id[r.source_id], settings)
    if telegram is not None:
        await drain(session, telegram)
    return list(results)


async def ping_healthcheck(url: str) -> None:
    if not url:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.get(url)
    except httpx.HTTPError:
        log.warning("healthcheck ping failed")


async def run_forever(session: Session, settings: Settings, *, tick_s: float = 30.0) -> None:
    sources = [s for s in load_sources() if s.enabled]
    next_due = {s.id: time.monotonic() + random.uniform(0, 60) for s in sources}
    telegram = TelegramClient(settings.bot_token) if settings.telegram_enabled else None
    async with PoliteFetcher() as fetcher:
        while True:
            now = time.monotonic()
            due = [s for s in sources if next_due[s.id] <= now]
            if due:
                results = await run_cycle(session, fetcher, due, settings, telegram)
                for s in due:
                    jitter = random.uniform(-0.15, 0.15) * s.interval_min * 60
                    next_due[s.id] = time.monotonic() + s.interval_min * 60 + jitter
                for r in results:
                    log.info("%s %s new=%d", r.source_id, r.status, len(r.new_items))
                await ping_healthcheck(settings.healthcheck_url)
            elif telegram is not None:
                await drain(session, telegram)  # retries due
            await asyncio.sleep(tick_s)
