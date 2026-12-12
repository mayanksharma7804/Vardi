"""Keep the hand-made catalogue honest against what notifications actually say.

* Mismatch: a catalogue cycle (linked by ``exam_key``) disagrees with the current fact
  extracted from the official notification, e.g. the DOB window or last date changed.
* Unlisted: a family the catalogue tracks has a newly notified cycle that is not in
  ``config/entries.yaml`` yet, so eligibility and attempts still use an estimate.

Both go to the admin chat; nothing is changed automatically.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.catalog.entries import CatalogueFile, CycleSpec
from vardi.db.models import Fact, utcnow
from vardi.exams.facts import current_facts

DATE_FIELDS = ("apply_start", "apply_end")
UNLISTED_FOR = timedelta(days=14)  # remind about a missing cycle for two weeks, then stop


def _d(d: date) -> str:
    return f"{d:%d %b %Y}"


@dataclass(frozen=True)
class Mismatch:
    exam_key: str
    field: str
    catalogue: str
    notice: str
    cycles: tuple[str, ...]

    def render(self) -> str:
        return (f"{self.exam_key} {self.field}: catalogue {self.catalogue}, notice {self.notice} "
                f"({', '.join(self.cycles)})")


def _by_key(cat: CatalogueFile) -> dict[str, list[CycleSpec]]:
    out: dict[str, list[CycleSpec]] = defaultdict(list)
    for c in cat.cycles:
        if c.exam_key:
            out[c.exam_key].append(c)
    return out


def find_mismatches(session: Session, cat: CatalogueFile) -> list[Mismatch]:
    out = []
    for exam_key, cycles in sorted(_by_key(cat).items()):
        facts = current_facts(session, exam_key)
        labels = tuple(c.label for c in cycles)
        if (f := facts.get("dob_window")) is not None:
            lo, hi = (date.fromisoformat(x) for x in json.loads(f.value))
            # One notice can cover several entries (flying / ground duty): it is a
            # mismatch only if no catalogue cycle has the extracted window.
            if all((c.dob_min, c.dob_max) != (lo, hi) for c in cycles):
                cat_windows = "; ".join(sorted({f"{_d(c.dob_min)} – {_d(c.dob_max)}" for c in cycles}))
                out.append(Mismatch(exam_key, "dob_window", cat_windows, f"{_d(lo)} – {_d(hi)}", labels))
        for field in DATE_FIELDS:
            if (f := facts.get(field)) is None:
                continue
            notice = date.fromisoformat(json.loads(f.value))
            listed = {getattr(c, field) for c in cycles} - {None}
            if listed and notice not in listed:
                out.append(Mismatch(exam_key, field, ", ".join(_d(x) for x in sorted(listed)), _d(notice), labels))
    return out


def _family(exam_key: str) -> str:
    """``afcat-2027-1`` → ``afcat``; ``cds-2027-2`` → ``cds``; ``tgc-145`` → ``tgc``."""
    parts = exam_key.split("-")
    while len(parts) > 1 and parts[-1].isdigit():
        parts.pop()
    return "-".join(parts)


def unlisted_cycles(session: Session, cat: CatalogueFile, *, since: datetime | None = None) -> list[str]:
    """Exam keys with dates or DOB windows extracted since ``since``, in a family the
    catalogue tracks, that no catalogue cycle points at yet."""
    listed = _by_key(cat)
    families = {_family(k) for k in listed}
    if not families:
        return []
    q = select(Fact.exam_key).where(Fact.superseded_by.is_(None), Fact.field.in_(("dob_window", "apply_end")))
    if since is not None:
        q = q.where(Fact.valid_from >= since)
    keys = session.scalars(q.distinct()).all()
    return sorted(k for k in keys if k not in listed and _family(k) in families)


def render_catalogue_check(session: Session, cat: CatalogueFile, now: datetime | None = None) -> list[str]:
    lines = [f"📚 Catalogue differs from a notice: {m.render()}" for m in find_mismatches(session, cat)]
    lines += [f"📚 {k} is notified but not in config/entries.yaml (still an estimate)"
              for k in unlisted_cycles(session, cat, since=(now or utcnow()) - UNLISTED_FOR)]
    return lines
