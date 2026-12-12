"""Daily admin summary."""

from datetime import UTC, datetime

from sqlalchemy import select

from vardi.db.models import FetchRun, Item, Outbox, ResultList, SourceState, init_db, make_engine
from vardi.notify.admin import build_admin_summary, queue_admin_summary
from vardi.notify.outbox import enqueue
from vardi.users.store import subscribe

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)  # 08:30 IST


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add_all([
        SourceState(id="navy", status="ok", last_success_at=datetime(2026, 12, 13, 2, 50, tzinfo=UTC)),
        SourceState(id="upsc", status="error", last_error="HTTP 403",
                    last_success_at=datetime(2026, 12, 10, 4, 0, tzinfo=UTC)),
        SourceState(id="army", status="ok", last_success_at=None),
    ])
    s.flush()
    return s


def test_summary_lists_only_problems_and_counts():
    s = _session()
    s.add_all([FetchRun(source_id="upsc", started_at=datetime(2026, 12, 13, 1, 0, tzinfo=UTC), error="HTTP 403"),
               FetchRun(source_id="navy", started_at=datetime(2026, 12, 13, 1, 0, tzinfo=UTC))])
    s.add(Item(id=1, source_id="navy", key="k", title_raw="t", title_norm="t", type="notification", type_conf=0.9,
               first_seen_at=datetime(2026, 12, 12, 10, 0, tzinfo=UTC)))
    s.flush()
    s.add(ResultList(item_id=1, exam_key="afcat-2027-1", kind="final_result", stated_total=10, parsed_total=9,
                     status="partial", problems="parsed 9 rows but the list says 10",
                     created_at=datetime(2026, 12, 12, 11, 0, tzinfo=UTC)))
    enqueue(s, key="stuck", chat_id="1", kind="item", text="x")
    s.scalars(select(Outbox)).one().attempts = 3
    subscribe(s, 5, "afcat")
    s.flush()

    text = build_admin_summary(s, NOW)
    assert text.startswith("🛠️ Vardi daily check · 13 Dec 2026 08:30 IST")
    assert "Sources needing a look (2):" in text
    assert "• upsc: error, last ok 10 Dec 09:30, errors 1/1 — HTTP 403" in text
    assert "• army: ok, last ok never" in text
    assert "navy" not in text.split("Last 24 h")[0]
    assert "Last 24 h: 1 new notices, 0 messages sent" in text
    assert "Messages retrying: 1, given up: 0" in text
    assert "List final_result (afcat-2027-1) is partial: parsed 9 rows" in text
    assert "Users: 1, subscriptions: 1" in text


def test_queued_once_after_8am_ist():
    s = _session()
    assert not queue_admin_summary(s, "999", now=datetime(2026, 12, 13, 2, 29, tzinfo=UTC))  # 07:59 IST
    assert queue_admin_summary(s, "999", now=NOW)
    assert not queue_admin_summary(s, "999", now=NOW)
    msg = s.scalars(select(Outbox)).one()
    assert msg.idempotency_key == "admin-daily:2026-12-13:999" and msg.kind == "admin"
