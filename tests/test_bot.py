"""Bot commands and the polling loop. Telegram is mocked; catalogue entries are synthetic."""

import asyncio
import json
from datetime import date

import httpx
import pytest
import respx

from vardi.bot.commands import MENU, BotContext, RateLimiter, handle, parse_profile
from vardi.bot.poller import poll_forever, register_menu, reply_for
from vardi.catalog.attempts import CpssStatus, Cycle, EntryRule
from vardi.check.domain import official_hosts
from vardi.config import load_sources
from vardi.db.models import init_db, make_engine
from vardi.notify.telegram import TelegramClient
from vardi.users.store import UserInputError, families_for_entries, load_profile, subscriptions

UID = 7001
HOSTS = official_hosts(load_sources())
TODAY = date(2026, 12, 13)


def _ctx(**kw):
    return BotContext(official_hosts=HOSTS, today=lambda: TODAY, **kw)


def _s():
    return init_db(make_engine(":memory:"))()


def test_help_subscribe_and_unknown():
    s, ctx = _s(), _ctx()
    assert "/subscribe" in handle(s, UID, "/start", ctx)
    assert handle(s, UID, "/subscribe afcat cds", ctx) == "Subscribed: afcat, cds"
    assert handle(s, UID, "/subscribe@VardiAlertsBot afcat", ctx) == "Already subscribed."
    assert "Unknown exam 'xyz'" in handle(s, UID, "/subscribe xyz", ctx)
    assert handle(s, UID, "/unsubscribe cds", ctx) == "Unsubscribed: cds"
    assert subscriptions(s, UID) == ["afcat"]
    assert handle(s, UID, "/subs", ctx) == "You follow: afcat"
    assert handle(s, UID, "/nope", ctx) == "Unknown command. Send /help."
    assert "/help" in handle(s, UID, "hello", ctx)


def test_parse_profile():
    p = parse_profile(["01-05-2004", "Male", "12th_pcm", "cpss-failed", "expect:graduate:06-2027"])
    assert (p.dob, p.gender, p.married, p.cpss) == (date(2004, 5, 1), "male", False, CpssStatus.FAILED)
    assert p.qualifications == {"12th_pcm"} and p.expected == {"graduate": date(2027, 6, 1)}
    for bad in ["2004-05-01 male", "01-05-2004 other", "01-05-2004 male expect:graduate", "01-05-2004 male <b>"]:
        with pytest.raises(UserInputError):
            parse_profile(bad.split())


def test_eligible_and_attempts():
    s = _s()
    assert "still being checked" in handle(s, UID, "/eligible", _ctx())
    rules = [EntryRule("afcat-flying", "AFCAT Flying", flying=True, qualification="graduate"),
             EntryRule("navy-btech", "Navy 10+2 B.Tech", qualification="12th_pcm", lesser_known=True,
                       pitch="Shortlisted on JEE Main rank; no written exam")]
    cycles = [Cycle("afcat-flying", "AFCAT 01/2027", date(2003, 1, 2), date(2007, 1, 1), date(2028, 1, 1),
                    apply_start=date(2026, 12, 1), apply_end=date(2026, 12, 30), flying=True),
              Cycle("navy-btech", "Navy B.Tech Jan 2028", date(2007, 7, 2), date(2010, 1, 1), date(2028, 1, 1),
                    apply_end=date(2027, 7, 1), projected=True)]
    ctx = _ctx(rules=rules, cycles=cycles)
    assert "Set your profile first" in handle(s, UID, "/eligible", ctx)
    assert handle(s, UID, "/profile 01-05-2004 male graduate", ctx).startswith("Profile saved")
    assert load_profile(s, UID).qualifications == {"graduate"}

    elig = handle(s, UID, "/eligible", ctx)
    assert "🟢 Apply now\n• AFCAT Flying: AFCAT 01/2027, last date 30 Dec 2026" in elig
    assert "• Navy 10+2 B.Tech:" in elig.split("❌ Not eligible")[1]
    assert elig.endswith("👉 Get alerts for these: /subscribe afcat")
    handle(s, UID, "/subscribe afcat", ctx)
    assert "👉" not in handle(s, UID, "/eligible", ctx)  # already followed
    att = handle(s, UID, "/attempts", ctx)
    assert "• AFCAT Flying: 1 — last: AFCAT 01/2027 (course Jan 2028)" in att
    assert "✈️ Flying, all entries combined: 1" in att


def test_find_is_rate_limited():
    t = [0.0]
    ctx = _ctx(limiter=RateLimiter(limit=2, window_s=60, clock=lambda: t[0]))
    s = _s()
    assert "not found in any list" in handle(s, UID, "/find 2701234", ctx)
    handle(s, UID, "/find 2701234", ctx)
    assert "Too many searches" in handle(s, UID, "/find 2701234", ctx)
    assert "not found" in handle(s, 9, "/find 2701234", ctx)  # other users unaffected
    t[0] = 61
    assert "not found" in handle(s, UID, "/find 2701234", ctx)


