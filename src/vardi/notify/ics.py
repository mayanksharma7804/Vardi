"""iCalendar (RFC 5545) feed of deadlines, built from the current facts.

Each event has a stable UID per exam cycle and field, and SEQUENCE = number of
earlier versions of that fact, so a corrigendum updates the same calendar event.
Written by hand (the format is small) to avoid another dependency.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vardi.db.models import Fact
from vardi.exams.facts import current_facts

EVENT_FIELDS = {"apply_start": "Applications open", "apply_end": "Last date to apply",
                "exam_date": "Exam date"}
PRODID = "-//Vardi//Unofficial defence recruitment deadlines//EN"


def _escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _fold(line: str) -> list[str]:
    """Split a content line into <=75-octet chunks (continuations start with a space)."""
    out, cur, size = [], "", 0
    limit = 75
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > limit:
            out.append(cur)
            cur, size, limit = " ", 1, 75
        cur += ch
        size += n
    out.append(cur)
    return out


def _utc_stamp(dt: datetime) -> str:
    dt = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _event(session: Session, exam_key: str, fact: Fact) -> list[str]:
    on = date.fromisoformat(json.loads(fact.value))
    versions = session.scalar(
        select(func.count()).select_from(Fact).where(Fact.exam_key == exam_key, Fact.field == fact.field))
    title = f"{EVENT_FIELDS[fact.field]} · {exam_key}"
    desc = "Unofficial (Vardi). Verify on the official website."
    if fact.page:
        desc = f"Source: official PDF p.{fact.page}: \"{(fact.snippet or '').strip()}\"\n" + desc
    return [
        "BEGIN:VEVENT",
        f"UID:{exam_key}-{fact.field}@vardi",
        f"SEQUENCE:{max(versions - 1, 0)}",
        f"DTSTAMP:{_utc_stamp(fact.valid_from)}",
        f"DTSTART;VALUE=DATE:{on:%Y%m%d}",
        f"DTEND;VALUE=DATE:{on + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_escape(title)}",
        f"DESCRIPTION:{_escape(desc)}",
        "TRANSP:TRANSPARENT",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_escape(title)}",
        "TRIGGER:-P1D",
        "END:VALARM",
        "END:VEVENT",
    ]


def build_calendar(session: Session, exam_keys: Iterable[str], *, name: str = "Vardi deadlines") -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{_escape(name)}", "X-WR-TIMEZONE:Asia/Kolkata"]
    for exam_key in sorted(set(exam_keys)):
        facts = current_facts(session, exam_key)
        for field in EVENT_FIELDS:
            if field in facts:
                lines += _event(session, exam_key, facts[field])
    lines.append("END:VCALENDAR")
    return "".join(chunk + "\r\n" for line in lines for chunk in _fold(line))
