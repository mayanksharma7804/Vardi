"""/doc: find a stored PDF, upload it once, then resend by Telegram file_id."""

import asyncio
import json

import httpx
import respx
from pdfgen import make_pdf

from vardi.bot.commands import BotContext, DocReply, find_document, handle
from vardi.bot.poller import send_doc
from vardi.db.models import Document, Item, SourceState, init_db, make_engine
from vardi.docs.store import store_pdf
from vardi.notify.telegram import TelegramClient

BASE = "https://api.telegram.org/botTEST:TOKEN"
PDF = make_pdf([["AFCAT 01/2027 notification (test document)"]])


def _setup(tmp_path):
    make = init_db(make_engine(tmp_path / "t.db"))
    stored = store_pdf(PDF, "https://afcat.cdac.in/x.pdf", docs_dir=tmp_path)
    with make() as s:
        s.add(SourceState(id="afcat"))
        s.flush()
        s.add(Document(sha256=stored.sha256, url=stored.url, size=stored.size, pages=1))
        s.add(Item(id=412, source_id="afcat", key="k", url=stored.url, title_raw="AFCAT <01/2027> notice",
                   title_norm="afcat 01/2027 notice", type="notification", type_conf=0.9,
                   document_sha256=stored.sha256))
        s.commit()
    return make, stored.sha256


def test_find_by_item_id_or_hash_prefix(tmp_path):
    make, sha = _setup(tmp_path)
    with make() as s:
        assert find_document(s, "412")[0].sha256 == sha
        doc, item = find_document(s, sha[:8].upper())
        assert doc.sha256 == sha and item.id == 412
        assert find_document(s, sha[:7]) is None  # too short to be safe
        assert find_document(s, "413") is None
        assert find_document(s, "../etc/passwd") is None

        reply = handle(s, 1, "/doc 412", BotContext(official_hosts=frozenset(), docs_dir=tmp_path))
        assert isinstance(reply, DocReply) and reply.sha256 == sha
        assert "AFCAT &lt;01/2027&gt; notice" in reply.caption and sha in reply.caption
        assert "No stored PDF" in handle(s, 1, "/doc 999", BotContext(official_hosts=frozenset()))


def _send(make, reply, tmp_path):
    async def go():
        client = TelegramClient("TEST:TOKEN")
        try:
            return await send_doc(make, client, 1, reply, tmp_path)
        finally:
            await client.aclose()
    return asyncio.run(go())


def test_upload_once_then_reuse_file_id(tmp_path):
    make, sha = _setup(tmp_path)
    reply = DocReply(sha, "caption")
    with respx.mock:
        route = respx.post(f"{BASE}/sendDocument").respond(
            200, json={"ok": True, "result": {"document": {"file_id": "FILE123"}}})
        assert _send(make, reply, tmp_path) == "uploaded"
        assert route.calls[0].request.headers["content-type"].startswith("multipart/form-data")
        assert PDF in route.calls[0].request.content
        assert _send(make, reply, tmp_path) == "cached"
        assert json.loads(route.calls[1].request.content)["document"] == "FILE123"
    with make() as s:
        assert s.get(Document, sha).tg_file_id == "FILE123"


def test_stale_file_id_falls_back_to_upload(tmp_path):
    make, sha = _setup(tmp_path)
    with make() as s:
        s.get(Document, sha).tg_file_id = "OLD"
        s.commit()
    with respx.mock:
        respx.post(f"{BASE}/sendDocument").mock(side_effect=[
            httpx.Response(400, json={"ok": False, "description": "Bad Request: wrong file identifier"}),
            httpx.Response(200, json={"ok": True, "result": {"document": {"file_id": "NEW"}}}),
        ])
        assert _send(make, DocReply(sha, "c"), tmp_path) == "uploaded"
    with make() as s:
        assert s.get(Document, sha).tg_file_id == "NEW"


def test_missing_or_changed_file_is_never_sent(tmp_path):
    make, sha = _setup(tmp_path)
    (tmp_path / f"{sha}.pdf").write_bytes(PDF + b"tampered")
    with respx.mock:
        doc_route = respx.post(f"{BASE}/sendDocument").respond(200, json={"ok": True, "result": {}})
        msg_route = respx.post(f"{BASE}/sendMessage").respond(200, json={"ok": True, "result": {}})
        assert _send(make, DocReply(sha, "c"), tmp_path) == "missing"
        (tmp_path / f"{sha}.pdf").unlink()
        assert _send(make, DocReply(sha, "c"), tmp_path) == "missing"
    assert doc_route.call_count == 0 and msg_route.call_count == 2
    assert "no longer has a verified copy" in json.loads(msg_route.calls[0].request.content)["text"]
