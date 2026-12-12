"""/upcoming: next deadlines from current facts."""

import json
from datetime import date

from vardi.bot.commands import BotContext, handle
from vardi.db.models import Fact, init_db, make_engine
from vardi.exams.upcoming import render_upcoming, upcoming
from vardi.users.store import subscribe

TODAY = date(2026, 12, 13)


def _session():
    s = init_db(make_engine(":memory:"))()

    def fact(key, field, value, page=2, superseded=None):
        s.add(Fact(exam_key=key, field=field, value=json.dumps(value), page=page, confidence=0.9,
                   method="anchor:0", superseded_by=superseded))
        s.flush()

    fact("afcat-2027-1", "apply_end", "2026-12-30")
    fact("afcat-2027-1", "exam_date", "2027-02-14", page=3)
    fact("cds-2027-1", "apply_end", "2026-12-14")
    fact("nda-2026-2", "apply_end", "2026-06-10")  # past
    fact("afcat-2027-1", "fee", 550)  # not a date field
    old = Fact(exam_key="tgc-145", field="apply_end", value=json.dumps("2026-12-20"), confidence=0.9, method="a")
    s.add(old)
    s.flush()
    fact("tgc-145", "apply_end", "2027-01-05")
    old.superseded_by = old.id + 1  # corrigendum: only the new date counts
    s.flush()
    return s


def test_upcoming_lists_future_current_dates_soonest_first():
    rows = upcoming(_session(), TODAY)
    assert [(d.on.isoformat(), d.exam_key, d.what) for d in rows] == [
        ("2026-12-14", "cds-2027-1", "last date"),
        ("2026-12-30", "afcat-2027-1", "last date"),
        ("2027-01-05", "tgc-145", "last date"),
        ("2027-02-14", "afcat-2027-1", "exam"),
    ]
    assert [d.exam_key for d in upcoming(_session(), TODAY, {"afcat"})] == ["afcat-2027-1", "afcat-2027-1"]


def test_render():
    rows = upcoming(_session(), TODAY)
    text = render_upcoming(rows, TODAY, followed=False)
    assert "• 14 Dec 2026 (tomorrow): cds-2027-1 last date [p.2]" in text
    assert "• 14 Feb 2027 (in 63 days): afcat-2027-1 exam [p.3]" in text
    assert "follow some with /subscribe" in text
    assert "No upcoming dates known for exams you follow" in render_upcoming([], TODAY, followed=True)


def test_command_uses_subscriptions():
    s = _session()
    ctx = BotContext(official_hosts=frozenset(), today=lambda: TODAY)
    assert "cds-2027-1" in handle(s, 5, "/upcoming", ctx)
    subscribe(s, 5, "afcat")
    out = handle(s, 5, "/upcoming", ctx)
    assert "exams you follow" in out and "cds-2027-1" not in out and "afcat-2027-1 last date" in out
