"""Attempts calculator: how many more cycles of each entry can this person apply for?

Inputs are *cycle DOB windows*, not age rules: every official notification states
"born not earlier than X and not later than Y" for its own cycle, and the age reference
date differs between cycles, so a hard-coded "20–24 years" would be wrong at the edges.

- Known cycles come from extracted facts (with evidence).
- Future cycles are projected from the last known cycles and marked ``projected``
  (shown as "estimate"); a real notification always replaces the projection.
- Flying attempts are counted separately across all flying-capable entries, and a
  failed CPSS makes them zero (coaching sources say CPSS is once in a lifetime —
  to be confirmed from an official source).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum


class CpssStatus(StrEnum):
    NOT_TAKEN = "not_taken"
    CLEARED = "cleared"
    FAILED = "failed"


@dataclass(frozen=True)
class Cycle:
    entry: str           # e.g. "afcat-flying"
    label: str           # e.g. "AFCAT 01/2027"
    dob_min: date        # born not earlier than
    dob_max: date        # born not later than
    course_start: date
    apply_end: date | None = None
    flying: bool = False
    projected: bool = False
    apply_start: date | None = None


@dataclass(frozen=True)
class EntryRule:
    """Non-age conditions for an entry (filled from the cited catalogue)."""

    entry: str
    name: str
    flying: bool = False
    genders: frozenset[str] = frozenset({"male", "female"})
    unmarried_only: bool = False
    # qualification the person must hold by course start, e.g. "12th_pcm", "graduate", "btech"
    qualification: str | None = None
    final_year_allowed: bool = True
    lesser_known: bool = False
    pitch: str = ""  # one line shown in "Have you heard of these?"


@dataclass(frozen=True)
class Profile:
    dob: date
    gender: str
    married: bool = False
    qualifications: frozenset[str] = frozenset()
    # qualifications in progress -> expected completion date
    expected: dict[str, date] = field(default_factory=dict)
    cpss: CpssStatus = CpssStatus.NOT_TAKEN


@dataclass(frozen=True)
class Attempt:
    cycle: Cycle
    note: str = ""


@dataclass
class EntryAttempts:
    rule: EntryRule
    attempts: list[Attempt]
    blocked: str | None = None  # why the entry is closed for this person, if it is

    @property
    def count(self) -> int:
        return len(self.attempts)

    @property
    def last(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def project_cycles(known: list[Cycle], until: date, *, label_fmt=None) -> list[Cycle]:
    """Extend ``known`` cycles of one entry up to ``until``, keeping the learned period.

    The period (6 or 12 months) is the gap between the last two known course starts.
    With a single known cycle a 12-month period is assumed.
    """
    if not known:
        return []
    known = sorted(known, key=lambda c: c.course_start)
    period = _months_between(known[-2].course_start, known[-1].course_start) if len(known) > 1 else 12
    if period <= 0:
        period = 12
    out = list(known)
    last = known[-1]
    n = 1
    while True:
        shift = period * n
        nxt = replace(
            last,
            dob_min=_add_months(last.dob_min, shift),
            dob_max=_add_months(last.dob_max, shift),
            course_start=_add_months(last.course_start, shift),
            apply_end=_add_months(last.apply_end, shift) if last.apply_end else None,
            apply_start=_add_months(last.apply_start, shift) if last.apply_start else None,
            projected=True,
            label=label_fmt(last, n) if label_fmt else f"{last.label} +{shift}m",
        )
        if nxt.course_start > until:
            break
        out.append(nxt)
        n += 1
    return out


def _qualified_by(rule: EntryRule, p: Profile, cycle: Cycle) -> tuple[bool, str]:
    q = rule.qualification
    if q is None or q in p.qualifications:
        return True, ""
    if q in p.expected:
        done = p.expected[q]
        if done <= cycle.course_start and rule.final_year_allowed:
            return True, f"needs {q} completed by {cycle.course_start:%d %b %Y}"
        return False, ""
    return False, ""


def attempts_for_entry(rule: EntryRule, cycles: list[Cycle], p: Profile, today: date) -> EntryAttempts:
    if p.gender not in rule.genders:
        return EntryAttempts(rule, [], blocked="not open to your gender")
    if rule.unmarried_only and p.married:
        return EntryAttempts(rule, [], blocked="unmarried candidates only")
    if rule.flying and p.cpss == CpssStatus.FAILED:
        return EntryAttempts(rule, [], blocked="CPSS not cleared (flying branch closed)")
    out: list[Attempt] = []
    for c in sorted(cycles, key=lambda c: c.course_start):
        if c.entry != rule.entry:
            continue
        if c.apply_end is not None and c.apply_end < today:
            continue  # application already closed
        if c.apply_end is None and c.course_start <= today:
            continue
        if not (c.dob_min <= p.dob <= c.dob_max):
            continue
        ok, note = _qualified_by(rule, p, c)
        if not ok:
            continue
        if c.projected:
            note = (note + "; " if note else "") + "estimate"
        out.append(Attempt(c, note))
    return EntryAttempts(rule, out)


@dataclass
class AttemptsReport:
    entries: list[EntryAttempts]
    flying: list[Attempt]
    cpss_note: str | None

    @property
    def flying_count(self) -> int:
        return len(self.flying)


def attempts_report(rules: list[EntryRule], cycles: list[Cycle], p: Profile, today: date) -> AttemptsReport:
    entries = [attempts_for_entry(r, cycles, p, today) for r in rules]
    flying = sorted(
        (a for e in entries if e.rule.flying for a in e.attempts),
        key=lambda a: a.cycle.course_start,
    )
    note = None
    if any(r.flying for r in rules):
        note = {
            CpssStatus.FAILED: "CPSS not cleared: flying attempts are 0. Ground and technical branches are still shown.",
            CpssStatus.CLEARED: "CPSS cleared: flying attempts are limited only by age and qualification.",
            CpssStatus.NOT_TAKEN: "CPSS is reported to be a once-in-a-lifetime test; confirm from an official source.",
        }[p.cpss]
    return AttemptsReport(entries, flying, note)
