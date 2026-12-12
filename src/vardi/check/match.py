"""Does a forwarded message match a notice Vardi saw on an official site?

Word overlap, no extra dependency: the share of an official title's words that also
appear in the message. A long-enough title found almost whole in the message is a
match. The answer is "found on a tracked official source" or "not found", never
"genuine": a scam can copy a real title.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.check.scam import strip_links
from vardi.db.models import Item, utcnow

LOOKBACK = timedelta(days=365)
MIN_TITLE_WORDS = 3
MIN_SHARE = 0.8
MIN_MESSAGE_WORDS = 5  # below this (e.g. a bare link) the text is not matched at all
_WORD = re.compile(r"\w+(?:/\w+)*")
_STOP = frozenset(["a", "an", "and", "are", "as", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"])


def words(text: str) -> set[str]:
    t = unicodedata.normalize("NFKC", text).lower()
    return {w for w in _WORD.findall(t) if w not in _STOP and (len(w) > 1 or w.isdigit())}


@dataclass(frozen=True)
class ItemMatch:
    item_id: int
    title: str
    source_id: str
    first_seen_at: datetime
    share: float
    has_document: bool

    def render(self) -> str:
        doc = f" · /doc {self.item_id}" if self.has_document else ""
        return (f"📄 Matches a notice on a tracked official site: “{self.title[:140]}” "
                f"({self.source_id}, first seen {self.first_seen_at:%d %b %Y}){doc}")


def match_items(session: Session, text: str, *, now: datetime | None = None, limit: int = 2) -> list[ItemMatch]:
    msg = words(text)
    if len(msg) < MIN_TITLE_WORDS:
        return []
    since = (now or utcnow()) - LOOKBACK
    found = []
    for it in session.scalars(select(Item).where(Item.first_seen_at >= since)):
        title = words(it.title_norm)
        if len(title) < MIN_TITLE_WORDS:
            continue
        share = len(title & msg) / len(title)
        if share >= MIN_SHARE:
            found.append(ItemMatch(it.id, it.title_raw, it.source_id, it.first_seen_at, share,
                                   it.document_sha256 is not None))
    found.sort(key=lambda m: (-m.share, -m.first_seen_at.timestamp()))
    return found[:limit]


NOT_FOUND = "🔎 Not found among notices from tracked official sites in the last 12 months."


def match_lines(session: Session, text: str, *, now: datetime | None = None) -> list[str]:
    """Lines for /check: matches, "not found", or nothing if the message is too short."""
    body = strip_links(text)
    if len(words(body)) < MIN_MESSAGE_WORDS:
        return []
    return [m.render() for m in match_items(session, body, now=now)] or [NOT_FOUND]
