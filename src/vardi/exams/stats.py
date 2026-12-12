"""Aggregate statistics from stored lists: selection funnel and cut-off marks.

Only counts and marks are reported, never names. Numbers come from Vardi's reading of
the official PDFs, so partial lists are flagged and the cut-off uses only rows whose
printed total equals the sum of the parts printed before it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vardi.classify.rules import DocType
from vardi.db.models import ListRow, ResultList
from vardi.exams.lifecycle import family_of, load_lifecycles

FUNNEL_STAGES = (
    (DocType.WRITTEN_RESULT, "written"),
    (DocType.SSB_CALLUP, "SSB call-up"),
    (DocType.FINAL_RESULT, "merit list"),
    (DocType.FINAL_SELECTION, "joining list"),
)
MIN_CHECKED_ROWS = 5


@dataclass(frozen=True)
class FunnelStage:
    label: str
    count: int
    exact: bool  # False if any list of this stage failed a validator


@dataclass(frozen=True)
class Cutoff:
    exam_key: str
    lowest_total: float
    median_total: float
    checked_rows: int
    all_rows: int


def funnel(session: Session, exam_key: str) -> list[FunnelStage]:
    out = []
    for kind, label in FUNNEL_STAGES:
        lists = session.scalars(select(ResultList).where(ResultList.exam_key == exam_key,
                                                         ResultList.kind == kind)).all()
        if not lists:
            continue
        ids = [rl.id for rl in lists]
        n = session.scalar(select(func.count(func.distinct(ListRow.roll))).where(ListRow.list_id.in_(ids)))
        out.append(FunnelStage(label, n or 0, all(rl.status == "ok" for rl in lists)))
    return out


def render_funnel(stages: list[FunnelStage]) -> str | None:
    if not stages:
        return None
    parts = [f"{s.label} {'' if s.exact else '≈'}{s.count:,}" for s in stages]
    text = "👥 Funnel: " + " → ".join(parts)
    if not all(s.exact for s in stages):
        text += " (≈ = list only partly read)"
    return text


def _checked_total(numbers: list[float]) -> float | None:
    """The row's last number if it equals the sum of the numbers before it (e.g. written + SSB)."""
    if len(numbers) < 3:
        return None
    *parts, total = numbers
    for k in range(2, len(parts) + 1):  # the parts are the k numbers right before the total
        if abs(sum(parts[-k:]) - total) < 0.51:
            return total
    return None


def cutoff(session: Session, exam_key: str) -> Cutoff | None:
    """Lowest and median total marks among recommended candidates (marks lists)."""
    ids = list(session.scalars(select(ResultList.id).where(ResultList.exam_key == exam_key,
                                                           ResultList.kind == DocType.MARKS)))
    if not ids:
        return None
    rows = session.scalars(select(ListRow.numbers).where(ListRow.list_id.in_(ids))).all()
    totals = [t for t in (_checked_total(json.loads(r)) for r in rows) if t is not None]
    if len(totals) < MIN_CHECKED_ROWS:
        return None
    return Cutoff(exam_key, min(totals), median(totals), len(totals), len(rows))


def cutoff_history(session: Session, family: str) -> list[Cutoff]:
    keys = session.scalars(select(ResultList.exam_key).distinct()
                           .where(ResultList.kind == DocType.MARKS, ResultList.exam_key.like(f"{family}-%")))
    lifecycles = load_lifecycles()
    out = [c for k in sorted(keys) if family_of(k, lifecycles).id == family and (c := cutoff(session, k))]
    return out


def render_cutoffs(family: str, history: list[Cutoff]) -> str:
    if not history:
        return (f"No marks lists for {family} have been read yet. "
                "Cut-offs appear once a 'marks of recommended candidates' PDF is published.")
    lines = [f"📉 Total marks of recommended candidates · {family}"]
    for c in history:
        lines.append(f"• {c.exam_key}: lowest {c.lowest_total:g}, median {c.median_total:g} "
                     f"({c.checked_rows} of {c.all_rows} rows checked)")
    lines.append("From Vardi's reading of the official marks PDFs; all categories together. "
                 "Not an official cut-off.")
    return "\n".join(lines)
