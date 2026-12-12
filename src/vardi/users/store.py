"""User data for the bot: subscriptions, profile, watched roll numbers, /mydata, /deleteme.

Data minimisation: only what a feature needs is stored, nothing is shared with third
parties, and ``delete_user`` removes every row tied to the user (including messages
queued for or sent to them).
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from vardi.catalog.attempts import CpssStatus, Profile
from vardi.db.models import CalendarToken, Outbox, Subscription, User, UserProfile, UserRoll, utcnow
from vardi.exams.linker import load_families

ROLL_RE = re.compile(r"^[A-Za-z0-9/-]{4,20}$")
MAX_SUBSCRIPTIONS = 40
MAX_ROLLS = 10


class UserInputError(ValueError):
    """A user-facing validation error (safe to show in the bot)."""


def family_ids() -> list[str]:
    return [f.id for f in load_families()]


def families_for_entries(entry_ids: list[str], families: list[str] | None = None) -> list[str]:
    """Exam families to follow for catalogue entries: ``afcat-flying`` → ``afcat``
    (the longest family id that is the entry id or a prefix of it), in first-seen order."""
    families = family_ids() if families is None else families
    out: list[str] = []
    for e in entry_ids:
        matches = [f for f in families if e == f or e.startswith(f + "-")]
        if matches and (best := max(matches, key=len)) not in out:
            out.append(best)
    return out


def touch_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        user = User(id=user_id)
        session.add(user)
        session.flush()
    else:
        user.last_seen_at = utcnow()
    return user


# --- subscriptions -----------------------------------------------------------


def subscriptions(session: Session, user_id: int) -> list[str]:
    return list(session.scalars(
        select(Subscription.family).where(Subscription.user_id == user_id).order_by(Subscription.family)))


def subscribe(session: Session, user_id: int, family: str) -> bool:
    """Returns False if already subscribed."""
    family = family.strip().lower()
    if family not in family_ids():
        raise UserInputError(f"Unknown exam '{family}'. Try one of: {', '.join(family_ids())}")
    touch_user(session, user_id)
    current = subscriptions(session, user_id)
    if family in current:
        return False
    if len(current) >= MAX_SUBSCRIPTIONS:
        raise UserInputError("Too many subscriptions.")
    session.add(Subscription(user_id=user_id, family=family))
    session.flush()
    return True


def unsubscribe(session: Session, user_id: int, family: str) -> bool:
    res = session.execute(delete(Subscription).where(
        Subscription.user_id == user_id, Subscription.family == family.strip().lower()))
    return res.rowcount > 0


def subscribers(session: Session, family: str) -> list[int]:
    return list(session.scalars(
        select(Subscription.user_id).where(Subscription.family == family).order_by(Subscription.user_id)))


# --- profile -----------------------------------------------------------------


def save_profile(session: Session, user_id: int, p: Profile) -> None:
    touch_user(session, user_id)
    row = session.get(UserProfile, user_id) or UserProfile(user_id=user_id)
    row.dob, row.gender, row.married = p.dob, p.gender, p.married
    row.qualifications = json.dumps(sorted(p.qualifications))
    row.expected = json.dumps({k: v.isoformat() for k, v in sorted(p.expected.items())})
    row.cpss = str(p.cpss)
    row.updated_at = utcnow()
    session.add(row)
    session.flush()


def load_profile(session: Session, user_id: int) -> Profile | None:
    row = session.get(UserProfile, user_id)
    if row is None:
        return None
    return Profile(
        dob=row.dob, gender=row.gender, married=row.married,
        qualifications=frozenset(json.loads(row.qualifications)),
        expected={k: date.fromisoformat(v) for k, v in json.loads(row.expected).items()},
        cpss=CpssStatus(row.cpss),
    )


# --- watched roll numbers ----------------------------------------------------


def watch_roll(session: Session, user_id: int, exam_key: str, roll_no: str) -> None:
    roll_no = roll_no.strip()
    if not ROLL_RE.match(roll_no):
        raise UserInputError("That does not look like a roll number (4–20 letters, digits, / or -).")
    touch_user(session, user_id)
    row = session.scalars(select(UserRoll).where(
        UserRoll.user_id == user_id, UserRoll.exam_key == exam_key)).one_or_none()
    if row is not None:
        row.roll_no = roll_no
    else:
        count = len(session.scalars(select(UserRoll.id).where(UserRoll.user_id == user_id)).all())
        if count >= MAX_ROLLS:
            raise UserInputError(f"You can watch at most {MAX_ROLLS} roll numbers.")
        session.add(UserRoll(user_id=user_id, exam_key=exam_key, roll_no=roll_no))
    session.flush()


def rolls_for_exam(session: Session, exam_key: str) -> list[tuple[int, str]]:
    return [(r.user_id, r.roll_no) for r in session.scalars(
        select(UserRoll).where(UserRoll.exam_key == exam_key).order_by(UserRoll.user_id))]


# --- private calendar feed ---------------------------------------------------


def calendar_token(session: Session, user_id: int, *, reset: bool = False) -> str:
    """The user's calendar token, created on first use; ``reset`` issues a new one."""
    touch_user(session, user_id)
    row = session.get(CalendarToken, user_id)
    if row is None:
        row = CalendarToken(user_id=user_id, token=secrets.token_urlsafe(24))
        session.add(row)
    elif reset:
        row.token, row.created_at = secrets.token_urlsafe(24), utcnow()
    session.flush()
    return row.token


