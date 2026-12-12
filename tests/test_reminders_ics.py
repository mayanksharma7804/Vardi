"""Deadline reminders (outbox rows with a future send time) and the ICS feed."""

from datetime import UTC, date, datetime

from sqlalchemy import select

from vardi.db.models import Outbox, init_db, make_engine
from vardi.exams.facts import record_facts
from vardi.extract.fields import Extraction, ExtractionResult
from vardi.notify.ics import build_calendar
from vardi.notify.outbox import enqueue, pending
from vardi.notify.reminders import schedule_reminders

CHAT = "-100123"


def _session():
    return init_db(make_engine(":memory:"))()


def _facts(s, exam_key, snippet="last date", **fields):
    r = ExtractionResult()
    for name, value in fields.items():
        r.fields[name] = Extraction(name, value, 2, snippet, 0.9, "anchor:0")
    return record_facts(s, exam_key, r)


def _reminder(s, suffix):
    return s.scalars(select(Outbox).where(Outbox.idempotency_key.endswith(suffix))).one()


def test_reminders_follow_a_corrigendum():
    s = _session()
    now = datetime(2026, 12, 20, 3, 0, tzinfo=UTC)
    _facts(s, "afcat-2027-1", apply_end=date(2026, 12, 30))
    assert schedule_reminders(s, "afcat-2027-1", CHAT, now=now) == (3, 0)
    # T-7 at 09:00 IST on 23 Dec = 03:30 UTC
    t7 = _reminder(s, "T-7")
    assert t7.idempotency_key == f"reminder:{CHAT}:afcat-2027-1:apply_end:2026-12-30:T-7"
    assert t7.next_attempt_at.replace(tzinfo=None) == datetime(2026, 12, 23, 3, 30)

    # running again changes nothing
    assert schedule_reminders(s, "afcat-2027-1", CHAT, now=now) == (0, 0)

    # corrigendum: last date extended to 06 Jan → old reminders replaced
    _facts(s, "afcat-2027-1", apply_end=date(2027, 1, 6))
    assert schedule_reminders(s, "afcat-2027-1", CHAT, now=now) == (3, 3)
    keys = [m.idempotency_key for m in s.scalars(select(Outbox))]
    assert all("2027-01-06" in k for k in keys)
    assert "06 Jan 2027 (tomorrow)" in _reminder(s, "T-1").text


def test_no_late_reminders_and_sent_ones_are_kept():
    s = _session()
    _facts(s, "cds-2027-1", apply_end=date(2026, 12, 30))
    # on 28 Dec only the T-1 reminder is still in the future
    assert schedule_reminders(s, "cds-2027-1", CHAT, now=datetime(2026, 12, 28, 4, 0, tzinfo=UTC)) == (1, 0)
    msg = s.scalars(select(Outbox)).one()
    msg.sent_at = datetime(2026, 12, 29, 3, 30, tzinfo=UTC)
    # date changes after the reminder went out: the sent row stays as history
    _facts(s, "cds-2027-1", apply_end=date(2027, 1, 2))
    res = schedule_reminders(s, "cds-2027-1", CHAT, now=datetime(2026, 12, 29, 5, 0, tzinfo=UTC))
    # new last date 02 Jan: T-7 (26 Dec) has passed, T-3 and T-1 are queued
    assert res == (2, 0)
    assert s.scalars(select(Outbox).where(Outbox.sent_at.is_not(None))).one().id == msg.id


def test_future_reminders_never_crowd_out_due_messages():
    s = _session()
    for i in range(30):
        enqueue(s, key=f"r{i}", chat_id=CHAT, kind="reminder", text="later",
                send_at=datetime(2099, 1, 1, tzinfo=UTC))
    enqueue(s, key="alert", chat_id=CHAT, kind="alert", text="now")
    assert [m.idempotency_key for m in pending(s, limit=5)] == ["alert"]


def test_ics_feed_updates_same_event_after_corrigendum():
    s = _session()
    _facts(s, "afcat-2027-1", snippet="registration will close on 30 Dec 2026, 23:30 hrs; apply online",
           apply_end=date(2026, 12, 30), exam_date=date(2027, 2, 21))
    _facts(s, "afcat-2027-1", apply_end=date(2027, 1, 6))
    ics = build_calendar(s, ["afcat-2027-1", "afcat-2027-1"])

    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 2  # duplicates in the key list are ignored
    unfolded = ics.replace("\r\n ", "")
    assert "UID:afcat-2027-1-apply_end@vardi\r\nSEQUENCE:1\r\n" in unfolded
    assert "UID:afcat-2027-1-exam_date@vardi\r\nSEQUENCE:0\r\n" in unfolded
    assert "DTSTART;VALUE=DATE:20270106" in unfolded
    assert "DTEND;VALUE=DATE:20270222" in unfolded
    assert "TRIGGER:-P1D" in unfolded
    for line in ics.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75


def test_ics_escapes_text_and_folds_unicode_safely():
    s = _session()
    _facts(s, "nda-2027-1", snippet="अंतिम तिथि: 30 Dec 2026, शाम 6 बजे; " * 3, apply_end=date(2026, 12, 30))
    ics = build_calendar(s, ["nda-2027-1"])
    unfolded = ics.replace("\r\n ", "")
    assert "2026\\, शाम 6 बजे\\;" in unfolded
    ics.encode("utf-8")  # folding never splits a multi-byte character
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
