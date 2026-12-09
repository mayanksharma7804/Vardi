"""Telegram message formatting (HTML parse mode)."""

from __future__ import annotations

from html import escape

from vardi.config import Source
from vardi.db.models import Item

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


def format_item_alert(item: Item, source: Source) -> str:
    emoji, label = _TYPE_LABEL.get(item.type, _TYPE_LABEL["other"])
    lines = [
        f"{emoji} <b>{label}</b> · {escape(_CATEGORY_LABEL.get(source.category, source.category))}",
        f"<b>{escape(item.title_norm)}</b>",
    ]
    if item.page_date:
        lines.append(f"🗓️ Posted on site: {escape(item.page_date)}")
    if item.url:
        lines.append(f'🔗 <a href="{escape(item.url, quote=True)}">Official link</a> ({escape(source.host)})')
    else:
        lines.append(f'🔗 <a href="{escape(source.url, quote=True)}">{escape(source.name)}</a>')
    if item.type_conf < 0.6:
        lines.append("<i>Type not recognised automatically — open the official link.</i>")
    lines += ["", f"<i>{escape(DISCLAIMER)}</i>"]
    return "\n".join(lines)


def format_degraded_alert(source: Source, reason: str) -> str:
    return (f"🛠️ <b>Source degraded</b>: {escape(source.id)}\n{escape(reason)}\n"
            f"{escape(source.url)}\nA snapshot was saved; check the parser.")
