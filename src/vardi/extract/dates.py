"""Find and parse dates in Indian recruitment notices.

Rules:
- Numeric dates are always **day-first** (05.01.2027 = 5 January 2027).
- Handles ``.``, ``/``, ``-`` separators, 2- or 4-digit years, ordinals ("5th"),
  English month names/abbreviations, "Sept", Hindi month names, and Devanagari digits.
- Every match returns its exact span in the input, so callers can show the evidence.
- Impossible dates (31.02.2027) are rejected, never "corrected".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_EN_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
_HI_MONTHS = {
    "जनवरी": 1, "फरवरी": 2, "फ़रवरी": 2, "मार्च": 3, "अप्रैल": 4, "अप्रेल": 4, "मई": 5,
    "जून": 6, "जुलाई": 7, "अगस्त": 8, "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "अक्तूबर": 10,
    "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
}

_EN_MONTH_RE = "|".join(sorted(_EN_MONTHS, key=len, reverse=True))
_HI_MONTH_RE = "|".join(sorted(_HI_MONTHS, key=len, reverse=True))
_MONTH = rf"(?P<mon>{_EN_MONTH_RE}|{_HI_MONTH_RE})\.?"
_DAY = r"(?P<day>[0-3]?\d)(?:\s*(?:st|nd|rd|th))?"
_YEAR = r"(?P<year>(?:19|20)\d{2}|\d{2})"

_PATTERNS = [
    # 05.01.2027 / 5/1/27 / 05-01-2027 — the same separator on both sides
    re.compile(r"(?<![\d.])(?P<day>[0-3]?\d)(?P<sep>[./-])(?P<mon>[01]?\d)(?P=sep)"
               r"(?P<year>(?:19|20)\d{2}|\d{2})(?![\d])"),
    # 5th January 2027 / 05 Jan, 2027 / 05-Jan-27 / 5th of January 2027 / 5 जनवरी 2027
    re.compile(rf"(?<!\d){_DAY}(?:\s+of)?[\s\-/,]*{_MONTH}[\s\-/,]*'?{_YEAR}(?!\d)", re.IGNORECASE),
    # January 5, 2027 / Jan 05 2027
    re.compile(rf"\b{_MONTH}\s+{_DAY},?\s+{_YEAR}(?!\d)", re.IGNORECASE),
]


@dataclass(frozen=True)
class DateMatch:
    value: date
    start: int
    end: int
    raw: str


def _year(y: str) -> int:
    n = int(y)
    return 2000 + n if len(y) == 2 else n


def _month(m: str) -> int | None:
    m = m.rstrip(".")
    if m.isdigit():
        return int(m)
    return _EN_MONTHS.get(m.lower()) or _HI_MONTHS.get(m)


def _build(day: str, mon: str, year: str) -> date | None:
    month = _month(mon)
    if not month:
        return None
    try:
        d = date(_year(year), month, int(day))
    except ValueError:
        return None
    return d if 1950 <= d.year <= 2100 else None


def find_dates(text: str) -> list[DateMatch]:
    """All dates in ``text``, in order, non-overlapping. Spans index into ``text``."""
    norm = text.translate(_DEVANAGARI_DIGITS)  # same length, so spans stay valid
    found: list[DateMatch] = []
    taken: list[tuple[int, int]] = []
    for rx in _PATTERNS:
        for m in rx.finditer(norm):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            d = _build(m.group("day"), m.group("mon"), m.group("year"))
            if d is None:
                continue
            taken.append((m.start(), m.end()))
            found.append(DateMatch(d, m.start(), m.end(), text[m.start():m.end()]))
    return sorted(found, key=lambda x: x.start)


def parse_date(text: str) -> date | None:
    """The single date in ``text``; None if there is none or more than one."""
    found = find_dates(text)
    return found[0].value if len(found) == 1 else None
