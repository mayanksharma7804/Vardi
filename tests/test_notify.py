import asyncio
from datetime import timedelta
from pathlib import Path

import httpx
import respx
from sqlalchemy import select

from vardi.config import Source
from vardi.db.models import Item, Outbox, init_db, make_engine, utcnow
from vardi.fetch.client import PoliteFetcher
from vardi.notify.format import format_item_alert
from vardi.notify.outbox import drain, enqueue, pending
from vardi.notify.telegram import TelegramClient
from vardi.settings import Settings
from vardi.worker import run_cycle

SRC = Source(id="sample", name="Sample <Portal>", category="airforce",
             url="https://portal.example.gov.in/whats-new/")
TG = "https://api.telegram.org/botTEST:TOKEN/sendMessage"
FIXTURE = (Path(__file__).parent / "fixtures" / "html" / "sample_notices.html").read_text("utf-8")


async def _nosleep(_s):
    return None


def _session():
    return init_db(make_engine(":memory:"))()


def _item(**kw):
    base = dict(source_id="sample", key="k", url="https://portal.example.gov.in/a.pdf?x=1&y=2",
                title_raw="t", title_norm="AFCAT 01/2027 <Notification> & more", page_date="01.12.2026",
                type="notification", type_conf=0.9)
    base.update(kw)
    return Item(**base)


def test_format_escapes_html_and_has_disclaimer():
    text = format_item_alert(_item(), SRC)
    assert "NEW NOTIFICATION" in text and "Air Force" in text
    assert "&lt;Notification&gt; &amp; more" in text
    assert 'href="https://portal.example.gov.in/a.pdf?x=1&amp;y=2"' in text
    assert "unofficial" in text


def test_enqueue_is_idempotent():
    s = _session()
    assert enqueue(s, key="item:1:channel", chat_id="@c", kind="item", text="a")
    assert not enqueue(s, key="item:1:channel", chat_id="@c", kind="item", text="a")
    s.commit()
    assert len(s.scalars(select(Outbox)).all()) == 1


@respx.mock
def test_drain_sends_and_retries_with_retry_after():
    s = _session()
    enqueue(s, key="a", chat_id="@c", kind="item", text="one")
    enqueue(s, key="b", chat_id="@c", kind="item", text="two")
    s.commit()
    respx.post(TG).mock(side_effect=[
        httpx.Response(200, json={"ok": True, "result": {"message_id": 1}}),
        httpx.Response(429, json={"ok": False, "description": "Too Many Requests",
                                  "parameters": {"retry_after": 17}}),
    ])

    async def go():
        tg = TelegramClient("TEST:TOKEN")
        try:
            return await drain(s, tg, sleep=_nosleep)
        finally:
            await tg.aclose()

    assert asyncio.run(go()) == {"sent": 1, "failed": 1}
    b = s.scalars(select(Outbox).where(Outbox.idempotency_key == "b")).one()
    assert b.sent_at is None and b.attempts == 1 and "Too Many Requests" in b.error
    assert "TOKEN" not in b.error
    assert pending(s) == []  # not due yet
    b.next_attempt_at = utcnow() - timedelta(seconds=1)
    s.commit()
    assert [m.idempotency_key for m in pending(s)] == ["b"]


@respx.mock
def test_worker_cycle_queues_only_after_baseline_and_sends():
    s = _session()
    settings = Settings(bot_token="TEST:TOKEN", channel_id="@VardiTest", admin_chat_id="42")
    respx.get("https://portal.example.gov.in/robots.txt").respond(404)
    page = respx.get(SRC.url)
    sent = respx.post(TG).respond(200, json={"ok": True, "result": {"message_id": 9}})
    new_row = ('<tr><td>9</td><td><a href="/docs/admit.pdf">e-Admit Card: AFCAT 01/2027</a></td>'
               "<td>09.12.2026</td></tr>")

    async def cycle(html):
        page.mock(return_value=httpx.Response(200, text=html))
        tg = TelegramClient("TEST:TOKEN")
        try:
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await run_cycle(s, f, [SRC], settings, tg)
        finally:
            await tg.aclose()

    asyncio.run(cycle(FIXTURE))
    assert sent.call_count == 0  # baseline: nothing sent
    asyncio.run(cycle(FIXTURE.replace("</table>", new_row + "</table>")))
    assert sent.call_count == 1
    body = sent.calls.last.request.content.decode()
    assert "ADMIT CARD" in body and "@VardiTest" in body
    asyncio.run(cycle(FIXTURE.replace("</table>", new_row + "</table>")))
    assert sent.call_count == 1  # no duplicate


@respx.mock
def test_worker_alerts_admin_once_per_day_when_degraded():
    s = _session()
    settings = Settings(bot_token="TEST:TOKEN", channel_id="@c", admin_chat_id="42")
    respx.get("https://portal.example.gov.in/robots.txt").respond(404)
    page = respx.get(SRC.url)
    respx.post(TG).respond(200, json={"ok": True, "result": {}})

    async def cycle(html):
        page.mock(return_value=httpx.Response(200, text=html))
        async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
            await run_cycle(s, f, [SRC], settings, None)

    asyncio.run(cycle(FIXTURE))
    asyncio.run(cycle("<html><body>maintenance</body></html>"))
    asyncio.run(cycle("<html><body>maintenance</body></html>"))
    admin = s.scalars(select(Outbox).where(Outbox.kind == "admin")).all()
    assert len(admin) == 1 and admin[0].chat_id == "42"


def test_channel_post_gets_follow_link_only_with_bot_username(monkeypatch):
    from vardi.pipeline import CycleResult
    from vardi.settings import _bot_username
    from vardi.users.store import subscribe
    from vardi.worker import queue_alerts

    assert _bot_username("@VardiAlertsBot") == "VardiAlertsBot"
    assert _bot_username("bad name!") == "" and _bot_username("abc") == ""
    text = format_item_alert(_item(), SRC, follow=("afcat", "https://t.me/VardiAlertsBot?start=afcat"))
    assert '➕ <a href="https://t.me/VardiAlertsBot?start=afcat">Get afcat alerts in a DM</a>' in text

    s = _session()
    from vardi.db.models import SourceState

    s.add(SourceState(id="sample", status="ok"))
    s.flush()
    item = _item(exam_key="afcat-2027-1")
    s.add(item)
    s.flush()
    subscribe(s, 5, "afcat")
    queue_alerts(s, CycleResult("sample", "ok", [item]), SRC,
                 Settings(channel_id="@vardi", bot_username="VardiAlertsBot"))
    texts = {o.chat_id: o.text for o in s.scalars(select(Outbox))}
    assert "start=afcat" in texts["@vardi"]
    assert "start=afcat" not in texts["5"]  # followers already follow it
