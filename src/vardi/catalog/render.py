"""Plain-text rendering of eligibility and attempts results (bot replies)."""

from __future__ import annotations

from vardi.catalog.attempts import Attempt, AttemptsReport
from vardi.catalog.eligibility import EligibilityResult

FOOTER = "⚠️ Indicative only. Always check the official notification."
MAX_NOT_ELIGIBLE = 8


def _when(a: Attempt) -> str:
    c = a.cycle
    s = f"{c.label} (course {c.course_start:%b %Y})"
    return s + (" — estimate" if c.projected else "")


def render_eligibility(res: EligibilityResult) -> str:
    lines = ["🎯 Entries you look eligible for"]
    if res.apply_now:
        lines.append("\n🟢 Apply now")
        for e in res.apply_now:
            c = e.attempts[0].cycle
            lines.append(f"• {e.rule.name}: {c.label}, last date {c.apply_end:%d %b %Y}")
    if res.upcoming:
        lines.append("\n⏳ Next cycle within a year")
        lines += [f"• {e.rule.name}: {_when(e.attempts[0])}" for e in res.upcoming]
    if res.future:
        lines.append("\n🔭 Later")
        lines += [f"• {e.rule.name}: from {_when(e.attempts[0])}" for e in res.future]
    if not (res.apply_now or res.upcoming or res.future):
        lines.append("\nNo entry in Vardi's catalogue fits your profile right now.")
    if res.discover:
        lines.append("\n💡 Have you heard of these?")
        lines += [f"• {e.rule.name}: {e.rule.pitch}" if e.rule.pitch else f"• {e.rule.name}"
                  for e in res.discover]
    if res.not_eligible:
        shown = res.not_eligible[:MAX_NOT_ELIGIBLE]
        lines.append("\n❌ Not eligible")
        lines += [f"• {rule.name}: {why}" for rule, why in shown]
        if len(res.not_eligible) > len(shown):
            lines.append(f"• …and {len(res.not_eligible) - len(shown)} more")
    lines.append("\n" + FOOTER)
    return "\n".join(lines)


def render_attempts(rep: AttemptsReport) -> str:
    lines = ["🧮 Attempts left"]
    for e in sorted(rep.entries, key=lambda e: (-e.count, e.rule.name)):
        if e.blocked:
            lines.append(f"• {e.rule.name}: 0 ({e.blocked})")
        elif e.count == 0:
            lines.append(f"• {e.rule.name}: 0")
        else:
            lines.append(f"• {e.rule.name}: {e.count} — last: {_when(e.last)}")
    if any(e.rule.flying for e in rep.entries):
        last = f" — last: {_when(rep.flying[-1])}" if rep.flying else ""
        lines.append(f"\n✈️ Flying, all entries combined: {rep.flying_count}{last}")
    if rep.cpss_note:
        lines.append(rep.cpss_note)
    lines.append("\nFuture cycles marked 'estimate' are projected from past notifications.")
    lines.append(FOOTER)
    return "\n".join(lines)
