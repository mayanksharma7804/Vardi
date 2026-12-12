import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from pdfgen import make_pdf

from vardi.catalog.attempts import Cycle
from vardi.cli import main
from vardi.eval.fields import LabelledDoc, baseline_extract, evaluate_fields, load_field_labels
from vardi.eval.lists import GoldRow, LabelledList, evaluate_lists, load_list_labels
from vardi.eval.metrics import accuracy, macro_f1, md_table, pct, per_class
from vardi.eval.projection import backtest, evaluate_projection
from vardi.eval.run import run_eval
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


# --- lists ------------------------------------------------------------------

LIST = [
    "Merit list for courses commencing Jun 2026 (test document) - 5 candidates",
    "S.No  Roll No   Name                 Written  SSB  Total",
    "1  0801234  TEST CANDIDATE ONE        201  250  451",
    "2  0801299  TEST CANDIDATE TWO        198  249  447",
    "3. 0805551  A. B. SAMPLE              190  240  430",
    "4  0807777  D'SOUZA TEST-NAME         188  239  427",
    "5  0809999  LAST ROW PERSON           180  238  418",
]
LIST_GOLD = [GoldRow("0801234", "TEST CANDIDATE ONE", 1), GoldRow("0801299", "TEST CANDIDATE TWO", 1),
             GoldRow("0805551", "A B Sample", 1), GoldRow("0807777", "D'SOUZA TEST-NAME", 1),
             GoldRow("0809999", "LAST ROW PERSON", 1)]


def test_list_eval_perfect_and_partial():
    lost_row = [LIST[0], *LIST[2:-1]]  # the last row is lost; the heading still says 5
    no_total = ["List (no count stated)", *LIST[2:4], "3  0800001  NOT IN LABELS  100  100  200"]
    r = evaluate_lists([
        LabelledList("ok", ["\n".join(LIST)], LIST_GOLD),
        LabelledList("lost", ["\n".join(lost_row)], LIST_GOLD),
        LabelledList("extra", ["\n".join(no_total)], LIST_GOLD[:2]),
    ])
    ok, lost, extra = r.lists
    assert (ok.precision, ok.recall, ok.names_exact, ok.names_checked, ok.count_check) == (1.0, 1.0, 5, 5, "pass")
    assert (lost.recall, lost.count_check, lost.missed) == (0.8, "fail", ["0809999"])
    assert (extra.precision, extra.count_check, extra.extra) == (2 / 3, "no total", ["0800001"])
    md = r.markdown()
    assert "3 lists" in md and "Count check passed on 1/2 lists" in md
    assert "on those, precision 100.0%, recall 100.0%" in md
    assert "lost: missed ['0809999']" in md


def test_list_eval_wrong_name_and_labelled_pages():
    page2 = "\n".join(["6  0811111  OTHER PAGE ROW  170  230  400"])
    gold = [*LIST_GOLD[:4], GoldRow("0809999", "SOMEONE ELSE", 1)]
    s = evaluate_lists([LabelledList("p1", ["\n".join(LIST), page2], gold, labelled_pages={1})]).lists[0]
    assert (s.predicted, s.matched, s.names_exact, s.names_checked) == (5, 5, 4, 5)


def test_load_list_labels(tmp_path):
    (tmp_path / "m.pdf").write_bytes(make_pdf([LIST]))
    (tmp_path / "m.json").write_text(json.dumps({"pdf": "m.pdf", "pages": [1]}), encoding="utf-8")
    (tmp_path / "m.csv").write_text("roll,name,page\n0801234,TEST CANDIDATE ONE,1\n0801299,,\n,,\n",
                                    encoding="utf-8")
    [item] = load_list_labels(tmp_path)
    assert item.gold == [GoldRow("0801234", "TEST CANDIDATE ONE", 1), GoldRow("0801299", None, None)]
    assert item.labelled_pages == {1}
    s = evaluate_lists([item]).lists[0]
    assert (s.matched, s.names_checked, s.names_exact, s.count_check) == (2, 1, 1, "pass")


def test_load_list_labels_errors(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"pdf": "m.pdf"}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing m.csv"):
        load_list_labels(tmp_path)
    (tmp_path / "m.csv").write_text("roll_no,name\n1,A\n", encoding="utf-8")
    with pytest.raises(ValueError, match="'roll' column"):
        load_list_labels(tmp_path)


# --- projection -------------------------------------------------------------


