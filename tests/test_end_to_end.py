"""Full watcher flow on a mocked official site:
baseline → new notification PDF (fields in alert) → corrigendum PDF (diff alert)."""

import asyncio
import json
from pathlib import Path

import httpx
import respx
from pdfgen import make_pdf
from sqlalchemy import select

from vardi.config import Source
from vardi.db.models import Document, Item, Outbox, init_db, make_engine
from vardi.exams.facts import history
from vardi.fetch.client import PoliteFetcher
from vardi.notify.telegram import TelegramClient
from vardi.settings import Settings
from vardi.worker import run_cycle

FIXTURE = (Path(__file__).parent / "fixtures" / "html" / "sample_notices.html").read_text("utf-8")
SITE = "https://portal.example.gov.in"
SRC = Source(id="sample", name="Sample", category="airforce", url=f"{SITE}/whats-new/")
TG = "https://api.telegram.org/botTEST:TOKEN/sendMessage"

NOTIF_ROW = ('<tr><td>7</td><td><a href="/docs/afcat-01-2027-notification.pdf">'
             "AFCAT 01/2027 Notification for courses commencing Jan 2028</a></td><td>01.12.2026</td></tr>")
CORR_ROW = ('<tr><td>8</td><td><a href="/docs/afcat-01-2027-corrigendum.pdf">'
            "Corrigendum: AFCAT 01/2027 last date extended</a></td><td>28.12.2026</td></tr>")
NOTIF_PDF = make_pdf([[
    "AFCAT 01/2027 (test document)",
    "Online registration will open on 01 Dec 2026.",
    "Online registration will close on 30 Dec 2026.",
    "Flying Branch: born not earlier than 02 Jan 2004 and not later than 01 Jan 2008.",
    "Examination fee of Rs. 550 + GST.",
]])
CORR_PDF = make_pdf([["Corrigendum (test document)",
                      "The last date for online registration is extended to 06 Jan 2027."]])


async def _nosleep(_s):
    return None


def test_watcher_flow(tmp_path):
    s = init_db(make_engine(":memory:"))()
    settings = Settings(bot_token="TEST:TOKEN", channel_id="@VardiTest")

    with respx.mock:
        respx.get(f"{SITE}/robots.txt").respond(404)
        page = respx.get(SRC.url)
        respx.get(f"{SITE}/docs/afcat-01-2027-notification.pdf").respond(200, content=NOTIF_PDF)
        respx.get(f"{SITE}/docs/afcat-01-2027-corrigendum.pdf").respond(200, content=CORR_PDF)
        sent = respx.post(TG).respond(200, json={"ok": True, "result": {}})

        def cycle(html):
            page.mock(return_value=httpx.Response(200, text=html))

            async def go():
                tg = TelegramClient("TEST:TOKEN")
                try:
                    async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                        await run_cycle(s, f, [SRC], settings, tg, docs_dir=tmp_path)
                finally:
                    await tg.aclose()

            asyncio.run(go())

        cycle(FIXTURE)  # baseline
        assert sent.call_count == 0

        with_notif = FIXTURE.replace("</table>", NOTIF_ROW + "</table>")
        cycle(with_notif)
        assert sent.call_count == 1
        msg = json.loads(sent.calls.last.request.content)["text"]
        assert "NEW NOTIFICATION" in msg
        assert "Last date: 30 Dec 2026 [p.1]" in msg
        assert "Born between: 02 Jan 2004 – 01 Jan 2008 [p.1]" in msg
        assert "Fee: ₹550 [p.1]" in msg
        assert "SHA-256" in msg

        cycle(with_notif.replace("</table>", CORR_ROW + "</table>"))
        assert sent.call_count == 2
        msg = json.loads(sent.calls.last.request.content)["text"]
        assert "CORRIGENDUM" in msg
        assert "Last date: 30 Dec 2026 → 06 Jan 2027" in msg

    assert history(s, "afcat-2027-1", "apply_end") == ["30 Dec 2026", "06 Jan 2027"]
    notif = s.scalars(select(Item).where(Item.title_norm.like("%commencing Jan 2028"))).one()
    assert notif.exam_key == "afcat-2027-1" and notif.document_sha256
    assert s.get(Document, notif.document_sha256).pages == 1
    assert len(list(tmp_path.glob("*.pdf"))) == 2
    # reminders follow the corrigendum: nothing unsent still points at the old last date
    unsent = s.scalars(select(Outbox.idempotency_key).where(
        Outbox.kind == "reminder", Outbox.sent_at.is_(None))).all()
    assert not [k for k in unsent if "2026-12-30" in k]
