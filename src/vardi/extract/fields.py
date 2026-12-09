"""Rules-first field extraction from notification text, with evidence.

Approach: find an anchor phrase ("last date", "born not earlier than", "application fee"),
take a small window of text after it, and parse a value from that window only. Every
extraction keeps the page number and the exact snippet it came from, plus a confidence.

Abstain policy: when the evidence is weak or contradictory the field is returned with a
low confidence, and ``shown_fields`` drops it — a missing date is better than a wrong one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from vardi.extract.dates import find_dates

SHOW_THRESHOLD = 0.75
WINDOW = 160  # characters after the anchor to look for the value


@dataclass(frozen=True)
class Extraction:
    field: str
    value: date | int | tuple[date, date] | str
    page: int
    snippet: str
    confidence: float
    method: str
    notes: tuple[str, ...] = ()


@dataclass
class ExtractionResult:
    fields: dict[str, Extraction] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def shown_fields(self, threshold: float = SHOW_THRESHOLD) -> dict[str, Extraction]:
        return {k: v for k, v in self.fields.items() if v.confidence >= threshold}


# (field, anchor regexes). Anchors are tried in order; strong anchors first.
_DATE_ANCHORS: dict[str, list[str]] = {
    "apply_start": [
        r"(online )?(registration|application)s? (will )?(open|start|commence)s?( on| from)?",
        r"opening date( of)?( online)?( application| registration)?",
        r"(starting|start) date( of)?( online)?( application| registration)?",
        r"आवेदन (प्रारंभ|शुरू) (होने )?की (तिथि|तारीख)",
    ],
    "apply_end": [
        r"(online )?(registration|application)s? (will )?(close|end)s?( on)?",
        r"(last|closing) date( and time)?( for| of)?( submission| receipt)?( of)?( online)?( application| registration)?s?",
        r"(window|portal) (will )?(close|be closed)( on)?",
        r"अंतिम (तिथि|तारीख)",
    ],
    "exam_date": [
        r"(date of|tentative date of)( the)? (exam(ination)?|online test|cbt|written test)",
        r"(exam(ination)?|online test|cbt|written test) (will be held|is scheduled|shall be held)( on)?",
        r"परीक्षा (की )?(तिथि|तारीख)",
    ],
}

_COMPILED = {f: [re.compile(a, re.IGNORECASE) for a in anchors] for f, anchors in _DATE_ANCHORS.items()}

_DOB_RE = re.compile(
    r"born\s+(not\s+earlier\s+than|on\s+or\s+after|between|from)\b", re.IGNORECASE
)
_DOB_UPPER_RE = re.compile(r"not\s+later\s+than|on\s+or\s+before|\band\b|\bto\b|&", re.IGNORECASE)
_FEE_RE = re.compile(
    r"(application|examination|exam|registration)\s+fee[^.\n]{0,80}?(Rs\.?|₹|INR)\s*(?P<amt>\d[\d,]*)",
    re.IGNORECASE,
)
_FEE_EXEMPT_RE = re.compile(r"(no|nil)\s+(application\s+)?fee|fee\s+(is\s+)?(not\s+required|exempted)|"
                            r"exempted\s+from\s+(payment\s+of\s+)?fee", re.IGNORECASE)


def _snippet(text: str, start: int, end: int, pad: int = 40) -> str:
    s, e = max(0, start - pad), min(len(text), end + pad)
    return ("…" if s else "") + " ".join(text[s:e].split()) + ("…" if e < len(text) else "")


def _first_date_after(text: str, pos: int) -> tuple[date, int, int] | None:
    window = text[pos:pos + WINDOW]
    found = find_dates(window)
    if not found:
        return None
    d = found[0]
    return d.value, pos + d.start, pos + d.end


def extract_fields(pages: list[str]) -> ExtractionResult:
    """``pages`` is the text of each PDF page (index 0 = page 1)."""
    result = ExtractionResult()
    candidates: dict[str, list[Extraction]] = {}

    for pno, text in enumerate(pages, start=1):
        for fname, anchors in _COMPILED.items():
            for strength, rx in enumerate(anchors):
                for m in rx.finditer(text):
                    hit = _first_date_after(text, m.end())
                    if hit is None:
                        continue
                    value, ds, de = hit
                    conf = 0.9 if strength == 0 else 0.85
                    candidates.setdefault(fname, []).append(Extraction(
                        fname, value, pno, _snippet(text, m.start(), de), conf, f"anchor:{strength}"))

        for m in _DOB_RE.finditer(text):
            window = text[m.end():m.end() + WINDOW]
            found = find_dates(window)
            if len(found) < 2 or not _DOB_UPPER_RE.search(window[found[0].end:found[1].start]):
                continue
            lo, hi = found[0].value, found[1].value
            conf, notes = 0.9, ()
            if lo >= hi:
                conf, notes = 0.3, ("DOB window lower bound is not before upper bound",)
            end = m.end() + found[1].end
            candidates.setdefault("dob_window", []).append(Extraction(
                "dob_window", (lo, hi), pno, _snippet(text, m.start(), end), conf, "anchor:dob", notes))

        for m in _FEE_RE.finditer(text):
            amt = int(m.group("amt").replace(",", ""))
            candidates.setdefault("fee", []).append(Extraction(
                "fee", amt, pno, _snippet(text, m.start(), m.end()), 0.85, "anchor:fee"))
        if (m := _FEE_EXEMPT_RE.search(text)) and "fee" not in candidates:
            candidates.setdefault("fee_note", []).append(Extraction(
                "fee_note", "exemption mentioned", pno, _snippet(text, m.start(), m.end()), 0.6, "anchor:fee"))

    for fname, cands in candidates.items():
        best = max(cands, key=lambda c: c.confidence)
        distinct = {c.value for c in cands if c.confidence >= 0.8}
        if len(distinct) > 1:
            # Same field, different values (e.g. several entries in one notice, or a
            # date for a different stage). Do not guess: keep the first, mark it unsure.
            best = Extraction(best.field, best.value, best.page, best.snippet, 0.5, best.method,
                              best.notes + (f"{len(distinct)} different values found",))
            result.warnings.append(f"{fname}: {len(distinct)} conflicting values")
        result.fields[fname] = best

    _sanity_checks(result)
    return result


def _downgrade(result: ExtractionResult, fname: str, note: str) -> None:
    e = result.fields[fname]
    result.fields[fname] = Extraction(e.field, e.value, e.page, e.snippet, min(e.confidence, 0.4),
                                      e.method, e.notes + (note,))
    result.warnings.append(f"{fname}: {note}")


def _sanity_checks(result: ExtractionResult) -> None:
    f = result.fields
    start, end, exam = (f.get(k) for k in ("apply_start", "apply_end", "exam_date"))
    if start and end and not start.value < end.value:
        _downgrade(result, "apply_start", "opening date is not before closing date")
        _downgrade(result, "apply_end", "closing date is not after opening date")
    if end and exam and not end.value < exam.value:
        _downgrade(result, "exam_date", "exam date is not after the closing date")
    if (dob := f.get("dob_window")) and end:
        lo, hi = dob.value
        age_hi = (end.value - lo).days / 365.25
        age_lo = (end.value - hi).days / 365.25
        if not (14 <= age_lo <= 40 and 14 <= age_hi <= 45):
            _downgrade(result, "dob_window", f"implausible ages {age_lo:.1f}–{age_hi:.1f}")
    if (fee := f.get("fee")) and not (0 < fee.value <= 5000):
        _downgrade(result, "fee", "fee outside plausible range")
