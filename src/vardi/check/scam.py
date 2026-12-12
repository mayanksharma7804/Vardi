"""Red flags in forwarded recruitment messages, plus a combined `/check` report.

Only text is inspected; links found in it get a domain verdict but are never opened.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from vardi.check.domain import DomainVerdict, Verdict, check_domain


@dataclass(frozen=True)
class RedFlag:
    code: str
    message: str
    snippet: str


_MOBILE = r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}"
_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("upi_id", "Asks for payment to a personal UPI ID. Official fees are paid only on the official portal.",
     re.compile(r"\b[\w.\-]{2,}@(?:ok[a-z]+|ybl|ibl|axl|paytm|upi|apl|pty[a-z]+|pt[a-z]{3,5})\b", re.I)),
    ("pay_phone", "Asks for money to a phone number.",
     re.compile(rf"\b(?:pay|send|transfer|deposit|fee|शुल्क|भुगतान)\b.{{0,40}}{_MOBILE}"
                rf"|{_MOBILE}.{{0,40}}\b(?:pay|send|transfer|deposit|fee)\b", re.I | re.S)),
    ("guarantee", "Promises guaranteed selection. No genuine recruitment can promise this.",
     re.compile(r"guarantee[ds]?\s+(?:selection|job|joining|merit)|100\s*%\s*(?:selection|job|placement)"
                r"|pakki\s+naukri|पक्की\s+नौकरी|seat\s+confirm|setting\s+(?:se|ho)", re.I)),
    ("personal_email", "Uses a personal email address. Official notices use government addresses.",
     re.compile(r"\b[\w.+\-]+@(?:gmail|yahoo|outlook|hotmail|rediffmail)\.com\b", re.I)),
    ("whatsapp", "Asks you to contact on WhatsApp. Official recruitment does not run on WhatsApp.",
     re.compile(r"whats\s?app", re.I)),
]
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]+|\b[a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)*\.(?:in|com|org|net|online|xyz|top|site|info|live|ly|gl|gd|co|at|cc)\b(?:/[^\s<>\"')\]]*)?", re.I)


@dataclass(frozen=True)
class CheckReport:
    domains: list[DomainVerdict]
    flags: list[RedFlag]

    @property
    def risky(self) -> bool:
        return bool(self.flags) or any(
            d.verdict in (Verdict.LIKELY_FAKE, Verdict.SHORTENER) for d in self.domains
        )

    def summary(self, extra: list[str] | None = None) -> str:
        lines = []
        for d in self.domains:
            lines.append(f"• {d.host}: {d.message}")
            lines += [f"   – {r}" for r in d.reasons]
        if self.flags:
            lines.append("🚩 Red flags:")
            lines += [f"• {f.message}" for f in self.flags]
        if not lines:
            lines.append("No links or red flags found.")
        lines += extra or []
        lines.append("⚠️ Vardi is unofficial. Always confirm on the official website.")
        return "\n".join(lines)


def red_flags(text: str) -> list[RedFlag]:
    flags = []
    for code, message, pattern in _PATTERNS:
        m = pattern.search(text)
        if m:
            flags.append(RedFlag(code, message, m.group(0)[:80]))
    return flags


def find_links(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in _URL_RE.finditer(text):
        link = m.group(0).rstrip(".,;:!?")
        if "@" in text[max(0, m.start() - 1):m.start()]:
            continue  # domain part of an email address
        seen.setdefault(link, None)
    return list(seen)


def check_text(text: str, hosts: frozenset[str]) -> CheckReport:
    domains = [check_domain(link, hosts) for link in find_links(text)]
    return CheckReport(domains, red_flags(text))


def strip_links(text: str) -> str:
    return _URL_RE.sub(" ", text)
