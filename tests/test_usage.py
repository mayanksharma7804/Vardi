"""Anonymous usage counters and retention."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from vardi.bot.commands import BotContext, handle
from vardi.cli import main
from vardi.db.models import UsageCount, User, init_db, make_engine
from vardi.notify.admin import build_admin_summary
from vardi.users.usage import count_use, counts, render_usage, retention

DAY = date(2026, 12, 12)
NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)  # 08:30 IST on 13 Dec


def _session():
    return init_db(make_engine(":memory:"))()


def test_bot_counts_commands_without_user_ids():
    s = _session()
    ctx = BotContext(official_hosts=frozenset({"afcat.cdac.in"}), today=lambda: DAY)
    for text in ["/start", "/help", "/help", "/exams@VardiAlertsBot", "/whatever", "hello",
                 "/check https://afcat.cdac.in/a", "/check pay fee to 9876543210@upi for guaranteed selection"]:
        handle(s, 5, text, ctx)
    assert counts(s, DAY, DAY) == {"start": 1, "help": 2, "exams": 1, "unknown": 1, "check": 2, "check:risky": 1}
    cols = {c.name for c in UsageCount.__table__.columns}
    assert cols == {"day", "name", "count"}  # nothing that identifies a person


def test_counts_respect_the_date_range():
    s = _session()
    count_use(s, "find", DAY)
    count_use(s, "find", DAY - timedelta(days=10))
    assert counts(s, DAY - timedelta(days=6), DAY) == {"find": 1}


def test_retention():
    s = _session()
    s.add_all([
        User(id=1, created_at=NOW - timedelta(days=20), last_seen_at=NOW - timedelta(days=2)),  # came back
        User(id=2, created_at=NOW - timedelta(days=20), last_seen_at=NOW - timedelta(days=19)),  # did not
        User(id=3, created_at=NOW - timedelta(days=2), last_seen_at=NOW),  # too new to count
    ])
    s.flush()
    assert retention(s, NOW) == (2, 1)
    count_use(s, "eligible", DAY)
    count_use(s, "eligible", DAY)
    count_use(s, "find", DAY)
    text = render_usage(s, DAY, now=NOW)
    assert "Users: 3 (active in the last 7 days: 2), subscriptions: 0" in text
    assert "Back 7+ days after joining: 1/2 (50%)" in text
    assert "Commands: /eligible 2, /find 1" in text


def test_admin_summary_shows_yesterdays_use():
    s = _session()
    count_use(s, "find", DAY)
    count_use(s, "check", DAY)
    count_use(s, "check:risky", DAY)
    count_use(s, "find", DAY + timedelta(days=1))  # today: not in yesterday's line
    assert "Bot use yesterday: /check 1, /find 1; risky /check 1/1" in build_admin_summary(s, NOW)
    assert "Bot use yesterday" not in build_admin_summary(_session(), NOW)


def test_cli_usage(tmp_path, capsys):
    db = tmp_path / "v.db"
    s = init_db(make_engine(db))()
    count_use(s, "find", date.today())
    s.commit()
    assert main(["usage", "--db", str(db)]) == 0
    assert "Commands: /find 1" in capsys.readouterr().out
    assert s.scalars(select(UsageCount)).one().count == 1
