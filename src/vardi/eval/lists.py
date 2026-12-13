"""List extraction: row precision/recall on roll numbers, name match, count-check pass rate.

Each list in eval/labels/lists/ is a pair with the same stem:

    afcat-2-2025-merit.json  {"pdf": "...pdf" | "sha256": "...", "roll_pattern": "...",
                              "pages": [1, 2]}       # optional: only these pages were labelled
    afcat-2-2025-merit.csv   roll,name,page          # typed by hand from the PDF

``roll_pattern`` is optional (default: the extractor's). With ``pages``, rows the
extractor finds on other pages are ignored, so a long list can be labelled in part.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from vardi.eval.metrics import md_table, pct
from vardi.lists.rows import ROLL_DEFAULT
from vardi.lists.tables import PageTable, extract_tables, read_list


@dataclass(frozen=True)
class GoldRow:
    roll: str
    name: str | None
    page: int | None


@dataclass
class LabelledList:
    name: str
    pages: list[str]
    gold: list[GoldRow]
    roll_pattern: str = ROLL_DEFAULT
    labelled_pages: set[int] | None = None
    tables: list[PageTable] = field(default_factory=list)


def _norm_name(s: str) -> str:
    return " ".join(s.replace(".", " ").split()).upper()


def _norm_roll(s: str) -> str:
    return s.strip().upper()


def load_list_labels(label_dir: Path, *, docs_dir: Path | None = None) -> list[LabelledList]:
    from vardi.docs import store as docstore
    from vardi.docs.text import extract_text

    docs_dir = docs_dir or docstore.DOCS_DIR
    out = []
    for meta_path in sorted(label_dir.glob("*.json")):
        spec = json.loads(meta_path.read_text(encoding="utf-8"))
        rows_path = meta_path.with_suffix(".csv")
        if not rows_path.exists():
            raise ValueError(f"{meta_path.name}: missing {rows_path.name}")
        with rows_path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if "roll" not in (reader.fieldnames or []):
                raise ValueError(f"{rows_path.name}: needs a 'roll' column")
            gold = [GoldRow(_norm_roll(r["roll"]), (r.get("name") or "").strip() or None,
                            int(r["page"]) if (r.get("page") or "").strip() else None)
                    for r in reader if (r.get("roll") or "").strip()]
        if spec.get("pdf"):
            pdf = meta_path.parent / spec["pdf"]
        elif spec.get("sha256"):
            pdf = docs_dir / f"{spec['sha256']}.pdf"
        else:
            raise ValueError(f"{meta_path.name}: give 'pdf' or 'sha256'")
        data = pdf.read_bytes()
        if spec.get("sha256") and hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise ValueError(f"{meta_path.name}: {pdf.name} does not match its sha256")
        pages = spec.get("pages")
        out.append(LabelledList(meta_path.stem, extract_text(data).texts(), gold,
                                spec.get("roll_pattern") or ROLL_DEFAULT, set(pages) if pages else None,
                                extract_tables(data)))
    return out


@dataclass
class ListScore:
    name: str
    gold: int
    predicted: int
    matched: int
    names_checked: int
    names_exact: int
    count_check: str  # "pass" | "fail" | "no total"
    reader: str = "text"  # which reading was kept: "text" lines or "table" cells
    problems: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)

    @property
    def precision(self) -> float | None:
        return self.matched / self.predicted if self.predicted else None

    @property
    def recall(self) -> float | None:
        return self.matched / self.gold if self.gold else None


def score_list(item: LabelledList) -> ListScore:
    res, reader = read_list(item.pages, item.tables, roll_pattern=item.roll_pattern)
    rows = [r for r in res.rows if item.labelled_pages is None or r.page in item.labelled_pages]
    pred = {_norm_roll(r.roll): r for r in rows}
    gold = {g.roll: g for g in item.gold}
    matched = pred.keys() & gold.keys()
    with_name = [k for k in matched if gold[k].name]
    exact = sum(_norm_name(pred[k].name) == _norm_name(gold[k].name) for k in with_name)
    if res.stated_total is None:
        count = "no total"
    else:
        count = "pass" if res.stated_total == len(res.rows) else "fail"
    return ListScore(item.name, len(gold), len(pred), len(matched), len(with_name), exact, count, reader,
                     list(res.problems), sorted(gold.keys() - pred.keys()), sorted(pred.keys() - gold.keys()))


def _rate(scores: list[ListScore]) -> tuple[float | None, float | None]:
    pred = sum(s.predicted for s in scores)
    gold = sum(s.gold for s in scores)
    hit = sum(s.matched for s in scores)
    return (hit / pred if pred else None), (hit / gold if gold else None)


@dataclass
class ListReport:
    lists: list[ListScore]

    def markdown(self) -> str:
        def p(x: float | None) -> str:
            return "–" if x is None else pct(x)

        rows = [[s.name, s.gold, s.predicted, p(s.precision), p(s.recall),
                 f"{s.names_exact}/{s.names_checked}" if s.names_checked else "–", s.count_check, s.reader]
                for s in self.lists]
        table = md_table(["List", "Rows (labelled)", "Rows found", "Precision", "Recall", "Name exact", "Count check",
                          "Reader"], rows)
        prec, rec = _rate(self.lists)
        passed = [s for s in self.lists if s.count_check == "pass"]
        checked = [s for s in self.lists if s.count_check != "no total"]
        pp, pr = _rate(passed)
        names = sum(s.names_checked for s in self.lists)
        exact = sum(s.names_exact for s in self.lists)
        lines = [
            f"### List extraction ({len(self.lists)} lists)", "", table, "",
            f"All lists: row precision {p(prec)}, recall {p(rec)}; names exact {p(exact / names if names else None)}.",
            f"Count check passed on {len(passed)}/{len(checked)} lists that state a total"
            + (f"; on those, precision {p(pp)}, recall {p(pr)}." if passed else "."),
        ]
        for s in self.lists:
            if s.missed or s.extra:
                lines.append(f"- {s.name}: missed {s.missed[:5]}{' …' if len(s.missed) > 5 else ''}, "
                             f"extra {s.extra[:5]}{' …' if len(s.extra) > 5 else ''}")
        return "\n".join(lines)


def evaluate_lists(items: list[LabelledList]) -> ListReport:
    return ListReport([score_list(i) for i in items])
