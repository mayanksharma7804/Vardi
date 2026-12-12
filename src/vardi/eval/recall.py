"""Recall cross-check against Employment News (plan §10 "Recall (sample)").

Employment News is watched but never alerted on. Every notice it lists for an exam
Vardi tracks is a sample of "things Vardi should have caught": it counts as found when
an item from an official source names the same exam cycle (via the linker) or shares
most of its title words, seen within the window around it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.check.match import words
from vardi.db.models import Item, utcnow
from vardi.eval.latency import median
from vardi.eval.metrics import pct
from vardi.exams.linker import link

REFERENCE_SOURCE = "employment-news"
WINDOW = timedelta(days=45)
MIN_SHARE = 0.6


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


@dataclass(frozen=True)
class RecallRow:
    title: str
    key: str
    seen_at: datetime
    found_item: int | None
    lead_days: float | None  # how many days before Employment News Vardi had it


def recall_rows(session: Session, *, since: datetime | None = None) -> list[RecallRow]:
    q = select(Item).where(Item.source_id == REFERENCE_SOURCE, Item.is_baseline.is_(False))
    if since is not None:
        q = q.where(Item.first_seen_at >= since)
    refs = session.scalars(q.order_by(Item.first_seen_at)).all()
    if not refs:
        return []
    official = session.scalars(select(Item).where(Item.source_id != REFERENCE_SOURCE)).all()
    keyed = [(o, link(o.title_norm), words(o.title_norm)) for o in official]
    rows = []
    for ref in refs:
        lk = link(ref.title_norm)
        if lk is None:
            continue  # not an exam Vardi tracks
        ref_words, ref_seen = words(ref.title_norm), _utc(ref.first_seen_at)
        best = None
        for o, olk, owords in keyed:
            if abs(_utc(o.first_seen_at) - ref_seen) > WINDOW:
                continue
            same_cycle = lk.cycle is not None and olk is not None and olk.key == lk.key
            overlap = len(ref_words & owords) / len(ref_words) if ref_words else 0.0
            matches = same_cycle or overlap >= MIN_SHARE
            if matches and (best is None or o.first_seen_at < best.first_seen_at):
                best = o  # the earliest official sighting
        lead = (ref_seen - _utc(best.first_seen_at)).total_seconds() / 86400 if best else None
        rows.append(RecallRow(ref.title_raw, lk.key, ref_seen, best.id if best else None, lead))
    return rows


def render_recall(rows: list[RecallRow], days: int | None = None) -> str:
    period = f"last {days} days" if days else "all time"
    head = f"### Recall against Employment News ({period})"
    if not rows:
        return f"{head}\n\nNo Employment News notices for tracked exams yet."
    found = [r for r in rows if r.found_item is not None]
    leads = [r.lead_days for r in found if r.lead_days is not None]
    lines = [head, "",
             f"Tracked-exam notices in Employment News: {len(rows)}; also found by Vardi: {len(found)} "
             f"({pct(len(found) / len(rows))})."]
    if leads:
        lines.append(f"Median: Vardi had it {median(leads):.1f} days before Employment News listed it.")
    missed = [r for r in rows if r.found_item is None]
    if missed:
        lines += ["", "Missed (check whether a source is missing or a parser broke):"]
        lines += [f"- {r.seen_at:%d %b %Y} {r.key}: {r.title[:100]}" for r in missed[:20]]
    return "\n".join(lines)


def since_days(days: int | None, now: datetime | None = None) -> datetime | None:
    return (now or utcnow()) - timedelta(days=days) if days else None
