"""Title classification: Vardi's rules vs a naive keyword baseline (macro-F1).

Labels: eval/labels/titles.csv with columns ``title,type`` (type = a DocType value),
labelled by hand without looking at what the classifier says.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from vardi.classify.rules import DocType, classify
from vardi.eval.metrics import ClassScore, accuracy, macro_f1, md_table, pct, per_class

# What a quick script would do: first keyword wins, no Hindi, no priorities.
_BASELINE = [("corrigendum", DocType.CORRIGENDUM), ("admit card", DocType.ADMIT_CARD),
             ("answer key", DocType.ANSWER_KEY), ("result", DocType.FINAL_RESULT),
             ("merit", DocType.FINAL_RESULT), ("notification", DocType.NOTIFICATION),
             ("advertisement", DocType.NOTIFICATION)]


def baseline(title: str) -> str:
    t = title.lower()
    return next((dt.value for kw, dt in _BASELINE if kw in t), DocType.OTHER.value)


@dataclass(frozen=True)
class TitleReport:
    n: int
    rules_macro_f1: float
    rules_accuracy: float
    baseline_macro_f1: float
    baseline_accuracy: float
    per_class: list[ClassScore]
    errors: list[tuple[str, str, str]]  # (title, gold, predicted)

    def markdown(self) -> str:
        head = md_table(["Method", "Macro-F1", "Accuracy"], [
            ["Keyword baseline", pct(self.baseline_macro_f1), pct(self.baseline_accuracy)],
            ["Vardi rules", pct(self.rules_macro_f1), pct(self.rules_accuracy)],
        ])
        classes = md_table(["Type", "Precision", "Recall", "F1", "Support"],
                           [[c.label, pct(c.precision), pct(c.recall), pct(c.f1), c.support] for c in self.per_class])
        return f"### Title classification ({self.n} titles)\n\n{head}\n\n{classes}"


def load_titles(path: Path) -> list[tuple[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = [(r["title"].strip(), r["type"].strip()) for r in csv.DictReader(f) if r.get("title", "").strip()]
    valid = {t.value for t in DocType}
    bad = [t for _, t in rows if t not in valid]
    if bad:
        raise ValueError(f"unknown types in {path}: {sorted(set(bad))}")
    return rows


def evaluate_titles(rows: list[tuple[str, str]]) -> TitleReport:
    gold = [t for _, t in rows]
    pred = [classify(title).type.value for title, _ in rows]
    base = [baseline(title) for title, _ in rows]
    errors = [(title, g, p) for (title, g), p in zip(rows, pred, strict=True) if g != p]
    return TitleReport(len(rows), macro_f1(gold, pred), accuracy(gold, pred), macro_f1(gold, base),
                       accuracy(gold, base), per_class(gold, pred), errors)
