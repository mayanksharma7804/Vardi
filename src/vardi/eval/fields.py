"""Field extraction: precision@shown, coverage and wrong-shown, vs a naive regex baseline.

One JSON label per PDF in eval/labels/fields/, labelled by hand from the PDF itself:

    {"pdf": "afcat-01-2027.pdf",          # relative to the JSON file, or omit and give
     "sha256": "...",                     # sha256 to use data/docs/<sha256>.pdf
     "split": "test",                     # "dev" (look at it while building) or "test"
     "fields": {"apply_start": "2026-12-01", "apply_end": "2026-12-30",
                "exam_date": null,                      # null = the PDF does not say
                "dob_window": ["2004-01-02", "2008-01-01"],
                "fee": 550}}

A field missing from "fields" was not labelled and is skipped. A field that is null
counts as "absent": showing any value for it is a wrong-shown.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from vardi.eval.metrics import md_table, pct
from vardi.extract.dates import find_dates
from vardi.extract.fields import SHOW_THRESHOLD, WINDOW, extract_fields

FIELDS = ("apply_start", "apply_end", "exam_date", "dob_window", "fee")

Value = date | tuple[date, date] | int | None


@dataclass
class LabelledDoc:
    name: str
    pages: list[str]
    gold: dict[str, Value]  # only labelled fields; None = absent from the PDF
    split: str = "test"


def _parse_gold(fname: str, raw: object) -> Value:
    if raw is None:
        return None
    if fname == "dob_window":
        if not (isinstance(raw, list) and len(raw) == 2):
            raise ValueError("dob_window must be [lower, upper]")
        return date.fromisoformat(raw[0]), date.fromisoformat(raw[1])
    if fname == "fee":
        if not isinstance(raw, int) or isinstance(raw, bool):
            raise ValueError("fee must be an integer (rupees)")
        return raw
    return date.fromisoformat(str(raw))


def load_field_labels(label_dir: Path, *, docs_dir: Path | None = None) -> list[LabelledDoc]:
    from vardi.docs import store as docstore
    from vardi.docs.text import extract_text

    docs_dir = docs_dir or docstore.DOCS_DIR
    out = []
    for path in sorted(label_dir.glob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        unknown = set(spec.get("fields", {})) - set(FIELDS)
        if unknown:
            raise ValueError(f"{path.name}: unknown fields {sorted(unknown)}")
        try:
            gold = {k: _parse_gold(k, v) for k, v in spec["fields"].items()}
        except (ValueError, TypeError) as e:
            raise ValueError(f"{path.name}: {e}") from e
        if spec.get("pdf"):
            pdf = path.parent / spec["pdf"]
        elif spec.get("sha256"):
            pdf = docs_dir / f"{spec['sha256']}.pdf"
        else:
            raise ValueError(f"{path.name}: give 'pdf' or 'sha256'")
        data = pdf.read_bytes()
        if spec.get("sha256") and hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise ValueError(f"{path.name}: {pdf.name} does not match its sha256")
        pages = extract_text(data).texts()
        out.append(LabelledDoc(path.stem, pages, gold, spec.get("split", "test")))
    return out


# What a quick script would do: one keyword, the first date after it, always shown.
_NAIVE_DATE = {"apply_start": re.compile(r"(?i)\b(open|start)"),
               "apply_end": re.compile(r"(?i)last date|clos"),
               "exam_date": re.compile(r"(?i)\bexam")}
_NAIVE_DOB = re.compile(r"(?i)\bborn\b")
_NAIVE_FEE = re.compile(r"(?i)\bfee\b\D{0,40}?(\d[\d,]*)")


def baseline_extract(pages: list[str]) -> dict[str, Value]:
    out: dict[str, Value] = {}
    for text in pages:
        for fname, rx in _NAIVE_DATE.items():
            if fname not in out and (m := rx.search(text)) and (ds := find_dates(text[m.end():m.end() + WINDOW])):
                out[fname] = ds[0].value
        if "dob_window" not in out and (m := _NAIVE_DOB.search(text)):
            ds = find_dates(text[m.end():m.end() + WINDOW])
            if len(ds) >= 2:
                out["dob_window"] = (ds[0].value, ds[1].value)
        if "fee" not in out and (m := _NAIVE_FEE.search(text)):
            out["fee"] = int(m.group(1).replace(",", ""))
    return out


def vardi_extract(pages: list[str], threshold: float = SHOW_THRESHOLD) -> dict[str, Value]:
    shown = extract_fields(pages).shown_fields(threshold)
    return {k: v.value for k, v in shown.items() if k in FIELDS}


def llm_extract(asker, threshold: float = SHOW_THRESHOLD):
    """Rules first, then the verified LLM fallback for what the rules could not show."""
    from vardi.extract.llm_fallback import fill_missing

    def predict(pages: list[str]) -> dict[str, Value]:
        result = extract_fields(pages)
        fill_missing(result, pages, asker, threshold=threshold)
        return {k: v.value for k, v in result.shown_fields(threshold).items() if k in FIELDS}

    return predict


@dataclass
class FieldScore:
    labelled: int = 0  # docs with this field labelled
    present: int = 0  # ... where the PDF states it
    shown: int = 0
    correct: int = 0

    @property
    def wrong(self) -> int:
        return self.shown - self.correct

    @property
    def precision(self) -> float | None:
        return self.correct / self.shown if self.shown else None

    @property
    def coverage(self) -> float | None:
        return self.correct / self.present if self.present else None


def score(docs: list[LabelledDoc], predict) -> tuple[dict[str, FieldScore], list[tuple[str, str, Value, Value]]]:
    scores = {f: FieldScore() for f in FIELDS}
    wrong = []
    for doc in docs:
        pred = predict(doc.pages)
        for fname, gold in doc.gold.items():
            s = scores[fname]
            s.labelled += 1
            s.present += gold is not None
            if fname in pred:
                s.shown += 1
                if pred[fname] == gold:
                    s.correct += 1
                else:
                    wrong.append((doc.name, fname, gold, pred[fname]))
    return scores, wrong


@dataclass
class FieldReport:
    n: int
    vardi: dict[str, FieldScore]
    baseline: dict[str, FieldScore]
    wrong: list[tuple[str, str, Value, Value]] = field(default_factory=list)
    llm: dict[str, FieldScore] | None = None  # rules + verified LLM fallback, when a model was given

    def markdown(self) -> str:
        def p(x: float | None) -> str:
            return "–" if x is None else pct(x)

        rows = []
        for f in FIELDS:
            v, b = self.vardi[f], self.baseline[f]
            if not v.labelled:
                continue
            rows.append([f, v.labelled, v.present, p(v.precision), p(v.coverage), v.wrong,
                         p(b.precision), p(b.coverage), b.wrong])
        tv = sum(s.wrong for s in self.vardi.values())
        tb = sum(s.wrong for s in self.baseline.values())
        table = md_table(["Field", "Labelled", "In PDF", "Vardi precision@shown", "Vardi coverage",
                          "Vardi wrong shown", "Baseline precision", "Baseline coverage", "Baseline wrong"], rows)
        out = f"### Field extraction ({self.n} PDFs)\n\n{table}\n\nWrong values shown: Vardi {tv}, baseline {tb}."
        if self.llm is not None:
            lrows = [[f, p(self.vardi[f].coverage), p(self.llm[f].coverage), p(self.llm[f].precision),
                      self.llm[f].wrong] for f in FIELDS if self.vardi[f].labelled]
            tl = sum(s.wrong for s in self.llm.values())
            out += ("\n\nWith the LLM fallback (answers kept only when the quote is in the PDF and the "
                    "rules read the same value from it):\n\n"
                    + md_table(["Field", "Rules coverage", "Rules + LLM coverage", "Rules + LLM precision",
                                "Rules + LLM wrong"], lrows)
                    + f"\n\nWrong values shown with the fallback: {tl}.")
        if self.wrong:
            out += "\n\nVardi's wrong values:\n" + "\n".join(
                f"- {name}: {fname} labelled {gold}, shown {got}" for name, fname, gold, got in self.wrong)
        return out


def evaluate_fields(docs: list[LabelledDoc], *, split: str | None = None, asker=None) -> FieldReport:
    """``asker``: an optional ``FieldAsker`` (LLM client) to compare rules with rules + fallback."""
    docs = [d for d in docs if split is None or d.split == split]
    vardi, wrong = score(docs, vardi_extract)
    base, _ = score(docs, baseline_extract)
    llm = score(docs, llm_extract(asker))[0] if asker is not None else None
    return FieldReport(len(docs), vardi, base, wrong, llm)
