import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from pdfgen import make_pdf

from vardi.eval.fields import LabelledDoc, baseline_extract, evaluate_fields, load_field_labels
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


# --- fields -----------------------------------------------------------------

NOTICE = [
    "AFCAT 01/2027 (illustrative test text)\n"
    "Online registration will open on 01 Dec 2026 and online registration will close on 30 Dec 2026.\n"
    "Date of examination: 14 Feb 2027 (tentative).",
    "Flying Branch: born not earlier than 02 Jan 2004 and not later than 01 Jan 2008.\n"
    "Examination fee of Rs. 550 + GST is payable online.",
]
GOLD = {"apply_start": date(2026, 12, 1), "apply_end": date(2026, 12, 30), "exam_date": date(2027, 2, 14),
        "dob_window": (date(2004, 1, 2), date(2008, 1, 1)), "fee": 550}


def test_baseline_extract_reads_the_easy_case():
    assert baseline_extract(NOTICE) == GOLD


def test_fields_report_counts_abstention_and_wrong_values():
    docs = [
        LabelledDoc("clean", NOTICE, GOLD),
        # Two entries in one notice: Vardi abstains, the baseline takes the first date.
        LabelledDoc("two-entries", ["Entry A: last date 30.12.2026. Entry B: last date 15.01.2027."],
                    {"apply_end": date(2027, 1, 15), "exam_date": None}),
        # The exam date is not stated; "exam" appears near another date.
        LabelledDoc("no-exam-date", ["Admit cards for the exam will be issued on 01 Feb 2027."],
                    {"exam_date": None}, split="dev"),
    ]
    r = evaluate_fields(docs)
    v, b = r.vardi, r.baseline
    assert (v["apply_end"].shown, v["apply_end"].correct, v["apply_end"].present) == (1, 1, 2)
    assert v["apply_end"].precision == 1.0 and v["apply_end"].coverage == 0.5
    assert (b["apply_end"].shown, b["apply_end"].wrong) == (2, 1)
    assert (v["exam_date"].labelled, v["exam_date"].present, v["exam_date"].wrong) == (3, 1, 0)
    assert b["exam_date"].wrong == 1
    assert sum(s.wrong for s in v.values()) == 0
    md = r.markdown()
    assert "3 PDFs" in md and "Wrong values shown: Vardi 0, baseline 2." in md
    assert evaluate_fields(docs, split="dev").n == 1


def test_fields_report_lists_vardi_mistakes():
    r = evaluate_fields([LabelledDoc("x", NOTICE, {**GOLD, "fee": 600})])
    assert r.vardi["fee"].wrong == 1
    assert "x: fee labelled 600, shown 550" in r.markdown()


def _label(tmp_path: Path, name: str, spec: dict) -> None:
    (tmp_path / f"{name}.json").write_text(json.dumps(spec), encoding="utf-8")


def test_load_field_labels_from_pdf(tmp_path):
    pdf = make_pdf([NOTICE[0].split("\n"), NOTICE[1].split("\n")])
    (tmp_path / "n.pdf").write_bytes(pdf)
    sha = hashlib.sha256(pdf).hexdigest()
    _label(tmp_path, "a", {"pdf": "n.pdf", "sha256": sha, "split": "dev",
                           "fields": {"apply_end": "2026-12-30", "exam_date": None,
                                      "dob_window": ["2004-01-02", "2008-01-01"], "fee": 550}})
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / f"{sha}.pdf").write_bytes(pdf)
    _label(tmp_path, "b", {"sha256": sha, "fields": {"apply_start": "2026-12-01"}})
    docs = load_field_labels(tmp_path, docs_dir=docs_dir)
    assert [d.name for d in docs] == ["a", "b"]
    assert docs[0].split == "dev" and docs[1].split == "test"
    assert docs[0].gold == {"apply_end": date(2026, 12, 30), "exam_date": None,
                            "dob_window": (date(2004, 1, 2), date(2008, 1, 1)), "fee": 550}
    r = evaluate_fields(docs)
    assert r.vardi["apply_end"].correct == 1 and r.vardi["apply_start"].correct == 1


@pytest.mark.parametrize("spec, msg", [
    ({"pdf": "n.pdf", "fields": {"last_date": "2026-12-30"}}, "unknown fields"),
    ({"pdf": "n.pdf", "fields": {"fee": "550"}}, "integer"),
    ({"pdf": "n.pdf", "fields": {"dob_window": ["2004-01-02"]}}, "dob_window"),
    ({"fields": {"fee": 550}}, "'pdf' or 'sha256'"),
    ({"pdf": "n.pdf", "sha256": "0" * 64, "fields": {"fee": 550}}, "does not match"),
])
def test_load_field_labels_rejects_bad_labels(tmp_path, spec, msg):
    (tmp_path / "n.pdf").write_bytes(make_pdf([["Examination fee of Rs. 550"]]))
    _label(tmp_path, "bad", spec)
    with pytest.raises(ValueError, match=msg):
        load_field_labels(tmp_path, docs_dir=tmp_path)
