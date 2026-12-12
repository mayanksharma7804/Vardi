from pathlib import Path

import pytest

from vardi.eval.metrics import accuracy, macro_f1, md_table, pct, per_class
from vardi.eval.titles import baseline, evaluate_titles, load_titles


def test_per_class_and_macro_f1():
    gold = ["a", "a", "b", "b"]
    pred = ["a", "b", "b", "b"]
    scores = {s.label: s for s in per_class(gold, pred)}
    assert scores["a"].precision == 1.0 and scores["a"].recall == 0.5
    assert scores["b"].precision == pytest.approx(2 / 3) and scores["b"].recall == 1.0
    assert scores["a"].support == 2 and scores["b"].support == 2
    assert macro_f1(gold, pred) == pytest.approx((2 / 3 + 0.8) / 2)
    assert accuracy(gold, pred) == 0.75


def test_metrics_edge_cases():
    assert macro_f1([], []) == 0.0
    assert accuracy([], []) == 0.0
    # A label that is only ever predicted (never gold) is not averaged in.
    assert [s.label for s in per_class(["a"], ["z"])] == ["a"]
    with pytest.raises(ValueError):
        accuracy(["a"], ["a", "b"])


def test_pct_and_table():
    assert pct(0.98765) == "98.8%"
    assert md_table(["A", "B"], [[1, "x"]]) == "| A | B |\n|---|---|\n| 1 | x |"


def test_baseline_is_naive():
    assert baseline("AFCAT 01/2027 Notification") == "notification"
    assert baseline("Corrigendum: last date extended") == "corrigendum"
    # The baseline has no priorities and no Hindi; the rules do.
    assert baseline("Marks of recommended candidates - NDA final result") == "final_result"
    assert baseline("शुद्धिपत्र") == "other"


def _csv(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "titles.csv"
    p.write_text(body, encoding="utf-8")
    return p


def test_load_titles_and_report(tmp_path):
    rows = load_titles(_csv(tmp_path, "title,type\n"
                            "AFCAT 01/2027 Notification,notification\n"
                            "Corrigendum - last date extended,corrigendum\n"
                            "Marks of Recommended Candidates NDA (I) 2026,marks_recommended\n"
                            "शुद्धिपत्र,corrigendum\n"
                            ",notification\n"))
    assert len(rows) == 4  # blank title skipped
    report = evaluate_titles(rows)
    assert report.n == 4
    assert report.rules_accuracy == 1.0
    assert report.baseline_accuracy < report.rules_accuracy
    assert report.errors == []
    md = report.markdown()
    assert "Keyword baseline" in md and "Vardi rules" in md and "marks_recommended" in md


def test_load_titles_rejects_unknown_type(tmp_path):
    with pytest.raises(ValueError, match="unknown types"):
        load_titles(_csv(tmp_path, "title,type\nSomething,notice\n"))
