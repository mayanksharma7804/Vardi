"""Pipeline latency and the manual competitor log."""

from datetime import UTC, datetime, timedelta

import pytest

from vardi.cli import main
from vardi.db.models import (
    CompetitorPost,
    Document,
    Item,
    Outbox,
    SourceState,
    init_db,
    make_engine,
)
from vardi.eval.latency import (
    competitor_leads,
    detection_latency,
    log_competitor,
    median,
    percentile,
    pipeline_latency,
    render_latency,
)
from vardi.notify.reminders import IST

T0 = datetime(2026, 12, 13, 4, 0, tzinfo=UTC)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add(SourceState(id="afcat", status="ok"))
    s.flush()
    return s


def _item(s, iid: int, seen: datetime, sent_after: timedelta | None, *, channel: bool = True) -> None:
    s.add(Item(id=iid, source_id="afcat", key=f"k{iid}", title_raw="t", title_norm="t", type="notification",
               type_conf=0.9, first_seen_at=seen))
    s.flush()
    if sent_after is not None:
        key = f"item:{iid}:channel" if channel else f"item:{iid}:dm:5"
        s.add(Outbox(idempotency_key=key, chat_id="@vardi", kind="item", text="x", item_id=iid,
                     sent_at=seen + sent_after))
    s.flush()


def test_percentile_and_median():
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10
    assert percentile([7], 95) == 7
    assert median([1, 3]) == 2 and median([3, 1, 2]) == 2


def test_pipeline_latency_counts_only_sent_channel_alerts():
    s = _session()
    _item(s, 1, T0, timedelta(seconds=30))
    _item(s, 2, T0, timedelta(minutes=3))
    _item(s, 3, T0, None)  # not sent yet
    _item(s, 4, T0, timedelta(seconds=5), channel=False)  # a DM, not the channel alert
    assert sorted(pipeline_latency(s)) == [30.0, 180.0]
    text = render_latency(s)
    assert "| 2 | 30 s | 3.0 min | 3.0 min |" in text
    assert "No competitor posts logged yet" in text


def test_competitor_leads_and_report():
    s = _session()
    _item(s, 1, T0, timedelta(seconds=40))
    _item(s, 2, T0, timedelta(seconds=40))
    _item(s, 3, T0, None)
    sent = T0 + timedelta(seconds=40)
    log_competitor(s, "@chan_a", 1, sent + timedelta(minutes=12))
    log_competitor(s, "@chan_a", 2, sent - timedelta(minutes=4))
    log_competitor(s, "@chan_b", 1, sent + timedelta(hours=2))
    log_competitor(s, "@chan_b", 3, T0)  # we never alerted item 3: not compared
    assert competitor_leads(s) == {"@chan_a": [12.0, -4.0], "@chan_b": [120.0]}
    text = render_latency(s)
    assert "| @chan_a | 2 | +4 min | 50.0% |" in text
    assert "| @chan_b | 1 | +120 min | 100.0% |" in text


def test_log_competitor_updates_and_validates():
    s = _session()
    _item(s, 1, T0, timedelta(seconds=40))
    log_competitor(s, "@chan_a", 1, T0, "first guess")
    log_competitor(s, " @chan_a ", 1, T0 + timedelta(minutes=1), "corrected")
    [post] = s.query(CompetitorPost).all()
    assert post.note == "corrected" and post.channel == "@chan_a"
    with pytest.raises(ValueError, match="no item 9"):
        log_competitor(s, "@chan_a", 9, T0)
    with pytest.raises(ValueError, match="timezone"):
        log_competitor(s, "@chan_a", 1, datetime(2026, 12, 13, 10, 0))