def user_for_calendar_token(session: Session, token: str) -> int | None:
    if not token or len(token) > 64:
        return None
    return session.scalars(select(CalendarToken.user_id).where(CalendarToken.token == token)).first()


# --- /mydata and /deleteme ---------------------------------------------------


@dataclass(frozen=True)
class MyData:
    user_id: int
    subscriptions: list[str]
    profile: Profile | None
    rolls: list[tuple[str, str]]  # (exam_key, roll_no)

    def render(self) -> str:
        lines = ["🗂 What Vardi stores about you", f"Telegram id: {self.user_id}"]
        lines.append("Subscriptions: " + (", ".join(self.subscriptions) or "none"))
        if self.profile:
            p = self.profile
            lines.append(f"Profile: DOB {p.dob:%d %b %Y}, {p.gender}, "
                         f"{'married' if p.married else 'unmarried'}, CPSS {p.cpss}")
            if p.qualifications:
                lines.append("Qualifications: " + ", ".join(sorted(p.qualifications)))
            for q, on in sorted(p.expected.items()):
                lines.append(f"Expected: {q} by {on:%b %Y}")
        else:
            lines.append("Profile: none")
        lines.append("Watched roll numbers: " + (
            ", ".join(f"{k} → {r}" for k, r in self.rolls) or "none"))
        lines.append("Nothing here is shared with anyone. /deleteme removes all of it.")
        return "\n".join(lines)


def my_data(session: Session, user_id: int) -> MyData:
    rolls = [(r.exam_key, r.roll_no) for r in session.scalars(
        select(UserRoll).where(UserRoll.user_id == user_id).order_by(UserRoll.exam_key))]
    return MyData(user_id, subscriptions(session, user_id), load_profile(session, user_id), rolls)


def delete_user(session: Session, user_id: int) -> int:
    """Remove everything stored about a user. Returns the number of rows deleted."""
    n = 0
    for stmt in (
        delete(Subscription).where(Subscription.user_id == user_id),
        delete(UserProfile).where(UserProfile.user_id == user_id),
        delete(UserRoll).where(UserRoll.user_id == user_id),
        delete(CalendarToken).where(CalendarToken.user_id == user_id),
        # sent messages too: their text can contain the user's roll number
        delete(Outbox).where(Outbox.chat_id == str(user_id)),
        delete(User).where(User.id == user_id),
    ):
        n += session.execute(stmt).rowcount
    session.flush()
    return n
