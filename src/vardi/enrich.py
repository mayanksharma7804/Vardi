"""Enrich a new item: link it to an exam, read its PDF, extract fields, record facts.

Result/merit lists are also parsed into rows and stored for /find and /myroll.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from vardi.db.models import Document, Item, ResultList
from vardi.docs import store as docstore
from vardi.docs.ocr import cap_low_confidence, make_ocr
from vardi.docs.store import StoredDoc, download_pdf
from vardi.docs.text import extract_text
from vardi.exams.facts import Change, record_facts
from vardi.exams.linker import link
from vardi.extract.fields import ExtractionResult, extract_fields
from vardi.fetch.client import FetchError, PoliteFetcher
from vardi.lists.course import find_course
from vardi.lists.rows import ListResult, extract_rows
from vardi.lists.store import LIST_KINDS, save_list
from vardi.lists.tables import best_result, extract_tables, rows_from_tables

log = logging.getLogger("vardi.enrich")
_PDF_URL = re.compile(r"(?i)\.pdf(\?|$)")


@dataclass
class Enrichment:
    exam_key: str | None = None
    doc: StoredDoc | None = None
    result: ExtractionResult | None = None
    changes: list[Change] = field(default_factory=list)
    list_result: ListResult | None = None
    list_doc: ResultList | None = None
    error: str | None = None


async def enrich_item(session: Session, fetcher: PoliteFetcher, item: Item, *,
                      docs_dir: Path | None = None, ocr: bool = False) -> Enrichment:
    en = Enrichment()
    lk = link(item.title_norm)
    if lk is not None:
        item.exam_key = en.exam_key = lk.key
    if not item.url or not _PDF_URL.search(item.url):
        return en
    try:
        en.doc = await download_pdf(fetcher, item.url, docs_dir=docs_dir or docstore.DOCS_DIR)
        engine = make_ocr() if ocr else None
        # Text extraction (and OCR) is slow, blocking work: keep the event loop free.
        text = await asyncio.to_thread(extract_text, en.doc.path, ocr_page=engine)
    except (FetchError, Exception) as exc:  # a bad PDF must never block the alert
        en.error = f"{type(exc).__name__}: {exc}"
        log.warning("enrich failed for item %s: %s", item.id, en.error)
        return en
    item.document_sha256 = en.doc.sha256
    if session.get(Document, en.doc.sha256) is None:
        session.add(Document(sha256=en.doc.sha256, url=en.doc.url, size=en.doc.size,
                             pages=len(text.pages),
                             scanned_pages=",".join(map(str, text.scanned_pages)) or None,
                             http_last_modified=en.doc.last_modified))
    en.result = extract_fields(text.texts())
    if engine is not None and engine.confidence:
        cap_low_confidence(en.result, engine.confidence)
    # Only cycle-specific keys get facts; a bare family ("afcat") is too vague to update.
    if lk is not None and lk.cycle:
        en.changes = record_facts(session, lk.key, en.result, document_sha256=en.doc.sha256,
                                  item_id=item.id)
    if item.type in LIST_KINDS:
        pages = text.texts()
        text_res = extract_rows(pages)
        # Ruled tables survive wrapped names and odd column orders; keep the better reading.
        tables = await asyncio.to_thread(extract_tables, en.doc.path)
        table_res = rows_from_tables(tables, heading_text=pages[0] if pages else "") if tables else None
        en.list_result = best_result(text_res, table_res)
        course = find_course(item.title_raw) or (find_course(pages[0]) if pages else None)
        en.list_doc = save_list(session, item, en.list_result, course=course)
    session.flush()
    return en
