"""Which academy course a list is for ("courses commencing Jun 2026").

IAF and Army lists are course-wise: one AFA course takes candidates from AFCAT, CDS,
NCC and other entries. The course label makes /find and roll-number DMs unambiguous.
"""

from __future__ import annotations

import re

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_PATTERNS = [
    re.compile(rf"courses?\s+(?:commencing|starting|beginning)\s+(?:in\s+|from\s+|on\s+)?(?:\d{{1,2}}\s+)?{_MONTH}[\s,'-]*(\d{{4}}|\d{{2}})\b", re.I),
    re.compile(rf"\b{_MONTH}[\s'-]*(\d{{4}})\s+courses?\b", re.I),
]
_NUMBERED = re.compile(r"\b(\d{2,3})(?:st|nd|rd|th)?\s+(?:regular\s+)?course\b", re.I)


def find_course(text: str) -> str | None:
    """A short label like "course starting Jun 2026", "course 158", or None."""
    for rx in _PATTERNS:
        if m := rx.search(text or ""):
            month = _MONTHS[m.group(1)[:3].lower()]
            year = int(m.group(2))
            year = year + 2000 if year < 100 else year
            if 2000 <= year <= 2100:
                return f"course starting {['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][month - 1]} {year}"
    if m := _NUMBERED.search(text or ""):
        return f"course {int(m.group(1))}"
    return None
