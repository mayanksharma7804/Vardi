"""/check: matching a forwarded message against notices seen on official sites."""

import asyncio
import hashlib
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx

from vardi.bot.commands import BotContext, handle
from vardi.bot.poller import pdf_to_check, poll_forever
from vardi.check.match import NOT_FOUND, match_items, match_lines, pdf_verdict, words
from vardi.check.scam import strip_links
from vardi.db.models import Document, Item, SourceState, UsageCount, init_db, make_engine
from vardi.detect.normalize import normalize_title
from vardi.notify.telegram import TelegramClient

NOW = datetime(2026, 12, 13, 4, 0, tzinfo=UTC)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add_all([SourceState(id="afcat", status="ok"), SourceState(id="upsc", status="ok")])
    s.flush()
    return s


def _item(s, iid, title, *, source="afcat", days_ago=3, sha=None, now=NOW):
    s.add(Item(id=iid, source_id=source, key=f"k{iid}", title_raw=title, title_norm=normalize_title(title),
               type="notification", type_conf=0.9, first_seen_at=now - timedelta(days=days_ago),
               document_sha256=sha))
    s.flush()


def test_words():
    assert words("AFCAT 01/2027 Notification for the Flying Branch") == {
        "afcat", "01/2027", "notification", "flying", "branch"}
    assert "a" not in words("a b 7") and "7" in words("a b 7")


def test_forwarded_message_matches_official_title():
    s = _session()
    _item(s, 1, "AFCAT 01/2027 Notification (Flying, Ground Duty)", sha="ab" * 32)
    _item(s, 2, "CDS (I) 2027 Notification", source="upsc")
    _item(s, 3, "AFCAT 01/2025 Notification (Flying, Ground Duty)", days_ago=500)  # too old
    msg = "🔥 AFCAT 01/2027 notification out! Flying and Ground Duty, apply before 30 Dec. Share with friends"
    [m] = match_items(s, msg, now=NOW)
    assert m.item_id == 1 and m.share == 1.0
    assert m.render().endswith("(afcat, first seen 10 Dec 2026) · /doc 1")


def test_partial_overlap_and_short_titles_do_not_match():
    s = _session()
    _item(s, 1, "AFCAT 01/2027 Notification (Flying, Ground Duty)")
    _item(s, 2, "Notification")  # too short to ever match
    assert match_items(s, "AFCAT 02/2027 notification for ground duty posts", now=NOW) == []
    assert match_lines(s, "AFCAT 02/2027 notification for ground duty posts", now=NOW) == [NOT_FOUND]


def test_bare_link_is_not_text_matched():
    s = _session()
    assert strip_links("see https://afcat-gov.online/apply now").split() == ["see", "now"]
    assert match_lines(s, "https://afcat-gov.online/apply-now", now=NOW) == []


def test_check_command_shows_match():
    s = _session()
    # /check uses the real clock, so the notice is "seen" now
    _item(s, 1, "Indian Navy 10+2 B.Tech Cadet Entry Scheme January 2028 course", days_ago=0, now=datetime.now(UTC))
    ctx = BotContext(official_hosts=frozenset({"www.joinindiannavy.gov.in"}))
    out = handle(s, 9, "/check Navy 10+2 B.Tech cadet entry scheme January 2028 course apply now", ctx)
    assert "📄 Matches a notice on a tracked official site" in out
    assert out.rstrip().endswith("Always confirm on the official website.")


# --- forwarded PDFs -----------------------------------------------------------

PDF = b"%PDF-1.4 official notice bytes"
SHA = hashlib.sha256(PDF).hexdigest()


def _doc_update(update_id=1, chat_type="private", mime="application/pdf", name="notice.pdf"):
    return {"update_id": update_id, "message": {
        "chat": {"id": 42, "type": chat_type}, "from": {"id": 42, "is_bot": False},
        "document": {"file_id": "FILE1", "mime_type": mime, "file_name": name, "file_size": len(PDF)}}}


def test_pdf_to_check_filters():
    assert pdf_to_check(_doc_update()) == (42, 42, "FILE1")
    assert pdf_to_check(_doc_update(mime="application/octet-stream", name="NOTICE.PDF")) == (42, 42, "FILE1")
    assert pdf_to_check(_doc_update(chat_type="group")) is None
    assert pdf_to_check(_doc_update(mime="image/png", name="a.png")) is None
    assert pdf_to_check({"update_id": 1, "message": {"chat": {"id": 1, "type": "private"}, "text": "hi"}}) is None


def test_pdf_verdict_known_and_unknown():
    s = _session()
    assert "not an exact copy" in pdf_verdict(s, PDF)
    s.add(Document(sha256=SHA, url="https://afcat.cdac.in/AFCAT/x.pdf", size=len(PDF)))
    _item(s, 5, "AFCAT 01/2027 Notification", sha=SHA)
    out = pdf_verdict(s, PDF)
    assert f"✅ SHA-256 {SHA[:8]}…{SHA[-4:]}: the same file, byte for byte, that Vardi downloaded from afcat.cdac.in" in out
    assert "“AFCAT 01/2027 Notification” (first seen 10 Dec 2026) · /doc 5" in out
    assert "not an exact copy" in pdf_verdict(s, PDF + b" edited")


class _Stop(Exception):
    pass


def test_poll_loop_checks_a_forwarded_pdf():
    make = init_db(make_engine(":memory:"))
    with make() as s:
        s.add(SourceState(id="afcat", status="ok"))
        s.add(Document(sha256=SHA, url="https://afcat.cdac.in/AFCAT/x.pdf", size=len(PDF)))
        s.commit()
    ctx = BotContext(official_hosts=frozenset())
    base = "https://api.telegram.org/botTEST:TOKEN"
    with respx.mock:
        respx.post(f"{base}/getUpdates").mock(side_effect=[
            httpx.Response(200, json={"ok": True, "result": [_doc_update(update_id=7)]}),
            httpx.Response(200, json={"ok": False, "error_code": 502, "description": "Bad Gateway"}),
        ])
        respx.post(f"{base}/getFile").respond(200, json={"ok": True, "result": {
            "file_id": "FILE1", "file_size": len(PDF), "file_path": "documents/file_1.pdf"}})
        respx.get("https://api.telegram.org/file/botTEST:TOKEN/documents/file_1.pdf").respond(200, content=PDF)
        sent = respx.post(f"{base}/sendMessage").respond(200, json={"ok": True, "result": {}})

        async def stop(_s):
            raise _Stop

        async def go():
            client = TelegramClient("TEST:TOKEN")
            try:
                await poll_forever(make, client, ctx, sleep=stop)
            finally:
                await client.aclose()

        with pytest.raises(_Stop):
            asyncio.run(go())

    body = json.loads(sent.calls[0].request.content)
    assert body["chat_id"] == "42" and "byte for byte" in body["text"]
    with make() as s:
        assert s.get(UsageCount, (date.today(), "check_pdf")).count == 1


def test_oversized_file_is_refused():
    base = "https://api.telegram.org/botTEST:TOKEN"

    async def go():
        client = TelegramClient("TEST:TOKEN")
        try:
            return await client.download_file("F", max_bytes=10)
        finally:
            await client.aclose()

    with respx.mock:
        respx.post(f"{base}/getFile").respond(200, json={"ok": True, "result": {"file_size": 11, "file_path": "x"}})
        with pytest.raises(Exception, match="too large"):
            asyncio.run(go())
