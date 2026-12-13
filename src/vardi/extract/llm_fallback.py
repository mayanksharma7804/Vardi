"""Optional LLM fallback for fields the rules could not show (off by default).

PLAN §5.2. The model is only a *pointer*: it must return a verbatim quote from the PDF,
and the answer is accepted only if

1. the quote really is in the PDF text (whitespace and case ignored; on the page it
   names, else anywhere), and
2. the deterministic parsers read the **same value from that quote**, and the quote
   carries a keyword for that field (so a random date cannot become the "last date").

Nothing else is trusted, so a made-up quote or value is dropped. Accepted fields keep
the quote as evidence and the method ``llm:verified``; the usual sanity checks run
again afterwards.

Privacy: only public PDF text goes into the prompt, never user data. The provider is
pluggable (``FieldAsker``); none is configured here, because the choice of provider,
its terms and its API key belong to the project owner.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from vardi.extract.dates import find_dates
from vardi.extract.fields import SHOW_THRESHOLD, Extraction, ExtractionResult, _sanity_checks

log = logging.getLogger(__name__)

LLM_FIELDS = ("apply_start", "apply_end", "exam_date", "dob_window", "fee")
LLM_CONFIDENCE = 0.8
MAX_PROMPT_CHARS = 24_000  # free tiers have small context limits; notices put dates early
MIN_QUOTE, MAX_QUOTE = 12, 400

DESCRIBE = {
    "apply_start": "date online applications open (YYYY-MM-DD)",
    "apply_end": "last date to apply (YYYY-MM-DD)",
    "exam_date": "date of the written exam (YYYY-MM-DD)",
    "dob_window": "date-of-birth window, as [earliest, latest] (YYYY-MM-DD)",
    "fee": "application fee in rupees for general candidates (integer)",
}
# The quote must name the field, not just contain a date.
KEYWORDS = {
    "apply_start": r"\bopen|\bstart|\bcommenc|\bbegin|प्रारंभ|शुरू",
    "apply_end": r"last\s+date|\bclos|\bend|\btill\b|\bup\s?to\b|अंतिम",
    "exam_date": r"\bexam|\btest\b|\bcbt\b|परीक्षा",
    "dob_window": r"\bborn\b|\bbirth|जन्म",
    "fee": r"\bfee|शुल्क",
}
_AMOUNT = re.compile(r"(?:Rs\.?|₹|INR)\s*(\d[\d,]*)", re.IGNORECASE)


class FieldAsker(Protocol):
    """Any model client: takes a prompt, returns the model's text (expected: JSON)."""

    def ask(self, prompt: str) -> str: ...


@dataclass(frozen=True)
class LlmAnswer:
    field: str
    value: object
    quote: str
    page: int | None


def build_prompt(fields: list[str], pages: list[str]) -> str:
    body, used = [], 0
    for pno, text in enumerate(pages, start=1):
        chunk = f"--- page {pno} ---\n{text.strip()}\n"
        if used + len(chunk) > MAX_PROMPT_CHARS:
            break
        body.append(chunk)
        used += len(chunk)
    wanted = "\n".join(f'- "{f}": {DESCRIBE[f]}' for f in fields)
    return (
        "You read an official Indian defence recruitment notice. For each field below, "
        "find it in the text. Answer ONLY with a JSON list of objects "
        '{"field": ..., "value": ..., "quote": ..., "page": ...}. "quote" must be copied '
        "word for word from the text (one sentence or table row that contains the value). "
        "Leave a field out if the text does not state it; never guess.\n\n"
        f"Fields:\n{wanted}\n\nText:\n{''.join(body)}"
    )


def parse_answers(raw: str) -> list[LlmAnswer]:
    """Tolerant JSON reading (code fences, a wrapping object); bad entries are skipped."""
    text = raw.strip()
    if m := re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL):
        text = m.group(1)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(data, dict):
        data = data.get("fields") or data.get("answers") or []
    out = []
    for d in data if isinstance(data, list) else []:
        if not isinstance(d, dict) or d.get("field") not in LLM_FIELDS or not isinstance(d.get("quote"), str):
            continue
        page = d.get("page")
        out.append(LlmAnswer(d["field"], d.get("value"), d["quote"],
                             page if isinstance(page, int) and not isinstance(page, bool) else None))
    return out


def _norm(s: str) -> str:
    return " ".join(s.split()).casefold()


def _iso(v: object) -> date | None:
    try:
        return date.fromisoformat(str(v).strip())
    except ValueError:
        return None


def _claimed(fname: str, value: object) -> object | None:
    """The model's value in our types, or None if it is malformed."""
    if fname == "fee":
        try:
            n = int(str(value).replace(",", "").strip())
        except ValueError:
            return None
        return n if n >= 0 else None
    if fname == "dob_window":
        parts = value if isinstance(value, list) else re.split(r"\s*(?:/|\.\.|to)\s*", str(value))
        if len(parts) != 2:
            return None
        lo, hi = _iso(parts[0]), _iso(parts[1])
        return (lo, hi) if lo and hi else None
    return _iso(value)


def _reparse(fname: str, quote: str) -> set[object]:
    """Every value our own parsers read from the quote for this field."""
    if fname == "fee":
        return {int(a.replace(",", "")) for a in _AMOUNT.findall(quote)}
    dates = [d.value for d in find_dates(quote)]
    if fname == "dob_window":
        return {(a, b) for a, b in zip(dates, dates[1:], strict=False)}
    return set(dates)


def verify(answer: LlmAnswer, pages: list[str]) -> Extraction | None:
    """The answer as an Extraction if quote and value both check out, else None."""
    quote = " ".join(answer.quote.split())
    if not MIN_QUOTE <= len(quote) <= MAX_QUOTE:
        return None
    q = _norm(quote)
    order = list(range(1, len(pages) + 1))
    if answer.page in order:  # look on the named page first; models misnumber pages
        order.remove(answer.page)
        order.insert(0, answer.page)
    page = next((p for p in order if q in _norm(pages[p - 1])), None)
    if page is None:
        return None  # not in the PDF: invented or paraphrased
    if not re.search(KEYWORDS[answer.field], quote, re.IGNORECASE):
        return None
    value = _claimed(answer.field, answer.value)
    if value is None or value not in _reparse(answer.field, quote):
        return None
    return Extraction(answer.field, value, page, quote, LLM_CONFIDENCE, "llm:verified")


def fill_missing(result: ExtractionResult, pages: list[str], asker: FieldAsker, *,
                 threshold: float = SHOW_THRESHOLD) -> list[str]:
    """Ask for fields the rules could not show; keep only verified answers.

    Returns the fields that were filled. Any provider error leaves the result as it was.
    """
    shown = result.shown_fields(threshold)
    missing = [f for f in LLM_FIELDS if f not in shown]
    if not missing or not pages:
        return []
    try:
        raw = asker.ask(build_prompt(missing, pages))
    except Exception as exc:  # the fallback is optional: never fail the notice for it
        log.warning("LLM fallback failed: %s: %s", type(exc).__name__, exc)
        return []
    filled = []
    for ans in parse_answers(raw):
        if ans.field in missing and ans.field not in filled and (ext := verify(ans, pages)):
            result.fields[ans.field] = ext
            filled.append(ans.field)
    if filled:
        _sanity_checks(result)
        result.warnings = list(dict.fromkeys(result.warnings))
        filled = [f for f in filled if result.fields[f].confidence >= threshold]
    return filled
