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
from html import escape
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.catalog.attempts import CpssStatus, Cycle, EntryRule, Profile, attempts_report
from vardi.catalog.eligibility import find_eligible
from vardi.catalog.render import render_attempts, render_eligibility
from vardi.check.match import match_lines
from vardi.check.scam import check_text
from vardi.db.models import Document, Item
from vardi.docs.store import DOCS_DIR
from vardi.exams.lifecycle import timeline
from vardi.exams.stats import cutoff_history, funnel, render_cutoffs, render_funnel
from vardi.exams.upcoming import render_upcoming, upcoming
from vardi.lists.store import find_everywhere, render_find
from vardi.users.store import (
    UserInputError,
    calendar_token,
    delete_user,
    families_for_entries,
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
from vardi.users.usage import COMMANDS, count_use

HELP = """Vardi: alerts from official defence recruitment websites.
(Unofficial project, not linked to any government body.)

/exams: exam ids you can follow
/subscribe <exam>, /unsubscribe <exam>, /subs
/upcoming: next last dates and exam dates
/status <cycle>: timeline, e.g. /status afcat-2027-1
/cutoff <exam>: total marks of recommended candidates, past cycles
/myroll <cycle> <roll no>: DM me when a list with my roll number is out
/find <roll no>: search the lists Vardi has read
/check <link or message>: is it from an official source? (or just send me the PDF)
/doc <number>: the official PDF from an alert, with its SHA-256
/calendar: private calendar link with deadlines of exams you follow
/profile: set DOB, gender and qualifications for the two below
/eligible: entries you can apply for
/attempts: attempts left, flying counted separately
/mydata: everything Vardi stores about you
/deleteme: delete all of it
/privacy: what is stored and why"""

PRIVACY = """What Vardi stores about you
• Your Telegram user id, when you joined and when you last used the bot
• Exams you follow, your /profile if you set one, roll numbers you ask it to watch, your calendar token
• Alerts and reminders sent to you (a delivery log)
Not stored: your name, username, phone number, or what you send to /check and /find.

Your data is used only to answer you and send your alerts. It is not sold or shared, and no analytics or AI service sees it.
Counts of how often each command is used are kept per day, with no user id.

Result lists are official public documents. Vardi drops the date-of-birth column, and lists can only be searched by roll number, with a rate limit.

/mydata shows everything about you; /deleteme deletes it."""

# The menu Telegram shows next to the message box (setMyCommands), most useful first.
MENU: list[tuple[str, str]] = [
    ("eligible", "Entries you can apply for"),
    ("attempts", "Attempts left, flying counted separately"),
    ("profile", "Set DOB, gender and qualifications"),
    ("exams", "Exam ids you can follow"),
    ("subscribe", "Follow an exam: /subscribe afcat"),
    ("subs", "Exams you follow"),
    ("upcoming", "Next last dates and exam dates"),
    ("status", "Timeline of a cycle: /status afcat-2027-1"),
    ("find", "Search result lists by roll number"),
    ("myroll", "DM me when my roll number appears"),
    ("check", "Is this link or message official?"),
    ("doc", "Official PDF from an alert: /doc 412"),
    ("cutoff", "Marks of the last recommended candidate"),
    ("calendar", "Private calendar link with deadlines"),
    ("mydata", "Everything Vardi stores about you"),
    ("deleteme", "Delete all of it"),
    ("privacy", "What is stored and why"),
    ("help", "All commands"),
]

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
    docs_dir: Path = DOCS_DIR
    public_url: str = ""  # API base URL; empty → /calendar not available yet


@dataclass(frozen=True)
class DocReply:
    """Send a stored PDF instead of text. ``caption`` is already HTML-safe."""

    sha256: str
    caption: str


def find_document(session: Session, ref: str) -> tuple[Document, Item | None] | None:
    """A stored PDF by alert item id ("412") or SHA-256 prefix (at least 8 hex characters)."""
    ref = ref.strip().lower()
    if ref.isdigit():
        item = session.get(Item, int(ref))
        if item is None or not item.document_sha256:
            return None
        doc = session.get(Document, item.document_sha256)
        return (doc, item) if doc else None
    if re.fullmatch(r"[0-9a-f]{8,64}", ref):
        docs = session.scalars(select(Document).where(Document.sha256.startswith(ref)).limit(2)).all()
        if len(docs) == 1:
            item = session.scalars(select(Item).where(Item.document_sha256 == docs[0].sha256)
                                   .order_by(Item.id)).first()
            return docs[0], item
    return None


def doc_caption(doc: Document, item: Item | None) -> str:
    lines = []
    if item is not None:
        lines.append(f"<b>{escape(item.title_raw[:300])}</b>")
    lines.append(f'🔗 <a href="{escape(doc.url, quote=True)}">Official link</a>')
    lines.append(f"🔐 SHA-256 <code>{doc.sha256}</code>")
    lines.append("<i>Copy kept by Vardi (unofficial). Prefer the official link.</i>")
    return "\n".join(lines)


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


def handle(session: Session, uid: int, text: str, ctx: BotContext) -> str | DocReply:
    """Reply text for one private message."""
    text = text.strip()
    if not text.startswith("/"):
        return "Send /help to see what I can do."
    head, _, rest = text.partition(" ")
    cmd = head[1:].split("@", 1)[0].lower()  # "/find@VardiAlertsBot" in some clients
    args = rest.split()
    touch_user(session, uid)
    count_use(session, cmd if cmd in COMMANDS else "unknown", ctx.today())
    try:
        return _dispatch(session, uid, cmd, args, rest.strip(), ctx)
    except UserInputError as exc:
        return str(exc)


def _dispatch(session: Session, uid: int, cmd: str, args: list[str], rest: str,
              ctx: BotContext) -> str | DocReply:
    if cmd in ("start", "help"):
        # Deep link t.me/<bot>?start=<exam> arrives as "/start <exam>": follow it in one tap.
        if cmd == "start" and args and (fam := args[0].lower()) in family_ids():
            note = f"Subscribed to {fam}." if subscribe(session, uid, fam) else f"You already follow {fam}."
            return f"{note} Alerts for it come here.\n\n{HELP}"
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
    if cmd == "upcoming":
        subs = subscriptions(session, uid)
        rows = upcoming(session, ctx.today(), set(subs) if subs else None)
        return render_upcoming(rows, ctx.today(), followed=bool(subs))
    if cmd == "subs":
        subs = subscriptions(session, uid)
        return ("You follow: " + ", ".join(subs)) if subs else "You follow nothing yet. See /exams."
    if cmd == "status":
        if len(args) != 1 or not _CYCLE_KEY.match(args[0].lower()):
            return "Usage: /status <cycle>, e.g. /status afcat-2027-1"
        key = args[0].lower()
        text = timeline(session, key).render()
        f = render_funnel(funnel(session, key))
        return text + ("\n" + f if f else "")
    if cmd == "cutoff":
        if len(args) != 1 or args[0].lower() not in family_ids():
            return "Usage: /cutoff <exam>, e.g. /cutoff cds. See /exams."
        return render_cutoffs(args[0].lower(), cutoff_history(session, args[0].lower()))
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
        report = check_text(rest[:4000], ctx.official_hosts)
        if report.risky:
            count_use(session, "check:risky", ctx.today())
        return report.summary(match_lines(session, rest[:4000]))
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
            res = find_eligible(ctx.rules, ctx.cycles, p, ctx.today())
            text = render_eligibility(res)
            entries = [e.rule.entry for e in (*res.apply_now, *res.upcoming, *res.future)]
            follow = [f for f in families_for_entries(entries) if f not in set(subscriptions(session, uid))]
            if follow:
                text += "\n\n👉 Get alerts for these: /subscribe " + " ".join(follow[:10])
            return text
        return render_attempts(attempts_report(ctx.rules, ctx.cycles, p, ctx.today()))
    if cmd == "doc":
        if len(args) != 1:
            return "Usage: /doc <number from an alert>, e.g. /doc 412"
        if not ctx.limiter.allow(uid, "doc"):
            return "Too many documents requested. Please try again in an hour."
        found = find_document(session, args[0])
        if found is None:
            return "No stored PDF with that number. Use the number shown in an alert after /doc."
        return DocReply(found[0].sha256, doc_caption(*found))
    if cmd in ("calendar", "resetcalendar"):
        if not ctx.public_url:
            return "The calendar feed is not set up yet. Telegram reminders still work."
        token = calendar_token(session, uid, reset=cmd == "resetcalendar")
        return (("New link. The old one no longer works.\n" if cmd == "resetcalendar" else "")
                + f"Your private calendar link:\n{ctx.public_url}/calendar/{token}.ics\n\n"
                "Google Calendar: Other calendars → From URL. It shows deadlines of exams you follow.\n"
                "Calendar apps refresh subscribed links slowly (often hours); Telegram reminders are faster.\n"
                "Anyone with this link can see which exams you follow. /resetcalendar makes a new one.")
    if cmd == "privacy":
        return PRIVACY
    if cmd == "mydata":
        return my_data(session, uid).render()
    if cmd == "deleteme":
        if args != ["yes"]:
            return "This deletes your subscriptions, profile and watched roll numbers. Send /deleteme yes to confirm."
        n = delete_user(session, uid)
        return f"Done. Deleted {n} records. Vardi now stores nothing about you."
    return "Unknown command. Send /help."
