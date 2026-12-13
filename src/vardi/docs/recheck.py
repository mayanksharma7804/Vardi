"""Daily re-check of recent notice PDFs: a file silently replaced at the same link is an
update users must hear about (plan §5.1).

Polite by design: one conditional GET (If-Modified-Since) per PDF, so an unchanged
file costs a 304 with no body, and only recent notifications and corrigenda are checked.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from html import escape
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.classify.rules import DocType
from vardi.db.models import Document, Item, utcnow
from vardi.docs import store as docstore
from vardi.docs.store import NotAPdf, store_pdf
from vardi.docs.text import extract_text
from vardi.exams.facts import Change, record_facts
from vardi.exams.linker import link
from vardi.extract.fields import extract_fields
from vardi.fetch.client import PoliteFetcher
from vardi.notify.outbox import enqueue
from vardi.notify.reminders import IST

log = logging.getLogger("vardi.recheck")

RECHECK_DAYS = 60
MAX_RECHECKS = 40  # per day, newest first: the check runs inside the worker loop
RECHECK_TYPES = (DocType.NOTIFICATION.value, DocType.CORRIGENDUM.value)
RECHECK_AT = time(6, 30)  # IST, once a day
FOOTER = "⚠️ Vardi is unofficial. Always verify with the official PDF."


@dataclass
class PdfUpdate:
    item: Item
    old_sha256: str
    new_sha256: str
    changes: list[Change] = field(default_factory=list)
    exam_key: str | None = None  # cycle key when facts were re-extracted


async def recheck_documents(session: Session, fetcher: PoliteFetcher, *, now: datetime | None = None,
                            days: int = RECHECK_DAYS, docs_dir: Path | None = None,
                            limit: int = MAX_RECHECKS) -> list[PdfUpdate]:
    now = now or utcnow()
    docs_dir = docs_dir or docstore.DOCS_DIR
    items = session.scalars(select(Item).where(
        Item.document_sha256.is_not(None), Item.url.is_not(None), Item.is_baseline.is_(False),
        Item.type.in_(RECHECK_TYPES), Item.first_seen_at >= now - timedelta(days=days),
    ).order_by(Item.first_seen_at.desc(), Item.id.desc()).limit(limit)).all()
    updates = []
    for item in items:
        doc = session.get(Document, item.document_sha256)
        try:
            res = await fetcher.fetch(item.url, last_modified=doc.http_last_modified if doc else None)
        except Exception as exc:  # FetchError, robots, network: try again tomorrow
            log.info("recheck of item %s skipped: %s", item.id, exc)
            continue
        if res.not_modified or res.status == 304 or res.status >= 400:
            continue
        try:
            stored = store_pdf(res.content, res.url, docs_dir=docs_dir, last_modified=res.last_modified)
        except NotAPdf:
            continue  # e.g. the link now serves an error page; not a new version
        if stored.sha256 == item.document_sha256:
            continue
        try:
            text = await asyncio.to_thread(extract_text, stored.path)
        except Exception as exc:  # a corrupt file must not crash the worker (and loop on restart)
            log.warning("recheck of item %s: new file unreadable: %s", item.id, exc)
            continue
        if session.get(Document, stored.sha256) is None:
            session.add(Document(sha256=stored.sha256, url=stored.url, size=stored.size, pages=len(text.pages),
                                 scanned_pages=",".join(map(str, text.scanned_pages)) or None,
                                 http_last_modified=stored.last_modified, pdf_created=text.created))
        changes: list[Change] = []
        lk = link(item.title_norm)
        key = lk.key if lk is not None and lk.cycle else None
        if key:
            changes = record_facts(session, key, extract_fields(text.texts()),
                                   document_sha256=stored.sha256, item_id=item.id)
        updates.append(PdfUpdate(item, item.document_sha256, stored.sha256, changes, key))
        item.document_sha256 = stored.sha256
        session.flush()
    return updates


def format_update(u: PdfUpdate) -> str:
    """HTML-safe channel message."""
    lines = [f"📝 PDF UPDATED · {escape(u.item.title_raw, quote=False)}",
             f"The file at the same official link has changed (SHA-256 <code>{u.old_sha256[:8]}</code> → "
             f"<code>{u.new_sha256[:8]}</code>)."]
    for c in u.changes:
        before = escape(c.old, quote=False) if c.old else "not known"
        lines.append(f"• {escape(c.label, quote=False)}: {before} → {escape(c.new, quote=False)}"
                     + (f" [p.{c.page}]" if c.page else ""))
    if not u.changes:
        lines.append("No change found in the dates Vardi reads; check the PDF for other changes.")
    lines += [f"/doc {u.item.id}", FOOTER]
    return "\n".join(lines)


def queue_updates(session: Session, updates: list[PdfUpdate], chat_id: str) -> int:
    return sum(enqueue(session, key=f"item:{u.item.id}:pdf:{u.new_sha256[:16]}", chat_id=chat_id,
                       kind="item", text=format_update(u), item_id=u.item.id) for u in updates)


def recheck_due(now: datetime, last_day) -> bool:
    """True once per IST day, after RECHECK_AT."""
    local = now.astimezone(IST)
    return local.time() >= RECHECK_AT and local.date() != last_day

