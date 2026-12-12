"""Next deadlines from current (latest-version) facts: what `/upcoming` shows."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.db.models import Fact
from vardi.exams.lifecycle import family_of, load_lifecycles

UPCOMING_FIELDS = {"apply_end": "last date", "exam_date": "exam"}
MAX_ROWS = 15


@dataclass(frozen=True)
class Deadline:
    on: date
    exam_key: str
    what: str
    page: int | None


def upcoming(session: Session, today: date, families: set[str] | None = None) -> list[Deadline]:
    """Future last dates and exam dates, soonest first; ``families`` limits to those exams."""
    lifecycles = load_lifecycles()
    out = []
    for f in session.scalars(select(Fact).where(Fact.superseded_by.is_(None), Fact.field.in_(UPCOMING_FIELDS))):
        try:
            on = date.fromisoformat(json.loads(f.value))
        except (TypeError, ValueError):
            continue
        if on < today:
            continue
        if families is not None and family_of(f.exam_key, lifecycles).id not in families:
            continue
        out.append(Deadline(on, f.exam_key, UPCOMING_FIELDS[f.field], f.page))
    return sorted(out, key=lambda d: (d.on, d.exam_key, d.what))


def render_upcoming(rows: list[Deadline], today: date, *, followed: bool) -> str:
    scope = "exams you follow" if followed else "all exams (follow some with /subscribe to narrow this)"
    if not rows:
        return f"No upcoming dates known for {scope}. Vardi only lists dates read from official PDFs."
    lines = [f"📅 Coming up, {scope}"]
    for d in rows[:MAX_ROWS]:
        days = (d.on - today).days
        when = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
        lines.append(f"• {d.on:%d %b %Y} ({when}): {d.exam_key} {d.what}" + (f" [p.{d.page}]" if d.page else ""))
    if len(rows) > MAX_ROWS:
        lines.append(f"• …and {len(rows) - MAX_ROWS} more")
    lines.append("⚠️ Vardi is unofficial. Always verify with the official PDF.")
    return "\n".join(lines)