def _cyc(label, course, dob_min, dob_max, apply_end=None, entry="afcat-flying", projected=False):
    return Cycle(entry, label, date.fromisoformat(dob_min), date.fromisoformat(dob_max),
                 date.fromisoformat(course), apply_end=date.fromisoformat(apply_end) if apply_end else None,
                 projected=projected)


HISTORY = [
    _cyc("AFCAT 01/2025", "2026-01-01", "2002-01-02", "2006-01-01", "2024-12-30"),
    _cyc("AFCAT 02/2025", "2026-07-01", "2002-07-02", "2006-07-01", "2025-06-30"),
    _cyc("AFCAT 01/2026", "2027-01-01", "2003-01-02", "2007-01-01", "2025-12-30"),  # exactly +6 months
    _cyc("AFCAT 02/2026", "2027-07-01", "2003-07-02", "2007-07-01", "2026-07-05"),  # last date 5 days later
]


def test_backtest_predicts_each_cycle_from_earlier_ones():
    preds = backtest(HISTORY + [_cyc("proj", "2028-01-01", "2004-01-02", "2008-01-01", projected=True)])
    assert [(p.actual, p.history) for p in preds] == [("AFCAT 01/2026", 2), ("AFCAT 02/2026", 3)]
    assert preds[0].errors == {"dob_min": 0, "dob_max": 0, "course_start": 0, "apply_end": 0}
    assert preds[1].errors["apply_end"] == -5 and preds[1].errors["dob_min"] == 0
    assert len(backtest(HISTORY, min_history=1)) == 3


def test_projection_report():
    md = evaluate_projection(HISTORY).markdown()
    assert "2 predictions" in md
    assert "| apply_end | 2 | 50.0% | 2.5 |" in md and "| dob_min | 2 | 100.0% | 0.0 |" in md
    assert "afcat-flying → AFCAT 02/2026: apply_end -5d" in md
    assert "Not enough cited cycles" in evaluate_projection(HISTORY[:2]).markdown()


# --- run / CLI --------------------------------------------------------------


def test_run_eval_with_no_labels(tmp_path):
    md = run_eval(labels=tmp_path, catalogue=tmp_path / "none.yaml", today=date(2027, 1, 1))
    assert md.startswith("# Vardi evaluation (01 Jan 2027)")
    assert md.count("No labels yet") == 3 and "Not enough cited cycles" in md
    assert "Labels: " + tmp_path.name in md  # no absolute local path in the report


def test_run_eval_all_parts(tmp_path):
    (tmp_path / "titles.csv").write_text("title,type\nAFCAT 01/2027 Notification,notification\n", encoding="utf-8")
    (tmp_path / "fields").mkdir()
    (tmp_path / "fields" / "n.pdf").write_bytes(make_pdf([NOTICE[0].split("\n"), NOTICE[1].split("\n")]))
    _label(tmp_path / "fields", "test-doc", {"pdf": "n.pdf", "fields": {"fee": 550}})
    _label(tmp_path / "fields", "dev-doc", {"pdf": "n.pdf", "split": "dev", "fields": {"fee": 550}})
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "m.pdf").write_bytes(make_pdf([LIST]))
    (tmp_path / "lists" / "m.json").write_text(json.dumps({"pdf": "m.pdf"}), encoding="utf-8")
    (tmp_path / "lists" / "m.csv").write_text("roll\n0801234\n", encoding="utf-8")
    md = run_eval(labels=tmp_path, catalogue=tmp_path / "none.yaml")
    assert "Title classification (1 titles)" in md
    assert "Field extraction (1 PDFs)" in md and "field split: test" in md
    assert "List extraction (1 lists)" in md
    assert "Field extraction (2 PDFs)" in run_eval("fields", labels=tmp_path, split=None)
    with pytest.raises(ValueError, match="unknown eval"):
        run_eval("speed", labels=tmp_path)


def test_cli_eval_writes_report(tmp_path, capsys):
    (tmp_path / "titles.csv").write_text("title,type\nAdmit card for CDS (I) 2027,admit_card\n", encoding="utf-8")
    out = tmp_path / "reports" / "r.md"
    assert main(["eval", "titles", "--labels", str(tmp_path), "-o", str(out)]) == 0
    assert "wrote" in capsys.readouterr().out
    assert "| Vardi rules | 100.0% | 100.0% |" in out.read_text(encoding="utf-8")


def test_run_eval_reports_a_broken_catalogue(tmp_path):
    bad = tmp_path / "entries.yaml"
    bad.write_text("cycles:\n  - entry: nope\n", encoding="utf-8")
    md = run_eval("projection", labels=tmp_path, catalogue=bad)
    assert "The catalogue could not be loaded" in md
