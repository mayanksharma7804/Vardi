"""Catalogue vs notification facts: mismatches and unlisted cycles reach the admin."""

import json
from datetime import UTC, datetime, timedelta

from vardi.catalog.entries import CatalogueFile
from vardi.catalog.mismatch import _family, find_mismatches, render_catalogue_check, unlisted_cycles
from vardi.db.models import Fact, init_db, make_engine
from vardi.notify.admin import build_admin_summary

HOSTS = frozenset({"afcat.cdac.in"})
CITE = {"url": "https://afcat.cdac.in/AFCAT/test.pdf", "page": 4}
NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)


def _cat(cycles):
    return CatalogueFile.model_validate({
        "entries": [{"id": "afcat-flying", "name": "AFCAT Flying", "service": "Air Force", "flying": True,
                     "citation": CITE},
                    {"id": "afcat-ground", "name": "AFCAT Ground Duty", "service": "Air Force", "citation": CITE}],
        "cycles": cycles,
    }, context={"official_hosts": HOSTS})


FLYING = {"entry": "afcat-flying", "label": "AFCAT 01/2027 Flying", "exam_key": "afcat-2027-1",
          "dob_min": "2004-01-02", "dob_max": "2008-01-01", "course_start": "2028-01-01",
          "apply_start": "2026-12-01", "apply_end": "2026-12-30", "citation": CITE}
GROUND = {**FLYING, "entry": "afcat-ground", "label": "AFCAT 01/2027 Ground", "dob_min": "2002-01-02"}


def _fact(s, exam_key, field, value, valid_from=NOW):
    s.add(Fact(exam_key=exam_key, field=field, value=json.dumps(value), confidence=0.9, method="anchor:0",
               valid_from=valid_from))
    s.flush()


def _session():
    return init_db(make_engine(":memory:"))()


def test_family():
    assert _family("afcat-2027-1") == "afcat"
    assert _family("cds-2027-2") == "cds"
    assert _family("tgc-145") == "tgc"
    assert _family("navy-ssc-2027-1") == "navy-ssc"


def test_agreeing_notice_raises_nothing():
    s = _session()
    _fact(s, "afcat-2027-1", "dob_window", ["2002-01-02", "2008-01-01"])  # the ground-duty window
    _fact(s, "afcat-2027-1", "apply_end", "2026-12-30")
    assert find_mismatches(s, _cat([FLYING, GROUND])) == []
    assert render_catalogue_check(s, _cat([FLYING, GROUND])) == []


def test_changed_window_and_last_date_are_reported():
    s = _session()
    _fact(s, "afcat-2027-1", "dob_window", ["2005-01-02", "2009-01-01"])
    _fact(s, "afcat-2027-1", "apply_end", "2027-01-06")
    _fact(s, "afcat-2027-1", "apply_start", "2026-12-01")  # agrees
    found = {m.field: m for m in find_mismatches(s, _cat([FLYING, GROUND]))}
    assert set(found) == {"dob_window", "apply_end"}
    assert found["apply_end"].render() == ("afcat-2027-1 apply_end: catalogue 30 Dec 2026, notice 06 Jan 2027 "
                                           "(AFCAT 01/2027 Flying, AFCAT 01/2027 Ground)")
    assert found["dob_window"].catalogue == "02 Jan 2002 – 01 Jan 2008; 02 Jan 2004 – 01 Jan 2008"
    assert found["dob_window"].notice == "02 Jan 2005 – 01 Jan 2009"


def test_cycle_without_a_date_is_not_compared_on_it():
    s = _session()
    _fact(s, "afcat-2027-1", "apply_end", "2027-01-06")
    no_dates = {k: v for k, v in FLYING.items() if k not in ("apply_start", "apply_end")}
    assert find_mismatches(s, _cat([no_dates])) == []


def test_unlisted_cycle_in_a_tracked_family():
    s = _session()
    _fact(s, "afcat-2027-2", "apply_end", "2027-06-30")  # newer AFCAT cycle, not in the catalogue
    _fact(s, "cds-2027-1", "apply_end", "2026-12-30")  # family not in the catalogue: ignored
    _fact(s, "afcat-2027-1", "apply_end", "2026-12-30")
    assert unlisted_cycles(s, _cat([FLYING])) == ["afcat-2027-2"]
    assert unlisted_cycles(s, _cat([{k: v for k, v in FLYING.items() if k != "exam_key"}])) == []


def test_admin_summary_includes_catalogue_check():
    s = _session()
    _fact(s, "afcat-2027-1", "apply_end", "2027-01-06")
    text = build_admin_summary(s, NOW, catalogue=lambda: _cat([FLYING]))
    assert "📚 Catalogue differs from a notice: afcat-2027-1 apply_end: catalogue 30 Dec 2026" in text

    def broken():
        raise ValueError("cycle X refers to unknown entry y")

    text = build_admin_summary(s, NOW, catalogue=broken)
    assert "📚 config/entries.yaml could not be loaded: cycle X refers to unknown entry y" in text
    assert "📚" not in build_admin_summary(s, NOW)


def test_unlisted_reminder_stops_after_two_weeks():
    s = _session()
    _fact(s, "afcat-2026-2", "apply_end", "2026-06-30", valid_from=NOW - timedelta(days=30))
    _fact(s, "afcat-2027-2", "apply_end", "2027-06-30", valid_from=NOW - timedelta(days=3))
    lines = render_catalogue_check(s, _cat([FLYING]), NOW)
    assert lines == ["📚 afcat-2027-2 is notified but not in config/entries.yaml (still an estimate)"]
    assert unlisted_cycles(s, _cat([FLYING])) == ["afcat-2026-2", "afcat-2027-2"]  # no time limit
