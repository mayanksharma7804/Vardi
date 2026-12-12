"""The watcher worker: run due sources, queue alerts, drain the outbox.

Scheduling is a simple asyncio loop: each source runs every ``interval_min`` minutes
with random jitter, so requests never line up on the minute.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime
from html import escape
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from vardi.catalog.entries import read_catalogue
from vardi.config import Source, load_sources
from vardi.db.models import utcnow
from vardi.docs.recheck import (
    PdfUpdate,
    format_update,
    queue_updates,
    recheck_documents,
    recheck_due,
)
from vardi.enrich import Enrichment, enrich_item
from vardi.exams.lifecycle import family_of, load_lifecycles
from vardi.fetch.client import PoliteFetcher
from vardi.lists.store import notify_watchers
from vardi.notify.admin import queue_admin_summary
from vardi.notify.digest import queue_sitrep
from vardi.notify.format import format_degraded_alert, format_item_alert
from vardi.notify.outbox import drain, enqueue
from vardi.notify.reminders import IST, REMINDER_FIELDS, schedule_reminders
from vardi.notify.telegram import TelegramClient
from vardi.pipeline import CycleResult, run_source_once
from vardi.settings import Settings
from vardi.users.store import subscribers

log = logging.getLogger("vardi.worker")

# Sources that are only cross-checks never alert the public channel.
NO_ALERT_SOURCES = {"employment-news"}


def queue_alerts(session: Session, result: CycleResult, source: Source, settings: Settings,
                 enrichments: dict[int, Enrichment] | None = None) -> int:
    queued = 0
    enrichments = enrichments or {}
    if source.id not in NO_ALERT_SOURCES:
        families = load_lifecycles()
        for item in result.new_items:
            text = format_item_alert(item, source, enrichments.get(item.id))
            if settings.channel_id:
                follow = None
                if settings.bot_username and item.exam_key:
                    fam = family_of(item.exam_key, families).id
                    follow = (fam, f"https://t.me/{settings.bot_username}?start={fam}")
                channel_text = format_item_alert(item, source, enrichments.get(item.id), follow=follow)
                queued += enqueue(session, key=f"item:{item.id}:channel", chat_id=settings.channel_id,
                                  kind="item", text=channel_text, item_id=item.id)
            if item.exam_key:  # personal DMs to subscribers of this exam family
                for uid in subscribers(session, family_of(item.exam_key, families).id):
                    queued += enqueue(session, key=f"item:{item.id}:user:{uid}", chat_id=str(uid),
                                      kind="item_dm", text=text, item_id=item.id)
    if settings.admin_chat_id and result.status == "degraded":
        reason = (result.diff.suspicious if result.diff and result.diff.suspicious
                  else "parser fell back to generic")
        day = time.strftime("%Y-%m-%d")
        queued += enqueue(session, key=f"degraded:{source.id}:{day}", chat_id=settings.admin_chat_id,
                          kind="admin", text=format_degraded_alert(source, reason))
    session.commit()
    return queued


def update_reminders(session: Session, settings: Settings, enrichments: dict[int, Enrichment]) -> int:
    """Re-plan channel reminders for every exam whose deadlines just changed."""
    if not settings.channel_id:
        return 0
    keys = {en.exam_key for en in enrichments.values()
            if en.exam_key and any(c.field in REMINDER_FIELDS for c in en.changes)}
    queued = sum(schedule_reminders(session, k, settings.channel_id).queued for k in sorted(keys))
    session.commit()
    return queued


async def run_cycle(session: Session, fetcher: PoliteFetcher, sources: list[Source],
                    settings: Settings, telegram: TelegramClient | None, *,
                    docs_dir: Path | None = None) -> list[CycleResult]:
    raw = await asyncio.gather(*(run_source_once(fetcher, session, s) for s in sources), return_exceptions=True)
    results: list[CycleResult] = []
    for s, r in zip(sources, raw, strict=True):
        if isinstance(r, Exception):  # one broken source must not stop the others (or crash-loop the worker)
            log.error("source %s failed: %r", s.id, r)
            results.append(CycleResult(s.id, "error", [], error=f"{type(r).__name__}: {r}"[:300]))
        elif isinstance(r, BaseException):
            raise r  # cancellation / interrupt
        else:
            results.append(r)
    by_id = {s.id: s for s in sources}
    for r in results:
        enrichments = {}
        if r.source_id not in NO_ALERT_SOURCES:
            for item in r.new_items:
                enrichments[item.id] = await enrich_item(session, fetcher, item, docs_dir=docs_dir,
                                                         ocr=settings.ocr)
        session.commit()
        queue_alerts(session, r, by_id[r.source_id], settings, enrichments)
        update_reminders(session, settings, enrichments)
        for item in r.new_items:
            en = enrichments.get(item.id)
            if en is not None and en.list_doc is not None:
                notify_watchers(session, item, en.list_doc, en.list_result)
        session.commit()
    if telegram is not None:
        await drain(session, telegram)
    return list(results)


def queue_pdf_updates(session: Session, settings: Settings, updates: list[PdfUpdate], *,
                      now: datetime | None = None) -> int:
    """Alerts for replaced PDFs (channel + DMs to the exam's followers); a changed deadline
    moves its reminders, as a corrigendum does."""
    if not updates:
        return 0
    queued = 0
    if settings.channel_id:
        queued += queue_updates(session, updates, settings.channel_id)
    families = load_lifecycles()
    for u in updates:
        if u.item.exam_key:
            text = format_update(u)
            for uid in subscribers(session, family_of(u.item.exam_key, families).id):
                queued += enqueue(session, key=f"item:{u.item.id}:pdf:{u.new_sha256[:16]}:user:{uid}",
                                  chat_id=str(uid), kind="item_dm", text=text, item_id=u.item.id)
    if settings.admin_chat_id:  # a silent replacement is worth a human look at the PDF
        lines = [f"📝 PDF re-check: {len(updates)} file(s) replaced at the same link"]
        lines += [f"• /doc {u.item.id} {escape(u.item.title_raw[:80], quote=False)} "
                  f"({len(u.changes)} date change(s))" for u in updates[:20]]
        queued += enqueue(session, key=f"admin-recheck:{'-'.join(u.new_sha256[:8] for u in updates)[:100]}",
                          chat_id=settings.admin_chat_id, kind="admin", text="\n".join(lines))
    if settings.channel_id:
        keys = {u.exam_key for u in updates if u.exam_key and any(c.field in REMINDER_FIELDS for c in u.changes)}
        for key in sorted(keys):
            schedule_reminders(session, key, settings.channel_id, now=now)
    return queued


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
    last_recheck = None  # IST date of the last PDF re-check
    async with PoliteFetcher() as fetcher:
        while True:
            if recheck_due(utcnow(), last_recheck):
                last_recheck = utcnow().astimezone(IST).date()
                try:
                    updates = await recheck_documents(session, fetcher)
                    queue_pdf_updates(session, settings, updates)
                    session.commit()
                    log.info("PDF re-check: %d changed", len(updates))
                except Exception:  # never let the daily extra stop the watcher
                    session.rollback()
                    log.exception("PDF re-check failed; next try tomorrow")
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
            if settings.channel_id and queue_sitrep(session, settings.channel_id,
                                                    exclude_sources=NO_ALERT_SOURCES):
                session.commit()
            if settings.admin_chat_id and queue_admin_summary(session, settings.admin_chat_id,
                                                       catalogue=read_catalogue):
                session.commit()
            if not due and telegram is not None:
                await drain(session, telegram)  # due retries, reminders and the SitRep
            await asyncio.sleep(tick_s)
