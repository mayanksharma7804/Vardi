"""SitRep daily digest."""

from datetime import UTC, date, datetime
from itertools import count

from sqlalchemy import select

from vardi.db.models import Item, Outbox, SourceState, init_db, make_engine
from vardi.exams.facts import record_facts
from vardi.extract.fields import Extraction, ExtractionResult
from vardi.notify.digest import build_sitrep, queue_sitrep

DAY = date(2026, 12, 13)
_ids = count(1)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add_all([SourceState(id="navy"), SourceState(id="employment-news")])
    s.flush()
    return s


def _item(s, title, doc_type, seen_utc, *, source="navy", baseline=False):
    n = next(_ids)
    s.add(Item(source_id=source, key=f"k{n}", url=f"https://x.test/{n}", title_raw=title, title_norm=title.lower(),
               type=doc_type, type_conf=0.9, is_baseline=baseline, first_seen_at=seen_utc))


def _last_date(s, exam_key, on):
    r = ExtractionResult()
    r.fields["apply_end"] = Extraction("apply_end", on, 1, "last date", 0.9, "anchor:0")
    record_facts(s, exam_key, r)


def test_sitrep_groups_today_by_type_and_lists_deadlines():
    s = _session()
    # 13 Dec IST runs from 12 Dec 18:30 UTC to 13 Dec 18:30 UTC
    _item(s, "Navy SSC Executive Jan 2028 notification", "notification", datetime(2026, 12, 12, 19, 0, tzinfo=UTC))
    _item(s, "10+2 B.Tech Jul 2027 SSB call-up list", "ssb_callup", datetime(2026, 12, 13, 6, 0, tzinfo=UTC))
    _item(s, "Corrigendum: last date extended", "corrigendum", datetime(2026, 12, 13, 7, 0, tzinfo=UTC))
    _item(s, "Yesterday's notice", "notification", datetime(2026, 12, 12, 18, 0, tzinfo=UTC))
    _item(s, "Old notice from baseline", "notification", datetime(2026, 12, 13, 5, 0, tzinfo=UTC), baseline=True)
    _item(s, "Employment News issue", "other", datetime(2026, 12, 13, 5, 0, tzinfo=UTC), source="employment-news")
    _last_date(s, "afcat-2027-1", date(2026, 12, 14))
    _last_date(s, "cds-2027-1", date(2026, 12, 30))  # outside 7 days
    s.flush()

    text = build_sitrep(s, DAY, exclude_sources={"employment-news"})
    assert text.startswith("🗞 Vardi SitRep · 13 Dec 2026")
    assert "New today (3):" in text
    # groups follow the alert type order: notifications first
    assert text.index("NEW NOTIFICATION") < text.index("CORRIGENDUM") < text.index("SSB")
    assert "Yesterday" not in text and "baseline" not in text and "Employment" not in text
    assert "⏳ 14 Dec · afcat-2027-1 (tomorrow)" in text
    assert "cds-2027-1" not in text


def test_quiet_day_sends_nothing():
    assert build_sitrep(_session(), DAY) is None


def test_long_groups_are_capped():
    s = _session()
    for i in range(12):
        _item(s, f"Agniveer SSR merit list part {i}", "final_result", datetime(2026, 12, 13, 8, i, tzinfo=UTC))
    s.flush()
    text = build_sitrep(s, DAY)
    assert text.count("• Agniveer") == 8 and "…and 4 more" in text
    assert len(text) < 4096  # Telegram message limit


def test_queue_only_after_9pm_ist_and_once_per_day():
    s = _session()
    _item(s, "Navy notification", "notification", datetime(2026, 12, 13, 6, 0, tzinfo=UTC))
    s.flush()
    assert not queue_sitrep(s, "@ch", now=datetime(2026, 12, 13, 15, 29, tzinfo=UTC))  # 20:59 IST
    assert queue_sitrep(s, "@ch", now=datetime(2026, 12, 13, 15, 30, tzinfo=UTC))  # 21:00 IST
    assert not queue_sitrep(s, "@ch", now=datetime(2026, 12, 13, 16, 0, tzinfo=UTC))
    msg = s.scalars(select(Outbox)).one()
    assert msg.idempotency_key == "sitrep:2026-12-13:@ch" and msg.kind == "sitrep"


def test_queued_sitrep_is_html_safe():
    s = _session()
    _item(s, "Results & Merit <List> for SSC", "final_result", datetime(2026, 12, 13, 6, 0, tzinfo=UTC))
    s.flush()
    assert queue_sitrep(s, "@ch", now=datetime(2026, 12, 13, 16, 0, tzinfo=UTC))
    text = s.scalars(select(Outbox)).one().text
    assert "Results &amp; Merit &lt;List&gt;" in text
