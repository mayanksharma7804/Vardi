"""Weekly hand-labelling of channel alerts and change-detection precision (plan §10).

Every alert the channel received is labelled by a person as:
  real       a genuinely new or changed notice worth alerting
  duplicate  the same notice alerted again (e.g. re-posted under another link)
  cosmetic   nothing changed that matters (title tweak, re-upload, page reshuffle)
Precision = real / labelled.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vardi.db.models import AlertLabel, Item, Outbox, utcnow
from vardi.eval.metrics import md_table, pct

LABELS = ("real", "duplicate", "cosmetic")


@dataclass(frozen=True)
class SentAlert:
    item_id: int
    sent_at: datetime
    source_id: str
    type: str
    title: str
    label: str | None


def sent_alerts(session: Session, *, since: datetime | None = None) -> list[SentAlert]:
    q = (select(Outbox.item_id, Outbox.sent_at, Item.source_id, Item.type, Item.title_raw, AlertLabel.label)
         .join(Item, Item.id == Outbox.item_id)
         .outerjoin(AlertLabel, AlertLabel.item_id == Outbox.item_id)
         .where(Outbox.idempotency_key.like("item:%:channel"), Outbox.sent_at.is_not(None))
         .order_by(Outbox.sent_at))
    if since is not None:
        q = q.where(Outbox.sent_at >= since)
    return [SentAlert(*row) for row in session.execute(q).all()]


def set_label(session: Session, item_id: int, label: str, note: str | None = None) -> AlertLabel:
    if label not in LABELS:
        raise ValueError(f"label must be one of {', '.join(LABELS)}")
    sent = session.scalar(select(Outbox.id).where(Outbox.idempotency_key == f"item:{item_id}:channel",
                                                 Outbox.sent_at.is_not(None)))
    if sent is None:
        raise ValueError(f"item {item_id} has no sent channel alert")
    row = session.get(AlertLabel, item_id)
    if row is None:
        row = AlertLabel(item_id=item_id, label=label, note=note)
        session.add(row)
    else:
        row.label, row.note, row.labelled_at = label, note, utcnow()
    session.flush()
    return row


def render_unlabelled(alerts: list[SentAlert]) -> str:
    todo = [a for a in alerts if a.label is None]
    if not todo:
        return "Every sent alert in this period is labelled."
    lines = [f"{len(todo)} alert(s) to label (vardi alerts label <id> real|duplicate|cosmetic):"]
    lines += [f"{a.item_id:>6}  {a.sent_at:%d %b %H:%M}  {a.source_id:14} {a.type:18} {a.title[:90]}" for a in todo]
    return "\n".join(lines)


def render_precision(alerts: list[SentAlert], days: int | None = None) -> str:
    counts = Counter(a.label for a in alerts if a.label)
    labelled = sum(counts.values())
    period = f"last {days} days" if days else "all time"
    head = f"### Change-detection precision ({period})"
    if not labelled:
        return f"{head}\n\nNo labelled alerts yet ({len(alerts)} sent)."
    table = md_table(["Alerts sent", "Labelled", "Real", "Duplicate", "Cosmetic", "Precision"],
                     [[len(alerts), labelled, counts["real"], counts["duplicate"], counts["cosmetic"],
                       pct(counts["real"] / labelled)]])
    return f"{head}\n\n{table}"


def since_days(days: int | None, now: datetime | None = None) -> datetime | None:
    return (now or utcnow()) - timedelta(days=days) if days else None
