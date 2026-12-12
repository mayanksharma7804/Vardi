"""Daily PDF re-check: a file replaced at the same link becomes an "updated" alert."""

import asyncio
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import respx
from pdfgen import make_pdf
from sqlalchemy import select

from vardi.db.models import Document, Fact, Item, Outbox, SourceState, init_db, make_engine
from vardi.detect.normalize import normalize_title
from vardi.docs.recheck import queue_updates, recheck_documents, recheck_due
from vardi.docs.store import sha256_bytes
from vardi.fetch.client import PoliteFetcher
from vardi.users.store import subscribe

SITE = "https://afcat.cdac.in"
NOW = datetime(2026, 12, 20, 1, 30, tzinfo=UTC)  # 07:00 IST
OLD = make_pdf([["AFCAT 01/2027", "Last date for receipt of online applications: 30.12.2026"]])
NEW = make_pdf([["AFCAT 01/2027", "Last date for receipt of online applications: 06.01.2027"]])
LM = "Sun, 13 Dec 2026 03:50:00 GMT"


async def _nosleep(_s):
    return None


def _setup():
    s = init_db(make_engine(":memory:"))()
    s.add(SourceState(id="afcat", status="ok"))
    s.add(Document(sha256=sha256_bytes(OLD), url=f"{SITE}/n.pdf", size=len(OLD), http_last_modified=LM))
    s.flush()

    def item(iid, path, *, typ="notification", days_ago=5, title="AFCAT 01/2027 Notification"):
        s.add(Item(id=iid, source_id="afcat", key=f"k{iid}", url=f"{SITE}/{path}", title_raw=title,
                   title_norm=normalize_title(title), type=typ, type_conf=0.9, document_sha256=sha256_bytes(OLD),
                   first_seen_at=NOW - timedelta(days=days_ago)))

    item(1, "n.pdf")  # replaced
    item(2, "same.pdf")  # unchanged: 304
    item(3, "old.pdf", days_ago=90)  # too old: not fetched
    item(4, "admit.pdf", typ="admit_card")  # not a type that is re-checked
    item(5, "broken.pdf")  # now serves an HTML error page
    s.flush()
    s.add(Fact(exam_key="afcat-2027-1", field="apply_end", value=json.dumps("2026-12-30"), confidence=0.9,
               method="anchor:0", document_sha256=sha256_bytes(OLD), item_id=1))
    s.flush()
    return s


def test_recheck_finds_replaced_pdf_and_alerts(tmp_path):
    s = _setup()
    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        replaced = respx.get(f"{SITE}/n.pdf").respond(200, content=NEW, headers={"last-modified": LM})
        respx.get(f"{SITE}/same.pdf").respond(304)
        respx.get(f"{SITE}/broken.pdf").respond(200, content=b"<html>Service unavailable</html>")
        old = respx.get(f"{SITE}/old.pdf").respond(200, content=NEW)
        admit = respx.get(f"{SITE}/admit.pdf").respond(200, content=NEW)

        async def go():
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await recheck_documents(s, f, now=NOW, docs_dir=tmp_path)

        updates = asyncio.run(go())

    assert replaced.calls[0].request.headers["if-modified-since"] == LM
    assert old.call_count == 0 and admit.call_count == 0
    [u] = updates
    assert u.item.id == 1 and u.new_sha256 == sha256_bytes(NEW) and u.exam_key == "afcat-2027-1"
    assert s.get(Item, 1).document_sha256 == sha256_bytes(NEW)
    assert s.get(Item, 2).document_sha256 == sha256_bytes(OLD)
    assert s.get(Document, sha256_bytes(NEW)) is not None and (tmp_path / f"{sha256_bytes(NEW)}.pdf").exists()
    assert [(c.field, c.old, c.new) for c in u.changes] == [("apply_end", "30 Dec 2026", "06 Jan 2027")]

    assert queue_updates(s, updates, "@vardi") == 1
    assert queue_updates(s, updates, "@vardi") == 0  # idempotent
    text = s.scalars(select(Outbox.text)).one()
    assert text.startswith("📝 PDF UPDATED · AFCAT 01/2027 Notification")
    assert "Last date: 30 Dec 2026 → 06 Jan 2027 [p.1]" in text and "/doc 1" in text


def test_recheck_due_once_a_day_after_0630_ist():
    assert not recheck_due(datetime(2026, 12, 20, 0, 30, tzinfo=UTC), None)  # 06:00 IST
    assert recheck_due(datetime(2026, 12, 20, 1, 0, tzinfo=UTC), None)  # 06:30 IST
    assert not recheck_due(datetime(2026, 12, 20, 10, 0, tzinfo=UTC), date(2026, 12, 20))
    assert recheck_due(datetime(2026, 12, 21, 1, 30, tzinfo=UTC), date(2026, 12, 20))


def test_unreachable_site_is_skipped(tmp_path):
    s = _setup()
    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        respx.get(url__startswith=SITE).mock(side_effect=httpx.ConnectError("down"))

        async def go():
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0, retries=0) as f:
                return await recheck_documents(s, f, now=NOW, docs_dir=tmp_path)

        assert asyncio.run(go()) == []


def test_worker_queues_update_and_moves_reminders(tmp_path):
    from vardi.settings import Settings
    from vardi.worker import queue_pdf_updates

    s = _setup()
    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        respx.get(f"{SITE}/n.pdf").respond(200, content=NEW)
        respx.get(url__startswith=SITE).respond(304)

        async def go():
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await recheck_documents(s, f, now=NOW, docs_dir=tmp_path)

        updates = asyncio.run(go())
    assert queue_pdf_updates(s, Settings(), updates) == 0  # no channel, no followers
    subscribe(s, 77, "afcat")
    s.get(Item, 1).exam_key = "afcat-2027-1"
    assert queue_pdf_updates(s, Settings(channel_id="@vardi"), updates, now=NOW) == 2  # channel + 1 follower
    keys = s.scalars(select(Outbox.idempotency_key)).all()
    assert any(k.startswith("item:1:pdf:") and k.endswith(":user:77") for k in keys)
    assert any(k.startswith("item:1:pdf:") and not k.endswith(":user:77") for k in keys)
    assert any(k.startswith("reminder:@vardi:afcat-2027-1:apply_end:2027-01-06") for k in keys)
    assert queue_pdf_updates(s, Settings(admin_chat_id="9"), updates, now=NOW) == 1  # DMs already queued
    admin = s.scalars(select(Outbox).where(Outbox.chat_id == "9")).one()
    assert admin.text.startswith("📝 PDF re-check: 1 file(s) replaced at the same link\n• /doc 1 AFCAT 01/2027")


def test_recheck_limit_takes_newest_first(tmp_path):
    s = _setup()
    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        route = respx.get(url__startswith=SITE).respond(304)

        async def go():
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await recheck_documents(s, f, now=NOW, docs_dir=tmp_path, limit=1)

        assert asyncio.run(go()) == []
    assert route.call_count == 1 and route.calls[0].request.url.path == "/broken.pdf"  # item 5: newest id, same day


def test_corrupt_new_file_is_skipped_not_fatal(tmp_path):
    s = _setup()
    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        respx.get(f"{SITE}/n.pdf").respond(200, content=b"%PDF-1.4 truncated garbage")
        respx.get(url__startswith=SITE).respond(304)

        async def go():
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await recheck_documents(s, f, now=NOW, docs_dir=tmp_path)

        assert asyncio.run(go()) == []
    assert s.get(Item, 1).document_sha256 == sha256_bytes(OLD)  # unchanged: tried again tomorrow
