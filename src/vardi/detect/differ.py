"""Compare freshly parsed items with what we already know.

- The first successful crawl of a source is a **baseline**: every item is stored with
  ``is_baseline=True`` and nothing is reported as new (no day-one spam).
- Later, an item is new only if its key was never seen for that source. An item that
  disappears and comes back is *not* new.
- A sudden drop in item count marks the parse as suspicious (layout change?).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.classify.rules import classify
from vardi.db.models import Item, SourceState, utcnow
from vardi.detect.normalize import ParsedItem

DROP_RATIO_ALERT = 0.5


@dataclass
class DiffResult:
    new_items: list[Item]
    seen_count: int
    baseline: bool
    suspicious: str | None = None


def get_state(session: Session, source_id: str) -> SourceState:
    state = session.get(SourceState, source_id)
    if state is None:
        state = SourceState(id=source_id)
        session.add(state)
        session.flush()
    return state


def apply_diff(session: Session, source_id: str, parsed: list[ParsedItem],
               now: datetime | None = None) -> DiffResult:
    now = now or utcnow()
    state = get_state(session, source_id)
    baseline = not state.baseline_done

    suspicious = None
    if not parsed:
        suspicious = "parser returned 0 items"
    elif state.last_item_count and len(parsed) < state.last_item_count * DROP_RATIO_ALERT:
        suspicious = f"item count dropped from {state.last_item_count} to {len(parsed)}"

    keys = [p.key for p in parsed]
    existing = {
        it.key: it
        for it in session.scalars(
            select(Item).where(Item.source_id == source_id, Item.key.in_(keys))
        )
    } if keys else {}

    new_items: list[Item] = []
    for p in parsed:
        if (it := existing.get(p.key)) is not None:
            it.last_seen_at = now
            continue
        c = classify(p.title)
        item = Item(
            source_id=source_id, key=p.key, url=p.url, title_raw=p.title,
            title_norm=p.title_norm, page_date=p.date_text, first_seen_at=now,
            last_seen_at=now, type=c.type.value, type_conf=c.confidence, is_baseline=baseline,
        )
        session.add(item)
        existing[p.key] = item
        if not baseline:
            new_items.append(item)

    if parsed:
        state.baseline_done = True
        state.last_item_count = len(parsed)
    state.status = "degraded" if suspicious else "ok"
    session.flush()
    return DiffResult(new_items=new_items, seen_count=len(parsed), baseline=baseline,
                      suspicious=suspicious)
