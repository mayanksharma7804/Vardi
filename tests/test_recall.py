"""Recall cross-check against Employment News."""

from datetime import UTC, datetime, timedelta

from vardi.cli import main
from vardi.db.models import Item, SourceState, init_db, make_engine
from vardi.detect.normalize import normalize_title
from vardi.eval.recall import recall_rows, render_recall

T0 = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)


def _fill(s):
    s.add_all([SourceState(id="employment-news", status="ok"), SourceState(id="afcat", status="ok"),
               SourceState(id="upsc", status="ok")])
    s.flush()
    rows = [
        # Employment News (the reference sample)
        (1, "employment-news", "Indian Air Force: AFCAT 01/2027 notification for Flying and Ground Duty", 0),
        (2, "employment-news", "Combined Defence Services Examination (I), 2027", 0),
        (3, "employment-news", "Railway Recruitment Board NTPC 2027", 0),  # not a tracked exam
        (4, "employment-news", "Territorial Army Officers recruitment 2027", 0),  # tracked, missed
        # official sources
        (10, "afcat", "AFCAT 01/2027 Notification", -6),  # same cycle, 6 days earlier
        (11, "upsc", "CDS (I) 2027 Notification", -2),
        (12, "upsc", "NDA (I) 2025 result", -400),  # far outside the window
    ]
    for iid, src, title, days in rows:
        s.add(Item(id=iid, source_id=src, key=f"k{iid}", title_raw=title, title_norm=normalize_title(title),
                   type="notification", type_conf=0.9, first_seen_at=T0 + timedelta(days=days)))
    s.flush()


def test_recall_rows_and_report():
    s = init_db(make_engine(":memory:"))()
    _fill(s)
    rows = recall_rows(s)
    by_key = {r.key: r for r in rows}
    assert "rrb" not in " ".join(by_key)  # untracked exams are not counted
    assert by_key["afcat-2027-1"].found_item == 10 and by_key["afcat-2027-1"].lead_days == 6.0
    assert by_key["cds-2027-1"].found_item == 11
    missed = [r for r in rows if r.found_item is None]
    assert len(rows) == 3 and len(missed) == 1 and "Territorial Army" in missed[0].title
    text = render_recall(rows, 90)
    assert "Tracked-exam notices in Employment News: 3; also found by Vardi: 2 (66.7%)." in text
    assert "Median: Vardi had it 4.0 days before" in text
    assert "Territorial Army Officers recruitment 2027" in text
    assert "No Employment News notices" in render_recall([], None)


def test_cli_recall(tmp_path, capsys):
    db = tmp_path / "v.db"
    s = init_db(make_engine(db))()
    _fill(s)
    s.commit()
    assert main(["recall", "--days", "0", "--db", str(db)]) == 0
    assert "also found by Vardi: 2" in capsys.readouterr().out
