"""Product numbers without tracking people: per-day command counters (no user ids)
and retention from the two timestamps every user row already has."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vardi.db.models import Subscription, UsageCount, User, utcnow

COMMANDS = frozenset({
    "start", "help", "exams", "subscribe", "unsubscribe", "subs", "status", "cutoff", "myroll", "find",
    "check", "profile", "eligible", "attempts", "doc", "calendar", "resetcalendar", "mydata", "deleteme",
    "privacy", "check_pdf", "upcoming",
})


def count_use(session: Session, name: str, day: date) -> None:
    row = session.get(UsageCount, (day, name))
    if row is None:
        session.add(UsageCount(day=day, name=name, count=1))
    else:
        row.count += 1
    session.flush()


def counts(session: Session, since: date, until: date) -> dict[str, int]:
    """Totals per counter for days in [since, until]."""
    rows = session.execute(
        select(UsageCount.name, func.sum(UsageCount.count))
        .where(UsageCount.day >= since, UsageCount.day <= until).group_by(UsageCount.name)
    ).all()
    return {name: int(n) for name, n in rows}


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def retention(session: Session, now: datetime | None = None, days: int = 7) -> tuple[int, int]:
    """(users who joined at least ``days`` ago, how many of them were back ``days``+ days after joining)."""
    now = now or utcnow()
    cohort = session.execute(select(User.created_at, User.last_seen_at)
                             .where(User.created_at <= now - timedelta(days=days))).all()
    back = sum(_aware(seen) - _aware(made) >= timedelta(days=days) for made, seen in cohort)
    return len(cohort), back


def command_line(c: dict[str, int]) -> str:
    cmds = sorted(((n, k) for k, n in c.items() if k in COMMANDS), key=lambda x: (-x[0], x[1]))
    return ", ".join(f"/{k} {n}" for n, k in cmds) if cmds else "none"


def render_usage(session: Session, today: date, *, days: int = 7, now: datetime | None = None) -> str:
    now = now or utcnow()
    since = today - timedelta(days=days - 1)
    c = counts(session, since, today)
    users = session.scalar(select(func.count()).select_from(User)) or 0
    active = session.scalar(select(func.count()).select_from(User)
                            .where(User.last_seen_at >= now - timedelta(days=days))) or 0
    subs = session.scalar(select(func.count()).select_from(Subscription)) or 0
    cohort, back = retention(session, now)
    lines = [f"Bot usage, {since:%d %b} – {today:%d %b %Y}",
             f"Users: {users} (active in the last {days} days: {active}), subscriptions: {subs}",
             f"Back 7+ days after joining: {back}/{cohort}" + (f" ({100 * back / cohort:.0f}%)" if cohort else "")]
    lines.append("Commands: " + command_line(c))
    if c.get("check"):
        lines.append(f"/check: {c.get('check:risky', 0)} of {c['check']} looked risky")
    return "\n".join(lines)
