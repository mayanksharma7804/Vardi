"""Bot commands as pure functions: (session, user id, text) → plain-text reply.

Only private chats reach this module (the poller drops group messages), so /mydata
never leaks into a group. Replies are plain text; the poller HTML-escapes them.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy.orm import Session

from vardi.catalog.attempts import CpssStatus, Cycle, EntryRule, Profile, attempts_report
from vardi.catalog.eligibility import find_eligible
from vardi.catalog.render import render_attempts, render_eligibility
from vardi.check.scam import check_text
from vardi.exams.lifecycle import timeline
from vardi.lists.store import find_everywhere, render_find
from vardi.users.store import (
    UserInputError,
    delete_user,
    family_ids,
    load_profile,
    my_data,
    save_profile,
    subscribe,
    subscriptions,
    touch_user,
    unsubscribe,
    watch_roll,
)

HELP = """Vardi: alerts from official defence recruitment websites.
(Unofficial project, not linked to any government body.)

/exams: exam ids you can follow
/subscribe <exam>, /unsubscribe <exam>, /subs
/status <cycle>: timeline, e.g. /status afcat-2027-1
/myroll <cycle> <roll no>: DM me when a list with my roll number is out
/find <roll no>: search the lists Vardi has read
/check <link or message>: is it from an official source?
/profile: set DOB, gender and qualifications for the two below
/eligible: entries you can apply for
/attempts: attempts left, flying counted separately
/mydata: everything Vardi stores about you
/deleteme: delete all of it"""

PROFILE_HELP = """Usage: /profile <DD-MM-YYYY> <male|female> [married] [qualifications…] [cpss-cleared|cpss-failed] [expect:<qualification>:<MM-YYYY>]
Example: /profile 01-05-2004 male 12th_pcm expect:graduate:06-2027
Qualification ids: 10th, 12th, 12th_pcm, graduate, btech, llb, ncc_c, cpl, jee_main"""

CATALOGUE_PENDING = ("The entry catalogue is still being checked against official notifications. "
                     "/eligible and /attempts open once every rule is cited.")
_CYCLE_KEY = re.compile(r"^[a-z0-9-]{2,64}$")
_QUAL = re.compile(r"^[a-z0-9_]{2,20}$")


@dataclass
class RateLimiter:
    """At most ``limit`` calls per ``window_s`` per (user, command). In memory: one bot process."""

    limit: int
    window_s: float
    clock: Callable[[], float] = time.monotonic
    _calls: dict[tuple[int, str], deque] = field(default_factory=lambda: defaultdict(deque))

    def allow(self, user_id: int, command: str) -> bool:
        q = self._calls[(user_id, command)]
        now = self.clock()
        while q and now - q[0] > self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


@dataclass
class BotContext:
    official_hosts: frozenset[str]
    rules: list[EntryRule] = field(default_factory=list)  # empty until the cited catalogue exists
    cycles: list[Cycle] = field(default_factory=list)
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(limit=10, window_s=3600))
    today: Callable[[], date] = date.today


def parse_profile(args: list[str]) -> Profile:
    if len(args) < 2:
        raise UserInputError(PROFILE_HELP)
    try:
        dob = datetime.strptime(args[0], "%d-%m-%Y").date()
    except ValueError:
        raise UserInputError("Date of birth must look like 01-05-2004.\n" + PROFILE_HELP) from None
    gender = args[1].lower()
    if gender not in ("male", "female"):
        raise UserInputError("Gender must be male or female (as used in the notifications).")
    married, cpss = False, CpssStatus.NOT_TAKEN
    quals: set[str] = set()
    expected: dict[str, date] = {}
    for tok in (a.lower() for a in args[2:]):
        if tok == "married":
            married = True
        elif tok in ("cpss-cleared", "cpss-failed"):
            cpss = CpssStatus.CLEARED if tok.endswith("cleared") else CpssStatus.FAILED
        elif tok.startswith("expect:"):
            parts = tok.split(":")
            try:
                q, on = parts[1], datetime.strptime(parts[2], "%m-%Y").date()
            except (IndexError, ValueError):
                raise UserInputError("Write it as expect:graduate:06-2027") from None
            if not _QUAL.match(q):
                raise UserInputError(f"Unknown qualification '{q}'.")
            expected[q] = on
        elif _QUAL.match(tok):
            quals.add(tok)
        else:
            raise UserInputError(f"Did not understand '{tok}'.\n" + PROFILE_HELP)
    if len(quals) + len(expected) > 12:
        raise UserInputError("Too many qualifications.")
    return Profile(dob=dob, gender=gender, married=married, qualifications=frozenset(quals),
                   expected=expected, cpss=cpss)


def handle(session: Session, uid: int, text: str, ctx: BotContext) -> str:
    """Reply text for one private message."""
    text = text.strip()
    if not text.startswith("/"):
        return "Send /help to see what I can do."
    head, _, rest = text.partition(" ")
    cmd = head[1:].split("@", 1)[0].lower()  # "/find@VardiAlertsBot" in some clients
    args = rest.split()
    touch_user(session, uid)
    try:
        return _dispatch(session, uid, cmd, args, rest.strip(), ctx)
    except UserInputError as exc:
        return str(exc)


def _dispatch(session: Session, uid: int, cmd: str, args: list[str], rest: str, ctx: BotContext) -> str:
    if cmd in ("start", "help"):
        return HELP
    if cmd == "exams":
        return "Exam ids: " + ", ".join(family_ids()) + "\nFollow one with /subscribe <exam>."
    if cmd == "subscribe":
        if not args:
            return "Usage: /subscribe <exam>. See /exams."
        added = [f for f in args[:10] if subscribe(session, uid, f)]
        return ("Subscribed: " + ", ".join(added)) if added else "Already subscribed."
    if cmd == "unsubscribe":
        removed = [f for f in args[:10] if unsubscribe(session, uid, f)]
        return ("Unsubscribed: " + ", ".join(removed)) if removed else "You were not subscribed to that."
    if cmd == "subs":
        subs = subscriptions(session, uid)
        return ("You follow: " + ", ".join(subs)) if subs else "You follow nothing yet. See /exams."
    if cmd == "status":
        if len(args) != 1 or not _CYCLE_KEY.match(args[0].lower()):
            return "Usage: /status <cycle>, e.g. /status afcat-2027-1"
        return timeline(session, args[0].lower()).render()
    if cmd == "myroll":
        if len(args) != 2 or not _CYCLE_KEY.match(args[0].lower()):
            return "Usage: /myroll <cycle> <roll no>, e.g. /myroll afcat-2027-1 2701234"
        watch_roll(session, uid, args[0].lower(), args[1])
        return (f"OK. When a list for {args[0].lower()} is published, I will check it for roll no "
                f"{args[1].upper()} and message you. /deleteme removes this.")
    if cmd == "find":
        if len(args) != 1:
            return "Usage: /find <roll no>"
        if not ctx.limiter.allow(uid, "find"):
            return "Too many searches. Please try again in an hour."
        return render_find(args[0], find_everywhere(session, args[0]))
    if cmd == "check":
        if not rest:
            return "Usage: /check <link or forwarded message>. I never open the link."
        if not ctx.limiter.allow(uid, "check"):
            return "Too many checks. Please try again in an hour."
        return check_text(rest[:4000], ctx.official_hosts).summary()
    if cmd == "profile":
        if not args:
            p = load_profile(session, uid)
            return (my_data(session, uid).render() if p else "No profile yet.") + "\n\n" + PROFILE_HELP
        save_profile(session, uid, parse_profile(args))
        return "Profile saved. Try /eligible and /attempts. /deleteme removes it."
    if cmd in ("eligible", "attempts"):
        if not ctx.rules:
            return CATALOGUE_PENDING
        p = load_profile(session, uid)
        if p is None:
            return "Set your profile first.\n" + PROFILE_HELP
        if cmd == "eligible":
            return render_eligibility(find_eligible(ctx.rules, ctx.cycles, p, ctx.today()))
        return render_attempts(attempts_report(ctx.rules, ctx.cycles, p, ctx.today()))
    if cmd == "mydata":
        return my_data(session, uid).render()
    if cmd == "deleteme":
        if args != ["yes"]:
            return "This deletes your subscriptions, profile and watched roll numbers. Send /deleteme yes to confirm."
        n = delete_user(session, uid)
        return f"Done. Deleted {n} records. Vardi now stores nothing about you."
    return "Unknown command. Send /help."
