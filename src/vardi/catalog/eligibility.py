"""Eligibility finder: every entry this person can apply for, grouped by when.

Buckets:
1. apply_now  — an announced cycle is open today and the person fits it.
2. upcoming   — first fitting cycle has not opened yet, within the next 12 months.
3. future     — first fitting cycle is more than 12 months away (e.g. after graduation).

Entries the person can never take (gender, marital status, CPSS, age passed) are
listed with the reason, so the answer explains itself. Results are indicative only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from vardi.catalog.attempts import Cycle, EntryAttempts, EntryRule, Profile, attempts_for_entry

UPCOMING_WINDOW = timedelta(days=365)


@dataclass
class EligibilityResult:
    apply_now: list[EntryAttempts] = field(default_factory=list)
    upcoming: list[EntryAttempts] = field(default_factory=list)
    future: list[EntryAttempts] = field(default_factory=list)
    not_eligible: list[tuple[EntryRule, str]] = field(default_factory=list)

    @property
    def discover(self) -> list[EntryAttempts]:
        """Lesser-known entries the person qualifies for ("Have you heard of these?")."""
        return [e for e in self.apply_now + self.upcoming + self.future if e.rule.lesser_known]


def _is_open(c: Cycle, today: date) -> bool:
    if c.projected or c.apply_end is None or c.apply_end < today:
        return False
    return c.apply_start is None or c.apply_start <= today


def find_eligible(rules: list[EntryRule], cycles: list[Cycle], p: Profile, today: date) -> EligibilityResult:
    res = EligibilityResult()
    for rule in rules:
        ea = attempts_for_entry(rule, cycles, p, today)
        if ea.blocked:
            res.not_eligible.append((rule, ea.blocked))
            continue
        if not ea.attempts:
            res.not_eligible.append((rule, "no upcoming cycle fits your age or qualification"))
            continue
        first = ea.attempts[0].cycle
        # Compare on the application side: courses start long after applications close.
        apply_by = first.apply_end or first.course_start
        if _is_open(first, today):
            res.apply_now.append(ea)
        elif apply_by - today <= UPCOMING_WINDOW:
            res.upcoming.append(ea)
        else:
            res.future.append(ea)
    res.apply_now.sort(key=lambda e: e.attempts[0].cycle.apply_end or date.max)
    res.upcoming.sort(key=lambda e: e.attempts[0].cycle.apply_end or e.attempts[0].cycle.course_start)
    res.future.sort(key=lambda e: e.attempts[0].cycle.course_start)
    return res