def test_check_status_myroll_and_deleteme():
    s, ctx = _s(), _ctx()
    assert "Likely fake" in handle(s, UID, "/check pay now at https://joinindianarmy-nic.in/apply", ctx)
    assert handle(s, UID, "/status afcat-2027-1", ctx).startswith("📌 afcat-2027-1")
    assert "Usage" in handle(s, UID, "/status ../../etc", ctx)
    assert "roll no 2701234" in handle(s, UID, "/myroll afcat-2027-1 2701234", ctx)
    assert "afcat-2027-1 → 2701234" in handle(s, UID, "/mydata", ctx)
    assert "/deleteme yes" in handle(s, UID, "/deleteme", ctx)
    assert handle(s, UID, "/deleteme yes", ctx).startswith("Done. Deleted")
    assert "Watched roll numbers: none" in handle(s, UID, "/mydata", ctx)


def _update(uid=UID, text="/help", chat_type="private", is_bot=False, update_id=1):
    return {"update_id": update_id, "message": {
        "chat": {"id": uid, "type": chat_type}, "from": {"id": uid, "is_bot": is_bot}, "text": text}}


def test_reply_for_filters_and_escapes():
    s, ctx = _s(), _ctx()
    assert reply_for(s, _update(chat_type="group"), ctx) is None
    assert reply_for(s, _update(chat_type="supergroup", text="/mydata"), ctx) is None
    assert reply_for(s, _update(is_bot=True), ctx) is None
    assert reply_for(s, {"update_id": 3, "edited_message": {}}, ctx) is None
    chat, text = reply_for(s, _update(text="/subscribe <b>x</b>"), ctx)
    assert chat == UID and "&lt;b&gt;x&lt;/b&gt;" in text


class _Stop(Exception):
    pass


def test_poll_loop_replies_and_advances_offset():
    make = init_db(make_engine(":memory:"))
    ctx = _ctx()
    base = "https://api.telegram.org/botTEST:TOKEN"
    with respx.mock:
        updates = respx.post(f"{base}/getUpdates").mock(side_effect=[
            httpx.Response(200, json={"ok": True, "result": [_update(update_id=10, text="/subscribe afcat"),
                                                             _update(update_id=11, chat_type="group")]}),
            httpx.Response(200, json={"ok": False, "error_code": 502, "description": "Bad Gateway"}),
        ])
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

    assert sent.call_count == 1
    assert json.loads(sent.calls[0].request.content)["text"] == "Subscribed: afcat"
    assert json.loads(updates.calls[1].request.content)["offset"] == 12
    with make() as s:
        assert subscriptions(s, UID) == ["afcat"]


def test_families_for_entries():
    fams = ["afcat", "navy-ssc", "navy", "cds"]
    assert families_for_entries(["afcat-flying", "afcat-ground", "navy-ssc-pilot", "navy-x", "tes"], fams) == [
        "afcat", "navy-ssc", "navy"]
    assert families_for_entries(["cds"], fams) == ["cds"]


def test_privacy_and_help():
    s, ctx = _s(), _ctx()
    assert "/privacy" in handle(s, UID, "/help", ctx)
    text = handle(s, UID, "/privacy", ctx)
    assert "Not stored: your name" in text and "/deleteme" in text


def test_menu_matches_commands_and_registers():
    from vardi.users.usage import COMMANDS

    names = [c for c, _ in MENU]
    assert set(names) <= COMMANDS and len(names) == len(set(names))
    assert all(3 <= len(d) <= 256 and c.islower() for c, d in MENU)  # Telegram's limits
    for c in names:
        assert "Unknown command" not in handle(_s(), UID, f"/{c}", _ctx())

    base = "https://api.telegram.org/botTEST:TOKEN"

    async def go():
        client = TelegramClient("TEST:TOKEN")
        try:
            return await register_menu(client)
        finally:
            await client.aclose()

    with respx.mock:
        route = respx.post(f"{base}/setMyCommands").mock(side_effect=[
            httpx.Response(200, json={"ok": True, "result": True}),
            httpx.Response(200, json={"ok": False, "error_code": 400, "description": "Bad Request"}),
        ])
        assert asyncio.run(go()) is True
        assert json.loads(route.calls[0].request.content)["commands"][0] == {
            "command": "eligible", "description": "Entries you can apply for"}
        assert asyncio.run(go()) is False  # logged, not raised


def test_start_deep_link_subscribes():
    s, ctx = _s(), _ctx()
    assert handle(s, UID, "/start afcat", ctx).startswith("Subscribed to afcat. Alerts for it come here.")
    assert subscriptions(s, UID) == ["afcat"]
    assert handle(s, UID, "/start AFCAT", ctx).startswith("You already follow afcat.")
    assert handle(s, UID, "/start not-an-exam", ctx).startswith("Vardi: alerts")  # plain help
    assert subscriptions(s, UID) == ["afcat"]
