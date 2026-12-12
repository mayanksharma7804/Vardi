"""Calendar feeds over HTTP, the /calendar bot command, and token lifecycle."""

from datetime import date

from fastapi.testclient import TestClient

from vardi.api.app import create_app
from vardi.bot.commands import BotContext, handle
from vardi.db.models import init_db, make_engine
from vardi.exams.facts import record_facts
from vardi.extract.fields import Extraction, ExtractionResult
from vardi.users.store import calendar_token, delete_user, subscribe

TODAY = date(2026, 12, 13)
UID = 4242


def _facts(s, exam_key, **fields):
    r = ExtractionResult()
    for name, value in fields.items():
        r.fields[name] = Extraction(name, value, 1, "x", 0.9, "anchor:0")
    record_facts(s, exam_key, r)


def _setup(tmp_path):
    make = init_db(make_engine(tmp_path / "api.db"))
    with make() as s:
        _facts(s, "afcat-2027-1", apply_end=date(2026, 12, 30), exam_date=date(2027, 2, 21))
        _facts(s, "cds-2027-1", apply_end=date(2026, 12, 31))
        _facts(s, "nda-2026-1", apply_end=date(2026, 1, 10))  # long past: left out
        subscribe(s, UID, "afcat")
        token = calendar_token(s, UID)
        s.commit()
    return make, TestClient(create_app(make, today=lambda: TODAY)), token


def test_public_feed_has_all_current_deadlines(tmp_path):
    _, client, _ = _setup(tmp_path)
    assert client.get("/healthz").json() == {"ok": True}
    r = client.get("/calendar/all.ics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "noindex" in r.headers["x-robots-tag"]
    assert "UID:afcat-2027-1-apply_end@vardi" in r.text and "UID:cds-2027-1-apply_end@vardi" in r.text
    assert "nda-2026-1" not in r.text
    assert client.get("/docs").status_code == 404  # no public API browser


def test_private_feed_follows_subscriptions_and_token(tmp_path):
    make, client, token = _setup(tmp_path)
    r = client.get(f"/calendar/{token}.ics")
    assert r.status_code == 200
    assert "afcat-2027-1-exam_date" in r.text and "cds-2027-1" not in r.text
    assert client.get("/calendar/not-a-real-token.ics").status_code == 404

    with make() as s:
        new = calendar_token(s, UID, reset=True)
        s.commit()
    assert new != token
    assert client.get(f"/calendar/{token}.ics").status_code == 404
    assert client.get(f"/calendar/{new}.ics").status_code == 200

    with make() as s:
        delete_user(s, UID)
        s.commit()
    assert client.get(f"/calendar/{new}.ics").status_code == 404


def test_calendar_bot_command(tmp_path):
    make, _, token = _setup(tmp_path)
    with make() as s:
        assert "not set up yet" in handle(s, UID, "/calendar", BotContext(official_hosts=frozenset()))
        ctx = BotContext(official_hosts=frozenset(), public_url="https://vardi.example.org")
        assert f"https://vardi.example.org/calendar/{token}.ics" in handle(s, UID, "/calendar", ctx)
        reset = handle(s, UID, "/resetcalendar", ctx)
        assert reset.startswith("New link") and token not in reset
