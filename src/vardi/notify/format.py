"""Telegram message formatting (HTML parse mode)."""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

from vardi.config import Source
from vardi.db.models import Item

if TYPE_CHECKING:
    from vardi.enrich import Enrichment

DISCLAIMER = "⚠️ Vardi is unofficial. Always verify with the official PDF on the official website."

_TYPE_LABEL = {
    "notification": ("🟢", "NEW NOTIFICATION"),
    "corrigendum": ("🟠", "CHANGE / CORRIGENDUM"),
    "admit_card": ("🎫", "ADMIT CARD"),
    "answer_key": ("🗝️", "ANSWER KEY"),
    "written_result": ("📄", "WRITTEN RESULT"),
    "ssb_callup": ("🪖", "SSB / INTERVIEW"),
    "final_result": ("🏅", "FINAL RESULT / MERIT LIST"),
    "marks_recommended": ("📊", "MARKS OF RECOMMENDED CANDIDATES"),
    "cutoff": ("📉", "CUT-OFF MARKS"),
    "final_selection": ("🎖️", "FINAL SELECTION / JOINING"),
    "other": ("🔔", "NEW ON SITE"),
}

_CATEGORY_LABEL = {
    "army": "Army", "navy": "Navy", "airforce": "Air Force", "coastguard": "Coast Guard",
    "upsc": "UPSC", "ssc": "SSC", "capf": "CAPF", "other": "Other",
}


_FIELD_LINES = [
    ("apply_start", "📅 Applications open"),
    ("apply_end", "⏳ Last date"),
    ("exam_date", "📝 Exam date"),
    ("dob_window", "🎂 Born between"),
    ("fee", "💰 Fee"),
]


def _fmt_value(value) -> str:
    if isinstance(value, tuple):
        return " – ".join(_fmt_value(v) for v in value)
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y")
    if isinstance(value, int):
        return f"₹{value}"
    return str(value)


def format_item_alert(item: Item, source: Source, enrichment: Enrichment | None = None, *,
                      follow: tuple[str, str] | None = None) -> str:
    """``follow`` = (exam family, deep-link URL): a one-tap "follow" line for channel posts."""
    emoji, label = _TYPE_LABEL.get(item.type, _TYPE_LABEL["other"])
    changes = enrichment.changes if enrichment else []
    if changes and any(c.old for c in changes):
        emoji, label = _TYPE_LABEL["corrigendum"]
    lines = [
        f"{emoji} <b>{label}</b> · {escape(_CATEGORY_LABEL.get(source.category, source.category))}",
        f"<b>{escape(item.title_norm)}</b>",
    ]
    for c in changes:
        if c.old:
            lines.append(f"🔁 <b>{escape(c.label)}: {escape(c.old)} → {escape(c.new)}</b> [p.{c.page}]")
    shown = enrichment.result.shown_fields() if enrichment and enrichment.result else {}
    changed = {c.field for c in changes if c.old}
    for key, title in _FIELD_LINES:
        if key in shown and key not in changed:
            lines.append(f"{title}: {escape(_fmt_value(shown[key].value))} [p.{shown[key].page}]")
    if shown:
        lines.append("<i>Dates read automatically from the PDF; page numbers in [ ].</i>")
    if item.page_date:
        lines.append(f"🗓️ Posted on site: {escape(item.page_date)}")
    if item.url:
        lines.append(f'🔗 <a href="{escape(item.url, quote=True)}">Official link</a> ({escape(source.host)})')
    else:
        lines.append(f'🔗 <a href="{escape(source.url, quote=True)}">{escape(source.name)}</a>')
    if enrichment and enrichment.doc:
        lines.append(f"🔐 SHA-256 <code>{enrichment.doc.sha256[:12]}…</code> · /doc {item.id}")
    if follow is not None:
        fam, url = follow
        lines.append(f'➕ <a href="{escape(url, quote=True)}">Get {escape(fam)} alerts in a DM</a>')
    if item.type_conf < 0.6:
        lines.append("<i>Type not recognised automatically — open the official link.</i>")
    lines += ["", f"<i>{escape(DISCLAIMER)}</i>"]
    return "\n".join(lines)


def format_degraded_alert(source: Source, reason: str) -> str:
    return (f"🛠️ <b>Source degraded</b>: {escape(source.id)}\n{escape(reason)}\n"
            f"{escape(source.url)}\nA snapshot was saved; check the parser.")
