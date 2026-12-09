"""Lifecycle timeline for `/status` on synthetic items."""

from datetime import UTC, date, datetime
from itertools import count

from vardi.classify.rules import DocType
from vardi.db.models import Item, SourceState, init_db, make_engine
from vardi.exams.lifecycle import FamilyLifecycle, family_of, load_lifecycles, timeline

_ids = count(1)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add(SourceState(id="src"))
    s.flush()  # items reference sources.id; no relationship() to order the inserts
    return s


def _item(s, exam_key, doc_type, on, *, baseline=False):
    n = next(_ids)
    s.add(Item(source_id="src", key=f"k{n}", url=f"https://x.test/{n}.pdf", title_raw=f"{exam_key} {doc_type}",
               title_norm=f"{exam_key} {doc_type}", type=doc_type, type_conf=0.9, is_baseline=baseline,
               exam_key=exam_key, first_seen_at=datetime(on.year, on.month, on.day, tzinfo=UTC)))


def _by_stage(t):
    return {s.stage: s for s in t.stages}


def test_done_expected_and_pending():
    s = _session()
    # two past cycles: written result 90 and 100 days after notification
    for key, notif, written in [("afcat-2025-1", date(2024, 12, 1), date(2025, 3, 1)),
                                ("afcat-2025-2", date(2025, 6, 1), date(2025, 9, 9))]:
        _item(s, key, DocType.NOTIFICATION, notif)
        _item(s, key, DocType.WRITTEN_RESULT, written)
    _item(s, "afcat-2027-1", DocType.NOTIFICATION, date(2026, 12, 1))
    _item(s, "afcat-2027-1", DocType.CORRIGENDUM, date(2026, 12, 20))  # not a stage
    s.flush()

    st = _by_stage(timeline(s, "afcat-2027-1"))
    assert st[DocType.NOTIFICATION].status == "done"
    assert st[DocType.NOTIFICATION].on == date(2026, 12, 1)
    assert st[DocType.WRITTEN_RESULT].status == "expected"
    # median gap of 90 and 100 days = 95 days
    assert st[DocType.WRITTEN_RESULT].on == date(2027, 3, 6)
    assert "2 past cycles" in st[DocType.WRITTEN_RESULT].note
    assert st[DocType.FINAL_RESULT].status == "pending"  # no history → no guess


def test_one_past_cycle_is_not_enough_to_guess():
    s = _session()
    _item(s, "cds-2025-1", DocType.NOTIFICATION, date(2024, 12, 11))
    _item(s, "cds-2025-1", DocType.WRITTEN_RESULT, date(2025, 5, 1))
    _item(s, "cds-2027-1", DocType.NOTIFICATION, date(2026, 12, 10))
    s.flush()
    assert _by_stage(timeline(s, "cds-2027-1"))[DocType.WRITTEN_RESULT].status == "pending"


def test_not_public_stages_from_config():
    s = _session()
    _item(s, "navy-btech-2027-jul", DocType.NOTIFICATION, date(2026, 11, 20), baseline=True)
    s.flush()
    t = timeline(s, "navy-btech-2027-jul")
    st = _by_stage(t)
    assert t.family == "navy-btech"
    assert st[DocType.NOTIFICATION].note == "first seen by Vardi"
    assert st[DocType.FINAL_RESULT].status == "not_public"
    assert "joining letters" in st[DocType.FINAL_RESULT].note
    text = t.render()
    assert "🔒 Merit list / final result" in text and "estimates" in text


def test_custom_stage_list_and_longest_family_match():
    fams = {
        "navy": FamilyLifecycle("navy"),
        "navy-ssc": FamilyLifecycle("navy-ssc", stages=(DocType.NOTIFICATION, DocType.SSB_CALLUP)),
    }
    assert family_of("navy-ssc-2027-jan", fams).id == "navy-ssc"
    s = _session()
    _item(s, "navy-ssc-2027-jan", DocType.SSB_CALLUP, date(2026, 10, 1))
    s.flush()
    t = timeline(s, "navy-ssc-2027-jan", fams)
    assert [(x.stage, x.status) for x in t.stages] == [
        (DocType.NOTIFICATION, "pending"), (DocType.SSB_CALLUP, "done")]


def test_config_loads_for_every_family():
    fams = load_lifecycles()
    assert {"afcat", "cds", "navy-btech"} <= set(fams)
    assert fams["afcat"].not_public == frozenset()
