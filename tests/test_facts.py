from datetime import date

from vardi.db.models import init_db, make_engine
from vardi.exams.facts import current_facts, history, record_facts
from vardi.extract.fields import Extraction, ExtractionResult


def _res(**fields):
    r = ExtractionResult()
    for name, value in fields.items():
        r.fields[name] = Extraction(name, value, 2, f"…{name}…", 0.9, "anchor:0")
    return r


def test_first_record_then_corrigendum_diff():
    s = init_db(make_engine(":memory:"))()
    first = record_facts(s, "afcat-2027-1", _res(apply_end=date(2026, 12, 30), fee=550))
    assert {(c.field, c.old, c.new) for c in first} == {("apply_end", None, "30 Dec 2026"), ("fee", None, "₹550")}

    # same values again (e.g. re-parse of the same PDF): no changes
    assert record_facts(s, "afcat-2027-1", _res(apply_end=date(2026, 12, 30), fee=550)) == []

    # corrigendum extends the last date
    (chg,) = record_facts(s, "afcat-2027-1", _res(apply_end=date(2027, 1, 6)))
    assert (chg.label, chg.old, chg.new) == ("Last date", "30 Dec 2026", "06 Jan 2027")
    assert history(s, "afcat-2027-1", "apply_end") == ["30 Dec 2026", "06 Jan 2027"]
    cur = current_facts(s, "afcat-2027-1")
    assert set(cur) == {"apply_end", "fee"} and cur["apply_end"].value == '"2027-01-06"'


def test_low_confidence_fields_are_not_recorded():
    s = init_db(make_engine(":memory:"))()
    r = ExtractionResult()
    r.fields["apply_end"] = Extraction("apply_end", date(2026, 12, 30), 1, "x", 0.5, "anchor:0")
    assert record_facts(s, "cds-2027-1", r) == []
    assert current_facts(s, "cds-2027-1") == {}


def test_dob_window_human_format():
    s = init_db(make_engine(":memory:"))()
    (c,) = record_facts(s, "nda-2027-1", _res(dob_window=(date(2008, 7, 2), date(2011, 7, 1))))
    assert c.new == "02 Jul 2008 – 01 Jul 2011"
