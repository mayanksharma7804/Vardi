"""Stored lists: /find across lists and /myroll DMs (synthetic lists, made-up names)."""

from itertools import count

from sqlalchemy import func, select

from vardi.db.models import Item, ListRow, Outbox, SourceState, init_db, make_engine
from vardi.lists.rows import extract_rows
from vardi.lists.store import find_everywhere, notify_watchers, render_find, save_list
from vardi.users.store import watch_roll

LIST = "\n".join([
    "AFCAT 01/2027 merit list for courses commencing Jan 2028 (test document) - 3 candidates",
    "S.No  Roll No   Name                 Written  SSB  Total",
    "1  2701234  TEST CANDIDATE ONE        201  250  451",
    "2  2701299  TEST CANDIDATE TWO        198  249  447",
    "3  2705551  A. B. SAMPLE              190  240  430",
])
_ids = count(1)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add(SourceState(id="afcat"))
    s.flush()
    return s


def _item(s, exam_key="afcat-2027-1", doc_type="final_result"):
    n = next(_ids)
    it = Item(source_id="afcat", key=f"k{n}", url=f"https://afcat.cdac.in/x/{n}.pdf", title_raw="Merit list",
              title_norm="merit list", type=doc_type, type_conf=0.9, exam_key=exam_key)
    s.add(it)
    s.flush()
    return it


def test_save_is_idempotent_and_has_no_dob_column():
    s = _session()
    it = _item(s)
    res = extract_rows([LIST])
    a = save_list(s, it, res)
    assert save_list(s, it, res).id == a.id
    assert (a.status, a.stated_total, a.parsed_total) == ("ok", 3, 3)
    assert s.scalar(select(func.count()).select_from(ListRow)) == 3
    assert "dob" not in {c.name for c in ListRow.__table__.columns}


def test_find_across_lists_and_partial_warning():
    s = _session()
    save_list(s, _item(s, doc_type="written_result"), extract_rows([LIST.replace("3 candidates", "4 candidates")]))
    save_list(s, _item(s), extract_rows([LIST]))
    hits = find_everywhere(s, " 2701299 ")
    assert [h.kind for h in hits] == ["final_result", "written_result"]  # newest first
    assert not hits[0].partial and hits[1].partial
    text = render_find("2701299", hits)
    assert "merit list / final result (afcat-2027-1): TEST CANDIDATE TWO, page 1, S.No 2" in text
    assert "only partly read" in text and "unofficial" in text

    miss = render_find("9999999", find_everywhere(s, "9999999"))
    assert "does not mean you are not in it" in miss


def test_watchers_get_found_or_honest_not_found_dm():
    s = _session()
    watch_roll(s, 1, "afcat-2027-1", "2705551")
    watch_roll(s, 2, "afcat-2027-1", "2700000")
    watch_roll(s, 3, "cds-2027-1", "2705551")  # different exam: not notified
    it = _item(s)
    res = extract_rows([LIST])
    assert notify_watchers(s, it, save_list(s, it, res), res) == 2
    assert notify_watchers(s, it, save_list(s, it, res), res) == 0  # idempotent
    msgs = {m.chat_id: m.text for m in s.scalars(select(Outbox))}
    assert set(msgs) == {"1", "2"}
    assert msgs["1"].startswith("🎉 Roll no 2705551 is in the merit list / final result (afcat-2027-1)")
    assert "not found in our reading" in msgs["2"] and "check the official PDF" in msgs["2"]
    assert "failed" not in msgs["2"].lower()
    assert it.url in msgs["2"]


def test_unreadable_list_says_so():
    s = _session()
    watch_roll(s, 1, "afcat-2027-1", "2705551")
    it = _item(s)
    res = extract_rows(["(scanned page: no text)"])
    rl = save_list(s, it, res)
    assert rl.status == "unreadable"
    notify_watchers(s, it, rl, res)
    text = s.scalars(select(Outbox)).one().text
    assert text.startswith("📄 The merit list / final result (afcat-2027-1) is out, but Vardi could not read it")


def test_course_label_in_find_and_dm():
    from vardi.lists.course import find_course

    s = _session()
    it = _item(s)
    res = extract_rows([LIST])
    rl = save_list(s, it, res, course=find_course(LIST))
    assert rl.course == "course starting Jan 2028"
    [hit] = find_everywhere(s, "2701234")
    assert hit.render("2701234").startswith("✅ Roll no 2701234 is in ") and ", course starting Jan 2028:" in hit.render("2701234")
    watch_roll(s, 8, "afcat-2027-1", "2701299")
    notify_watchers(s, it, rl, res)
    dm = s.scalars(select(Outbox.text).where(Outbox.chat_id == "8")).one()
    assert "course starting Jan 2028" in dm
