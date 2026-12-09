"""Store extracted fields as versioned facts and report what changed."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.db.models import Fact, utcnow
from vardi.extract.fields import Extraction, ExtractionResult

FIELD_LABELS = {
    "apply_start": "Applications open",
    "apply_end": "Last date",
    "exam_date": "Exam date",
    "dob_window": "DOB window",
    "fee": "Fee",
}


def _encode(v) -> str:
    if isinstance(v, date):
        return json.dumps(v.isoformat())
    if isinstance(v, tuple):
        return json.dumps([x.isoformat() if isinstance(x, date) else x for x in v])
    return json.dumps(v)


def _human(field: str, raw: str) -> str:
    v = json.loads(raw)
    def fmt(s):
        return date.fromisoformat(s).strftime("%d %b %Y") if isinstance(s, str) and len(s) == 10 else str(s)
    if isinstance(v, list):
        return " – ".join(fmt(x) for x in v)
    if field == "fee":
        return f"₹{v}"
    return fmt(v)


@dataclass(frozen=True)
class Change:
    field: str
    old: str | None  # human readable; None = first time we know this field
    new: str
    page: int | None
    snippet: str | None

    @property
    def label(self) -> str:
        return FIELD_LABELS.get(self.field, self.field)


def current_facts(session: Session, exam_key: str) -> dict[str, Fact]:
    rows = session.scalars(select(Fact).where(Fact.exam_key == exam_key, Fact.superseded_by.is_(None)))
    return {f.field: f for f in rows}


def record_facts(session: Session, exam_key: str, result: ExtractionResult, *,
                 document_sha256: str | None = None, item_id: int | None = None) -> list[Change]:
    """Store the shown (confident) fields. Returns the changes against current facts."""
    current = current_facts(session, exam_key)
    changes: list[Change] = []
    now = utcnow()
    for name, ext in result.shown_fields().items():
        enc = _encode(ext.value)
        old = current.get(name)
        if old is not None and old.value == enc:
            continue
        new = _new_fact(exam_key, ext, enc, document_sha256, item_id, now)
        session.add(new)
        session.flush()
        if old is not None:
            old.superseded_by = new.id
        changes.append(Change(name, _human(name, old.value) if old else None,
                              _human(name, enc), ext.page, ext.snippet))
    session.flush()
    return changes


def _new_fact(exam_key: str, ext: Extraction, enc: str, sha: str | None, item_id: int | None, now) -> Fact:
    return Fact(exam_key=exam_key, field=ext.field, value=enc, page=ext.page, snippet=ext.snippet,
                confidence=ext.confidence, method=ext.method, document_sha256=sha, item_id=item_id,
                valid_from=now)


def history(session: Session, exam_key: str, field: str) -> list[str]:
    rows = session.scalars(select(Fact).where(Fact.exam_key == exam_key, Fact.field == field)
                           .order_by(Fact.id))
    return [_human(field, f.value) for f in rows]