def test_cli_competitor_and_latency(tmp_path, capsys):
    db = tmp_path / "v.db"
    s = init_db(make_engine(db))()
    s.add(SourceState(id="afcat", status="ok"))
    s.flush()
    _item(s, 1, T0, timedelta(seconds=40))
    s.commit()
    s.close()

    # 09:45 IST = 04:15 UTC, 14m20s after our alert at 04:00:40 UTC
    assert main(["competitor", "@chan_a", "1", "2026-12-13 09:45", "--db", str(db)]) == 0
    assert "logged @chan_a for item 1 at 13 Dec 2026 09:45 IST" in capsys.readouterr().out
    assert main(["competitor", "@chan_a", "1", "13/12/2026 9:45", "--db", str(db)]) == 2
    assert main(["competitor", "@chan_a", "7", "2026-12-13 09:45", "--db", str(db)]) == 2
    capsys.readouterr()
    assert main(["latency", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "| @chan_a | 1 | +14 min | 100.0% |" in out

    s = init_db(make_engine(db))()
    [post] = s.query(CompetitorPost).all()
    assert post.posted_at.replace(tzinfo=UTC) == datetime(2026, 12, 13, 9, 45, tzinfo=IST)


def test_detection_latency_from_last_modified():
    s = _session()
    cases = {
        1: "Sun, 13 Dec 2026 03:50:00 GMT",  # 10 min before first seen
        2: "Sun, 13 Dec 2026 03:00:00 GMT",  # 1 h before
        3: "Mon, 01 Jan 2024 00:00:00 GMT",  # old file re-linked: left out
        4: "Sun, 13 Dec 2026 05:00:00 GMT",  # after first seen (clock skew): left out
        5: "not a date",
    }
    for iid, header in cases.items():
        sha = f"{iid:064d}"
        s.add(Document(sha256=sha, url=f"https://x/{iid}.pdf", size=1, http_last_modified=header))
        _item(s, iid, T0, None)
        s.get(Item, iid).document_sha256 = sha
    _item(s, 6, T0, None)  # no document
    s.flush()
    found = detection_latency(s)
    assert sorted(found.seconds) == [600.0, 3600.0] and found.skipped == 3
    assert (found.from_header, found.from_pdf) == (2, 0)
    assert "| 2 | 10.0 min | 60.0 min | 60.0 min |" in render_latency(s)
    assert "3 left out as not an upload time" in render_latency(s)


def test_admin_summary_shows_last_day_latency():
    from vardi.notify.admin import build_admin_summary

    s = _session()
    _item(s, 1, T0 - timedelta(days=3), timedelta(minutes=9))  # sent days ago: not counted
    _item(s, 2, T0, timedelta(seconds=30))
    _item(s, 3, T0, timedelta(seconds=50))
    assert sorted(pipeline_latency(s, since=T0 - timedelta(hours=1))) == [30.0, 50.0]
    text = build_admin_summary(s, T0 + timedelta(hours=2))
    assert "Alert latency: p50 30 s, p95 50 s (2 alerts)" in text


def test_detection_falls_back_to_pdf_creation_date():
    s = _session()
    # 7: no header, created 30 min before first seen; 8: bad header, created 2 h before
    # 9: header wins over the creation date; 10: creation date after first seen: left out
    docs = {7: (None, T0 - timedelta(minutes=30)), 8: ("garbage", T0 - timedelta(hours=2)),
            9: ("Sun, 13 Dec 2026 03:55:00 GMT", T0 - timedelta(days=3)), 10: (None, T0 + timedelta(hours=1))}
    for iid, (header, created) in docs.items():
        sha = f"{iid:064d}"
        s.add(Document(sha256=sha, url=f"https://x/{iid}.pdf", size=1, http_last_modified=header,
                       pdf_created=created))
        _item(s, iid, T0, None)
        s.get(Item, iid).document_sha256 = sha
    s.flush()
    found = detection_latency(s)
    assert sorted(found.seconds) == [300.0, 1800.0, 7200.0] and found.skipped == 1
    assert (found.from_header, found.from_pdf) == (1, 2)
    assert "2 from the PDF's creation date instead, an upper bound" in render_latency(s)
