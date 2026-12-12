"""Funnel and cut-off statistics from stored lists (synthetic rows, no real people)."""

from itertools import count

from vardi.bot.commands import BotContext, handle
from vardi.db.models import Item, SourceState, init_db, make_engine
from vardi.exams.stats import _checked_total, cutoff, cutoff_history, funnel, render_funnel
from vardi.lists.rows import ListResult, Row
from vardi.lists.store import save_list

_ids = count(1)


def _session():
    s = init_db(make_engine(":memory:"))()
    s.add(SourceState(id="upsc"))
    s.flush()
    return s


def _list(s, exam_key, kind, rows, *, problems=()):
    n = next(_ids)
    it = Item(source_id="upsc", key=f"k{n}", url=f"https://upsc.gov.in/{n}.pdf", title_raw="list",
              title_norm="list", type=kind, type_conf=0.9, exam_key=exam_key)
    s.add(it)
    s.flush()
    res = ListResult([Row(i + 1, roll, f"CANDIDATE {i}", tuple(nums), 1, i) for i, (roll, nums) in enumerate(rows)],
                     stated_total=None, problems=list(problems))
    return save_list(s, it, res)


def test_checked_total():
    assert _checked_total([201, 250, 451]) == 451
    assert _checked_total([120.5, 110, 250, 480.5]) == 480.5  # all three parts sum to the total
    assert _checked_total([201, 250, 57]) is None  # last number is a rank, not a total
    assert _checked_total([451]) is None


def test_funnel_counts_distinct_rolls_and_flags_partial():
    s = _session()
    _list(s, "cds-2027-1", "written_result", [(f"08{i:05d}", ()) for i in range(40)])
    # merit list published in two parts; one roll appears in both
    _list(s, "cds-2027-1", "final_result", [("0800001", ()), ("0800002", ())])
    _list(s, "cds-2027-1", "final_result", [("0800002", ()), ("0800003", ())], problems=["gap"])
    stages = funnel(s, "cds-2027-1")
    assert [(x.label, x.count, x.exact) for x in stages] == [("written", 40, True), ("merit list", 3, False)]
    assert render_funnel(stages) == "👥 Funnel: written 40 → merit list ≈3 (≈ = list only partly read)"
    assert render_funnel(funnel(s, "nda-2027-1")) is None


def test_cutoff_uses_only_rows_whose_total_adds_up():
    s = _session()
    rows = [(f"08{i:05d}", (200 + i, 250, 450 + i)) for i in range(6)]
    rows.append(("0899999", (100, 100, 7)))  # misread row: ignored
    _list(s, "cds-2026-2", "marks_recommended", rows)
    c = cutoff(s, "cds-2026-2")
    assert (c.lowest_total, c.median_total, c.checked_rows, c.all_rows) == (450, 452.5, 6, 7)

    _list(s, "cds-2027-1", "marks_recommended", rows[:3])  # too few checked rows → no claim
    assert cutoff(s, "cds-2027-1") is None
    assert [c.exam_key for c in cutoff_history(s, "cds")] == ["cds-2026-2"]


def test_bot_status_and_cutoff_commands():
    s = _session()
    _list(s, "cds-2026-2", "marks_recommended", [(f"08{i:05d}", (200 + i, 250, 450 + i)) for i in range(6)])
    _list(s, "cds-2026-2", "final_result", [("0800001", ())])
    ctx = BotContext(official_hosts=frozenset())
    assert "👥 Funnel: merit list 1" in handle(s, 1, "/status cds-2026-2", ctx)
    text = handle(s, 1, "/cutoff cds", ctx)
    assert "• cds-2026-2: lowest 450, median 452.5 (6 of 6 rows checked)" in text
    assert "Not an official cut-off" in text
    assert "No marks lists for nda" in handle(s, 1, "/cutoff nda", ctx)
    assert "Usage" in handle(s, 1, "/cutoff nothing", ctx)
