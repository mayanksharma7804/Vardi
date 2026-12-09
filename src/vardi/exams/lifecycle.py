"""Lifecycle of one exam cycle for `/status`: which stages are done, expected or never public.

A stage is *done* when an item of that type is linked to the cycle. Otherwise it is
*expected* around the date given by the median notification→stage gap of past cycles
of the same family (needs at least two past cycles), *not public* when the family
config says the stage is never published, or *pending* when there is no basis to guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from statistics import median

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.classify.rules import DocType
from vardi.config import CONFIG_DIR
from vardi.db.models import Item

STAGES: tuple[DocType, ...] = (
    DocType.NOTIFICATION,
    DocType.ADMIT_CARD,
    DocType.WRITTEN_RESULT,
    DocType.SSB_CALLUP,
    DocType.FINAL_RESULT,
    DocType.MARKS,
    DocType.FINAL_SELECTION,
)
LABELS = {
    DocType.NOTIFICATION: "Notification",
    DocType.ADMIT_CARD: "Admit card",
    DocType.WRITTEN_RESULT: "Written result",
    DocType.SSB_CALLUP: "SSB call-up",
    DocType.FINAL_RESULT: "Merit list / final result",
    DocType.MARKS: "Marks of recommended candidates",
    DocType.FINAL_SELECTION: "Final selection / joining list",
}
MIN_PAST_CYCLES = 2


@dataclass(frozen=True)
class FamilyLifecycle:
    id: str
    stages: tuple[DocType, ...] = STAGES
    not_public: frozenset[DocType] = frozenset()
    not_public_note: str = "Not published publicly."


@dataclass(frozen=True)
class StageStatus:
    stage: DocType
    status: str  # done | expected | not_public | pending
    on: date | None = None
    title: str | None = None
    url: str | None = None
    note: str = ""


@dataclass(frozen=True)
class Timeline:
    exam_key: str
    family: str
    stages: list[StageStatus]

    def render(self) -> str:
        icon = {"done": "✅", "expected": "⏳", "not_public": "🔒", "pending": "·"}
        lines = [f"📌 {self.exam_key}"]
        for s in self.stages:
            line = f"{icon[s.status]} {LABELS[s.stage]}"
            if s.on:
                line += f" — {'~' if s.status == 'expected' else ''}{s.on:%d %b %Y}"
            if s.note:
                line += f" ({s.note})"
            lines.append(line)
        lines.append("⚠️ Expected dates are estimates from past cycles, not official dates.")
        return "\n".join(lines)


@cache
def load_lifecycles(path: Path | None = None) -> dict[str, FamilyLifecycle]:
    data = yaml.safe_load((path or CONFIG_DIR / "exams.yaml").read_text(encoding="utf-8"))
    out = {}
    for f in data["families"]:
        kw = {}
        if "stages" in f:
            kw["stages"] = tuple(DocType(s) for s in f["stages"])
        if "not_public" in f:
            kw["not_public"] = frozenset(DocType(s) for s in f["not_public"])
        if "not_public_note" in f:
            kw["not_public_note"] = f["not_public_note"]
        out[f["id"]] = FamilyLifecycle(f["id"], **kw)
    return out


def family_of(exam_key: str, families: dict[str, FamilyLifecycle]) -> FamilyLifecycle:
    matches = [fid for fid in families if exam_key == fid or exam_key.startswith(fid + "-")]
    if not matches:
        return FamilyLifecycle(exam_key.rsplit("-", 1)[0] if "-" in exam_key else exam_key)
    return families[max(matches, key=len)]


def _first_by_stage(items: list[Item]) -> dict[DocType, Item]:
    out: dict[DocType, Item] = {}
    for it in sorted(items, key=lambda i: i.first_seen_at):
        try:
            t = DocType(it.type)
        except ValueError:
            continue
        out.setdefault(t, it)
    return out


def _median_gaps(
    session: Session, fam: FamilyLifecycle, exclude_key: str, families: dict[str, FamilyLifecycle]
) -> dict[DocType, tuple[timedelta, int]]:
    rows = session.scalars(
        select(Item).where(Item.exam_key.like(f"{fam.id}-%"), Item.exam_key != exclude_key)
    ).all()
    by_key: dict[str, list[Item]] = {}
    for it in rows:
        # skip keys of a longer family id that shares this prefix
        if family_of(it.exam_key, families).id == fam.id:
            by_key.setdefault(it.exam_key, []).append(it)
    gaps: dict[DocType, list[float]] = {}
    for items in by_key.values():
        firsts = _first_by_stage(items)
        start = firsts.get(DocType.NOTIFICATION)
        if start is None:
            continue
        for stage, it in firsts.items():
            if stage != DocType.NOTIFICATION:
                gaps.setdefault(stage, []).append((it.first_seen_at - start.first_seen_at).total_seconds())
    return {
        stage: (timedelta(seconds=median(v)), len(v))
        for stage, v in gaps.items() if len(v) >= MIN_PAST_CYCLES
    }


def timeline(session: Session, exam_key: str, families: dict[str, FamilyLifecycle] | None = None) -> Timeline:
    families = families if families is not None else load_lifecycles()
    fam = family_of(exam_key, families)
    items = list(session.scalars(select(Item).where(Item.exam_key == exam_key)))
    done = _first_by_stage(items)
    gaps = _median_gaps(session, fam, exam_key, families)
    notified = done.get(DocType.NOTIFICATION)

    stages = []
    for stage in fam.stages:
        if stage in done:
            it = done[stage]
            note = "first seen by Vardi" if it.is_baseline else ""
            stages.append(StageStatus(stage, "done", it.first_seen_at.date(), it.title_raw, it.url, note))
        elif stage in fam.not_public:
            stages.append(StageStatus(stage, "not_public", note=fam.not_public_note))
        elif notified is not None and stage in gaps:
            gap, n = gaps[stage]
            on = (notified.first_seen_at + gap).date()
            stages.append(StageStatus(stage, "expected", on, note=f"median of {n} past cycles"))
        else:
            stages.append(StageStatus(stage, "pending"))
    return Timeline(exam_key, fam.id, stages)
