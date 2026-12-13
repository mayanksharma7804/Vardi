"""Store parsed result/merit lists, look up roll numbers (/find), and DM watchers (/myroll).

Wording rule: a match is "found in our reading"; a miss is never "you failed",
because the parse may have missed a row. Partial lists always carry a warning.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.classify.rules import DocType
from vardi.db.models import Item, ListRow, ResultList
from vardi.lists.rows import ListResult, find_roll
from vardi.notify.outbox import enqueue
from vardi.users.store import rolls_for_exam

LIST_KINDS = frozenset({
    DocType.WRITTEN_RESULT, DocType.SSB_CALLUP, DocType.FINAL_RESULT,
    DocType.MARKS, DocType.FINAL_SELECTION,
})
KIND_LABEL = {
    DocType.WRITTEN_RESULT: "the written result",
    DocType.SSB_CALLUP: "the SSB call-up list",
    DocType.FINAL_RESULT: "the merit list / final result",
    DocType.MARKS: "the marks of recommended candidates",
    DocType.FINAL_SELECTION: "the final selection / joining list",
}
FOOTER = "⚠️ Vardi is unofficial. Always confirm in the official PDF."


def list_name(kind: str, exam_key: str | None) -> str:
    label = KIND_LABEL.get(DocType(kind), "the list")
    return f"{label} ({exam_key})" if exam_key else label


def save_list(session: Session, item: Item, res: ListResult, *, course: str | None = None) -> ResultList:
    """Store a parsed list once per item (re-runs return the existing row)."""
    existing = session.scalars(select(ResultList).where(ResultList.item_id == item.id)).one_or_none()
    if existing is not None:
        return existing
    status = "unreadable" if not res.rows else res.status
    rl = ResultList(item_id=item.id, exam_key=item.exam_key, kind=item.type,
                    document_sha256=item.document_sha256, stated_total=res.stated_total,
                    parsed_total=len(res.rows), status=status,
                    problems="; ".join(res.problems) or None, course=course)
    session.add(rl)
    session.flush()
    session.add_all(ListRow(list_id=rl.id, serial=r.serial, roll=r.roll.upper(), name=r.name,
                            numbers=json.dumps(list(r.numbers)), page=r.page) for r in res.rows)
    session.flush()
    return rl


@dataclass(frozen=True)
class Hit:
    exam_key: str | None
    kind: str
    name: str
    page: int
    serial: int | None
    url: str | None
    partial: bool
    course: str | None = None

    def render(self, roll: str) -> str:
        where = list_name(self.kind, self.exam_key) + (f", {self.course}" if self.course else "")
        msg = f"✅ Roll no {roll} is in {where}" + (f": {self.name}" if self.name else "") + f", page {self.page}"
        if self.serial is not None:
            msg += f", S.No {self.serial}"
        if self.partial:
            msg += "\n(warning: this list was only partly read; confirm in the official PDF)"
        if self.url:
            msg += f"\nOfficial PDF: {self.url}"
        return msg


def find_everywhere(session: Session, roll: str) -> list[Hit]:
    """All stored lists containing this roll number, newest first (for /find)."""
    roll = roll.strip().upper()
    q = (select(ListRow, ResultList, Item)
         .join(ResultList, ListRow.list_id == ResultList.id)
         .join(Item, ResultList.item_id == Item.id)
         .where(ListRow.roll == roll)
         .order_by(ResultList.id.desc()))
    return [Hit(rl.exam_key, rl.kind, row.name, row.page, row.serial, item.url, rl.status != "ok", rl.course)
            for row, rl, item in session.execute(q)]


def render_find(roll: str, hits: list[Hit]) -> str:
    if not hits:
        return (f"Roll no {roll.strip().upper()} was not found in any list Vardi has read so far.\n"
                "That does not mean you are not in it: check the official PDF yourself.\n" + FOOTER)
    return "\n\n".join(h.render(roll.strip().upper()) for h in hits) + "\n" + FOOTER


def notify_watchers(session: Session, item: Item, rl: ResultList, res: ListResult) -> int:
    """DM every user watching a roll number for this exam cycle (/myroll)."""
    if not item.exam_key:
        return 0
    name = list_name(item.type, item.exam_key) + (f", {rl.course}" if rl.course else "")
    queued = 0
    for uid, roll in rolls_for_exam(session, item.exam_key):
        if rl.status == "unreadable":
            text = (f"📄 {name[0].upper() + name[1:]} is out, but Vardi could not read it "
                    "(it may be a scanned PDF). Please check the official PDF for your roll number.")
        else:
            lookup = find_roll(res, roll, name)
            text = ("🎉 " if lookup.found else "🔎 ") + lookup.message
        if item.url:
            text += f"\nOfficial PDF: {item.url}"
        text += "\n" + FOOTER
        # outbox messages are sent with parse_mode=HTML; names can contain & or <
        queued += enqueue(session, key=f"roll:{item.id}:{uid}", chat_id=str(uid), kind="roll",
                          text=escape(text, quote=False), item_id=item.id)
    return queued
