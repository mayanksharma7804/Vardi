"""Latency: how fast alerts go out, and who was first compared with other channels.

* Detection latency: the PDF's HTTP ``Last-Modified`` (≈ when it was uploaded) to the
  item's ``first_seen_at``. Without that header the PDF's own CreationDate is used; it is
  set when the file is written, before upload, so it is an upper bound. Gaps over a week,
  or negative ones, are not an upload time (an old file re-linked, a server clock) and
  are left out.
* Pipeline latency: an item's ``first_seen_at`` to its channel alert's ``sent_at``.
* Competitive latency: another channel's post time (logged by hand with
  ``vardi competitor``) minus our channel alert's ``sent_at``. Positive = Vardi was first.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from vardi.db.models import CompetitorPost, Document, Item, Outbox
from vardi.eval.metrics import md_table, pct


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) of a non-empty list."""
    s = sorted(values)
    return s[max(0, math.ceil(q / 100 * len(s)) - 1)]


def median(values: list[float]) -> float:
    s = sorted(values)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def _channel_sends(session: Session, since: datetime | None = None) -> dict[int, datetime]:
    q = select(Outbox.item_id, Outbox.sent_at).where(
        Outbox.idempotency_key.like("item:%:channel"), Outbox.sent_at.is_not(None), Outbox.item_id.is_not(None))
    if since is not None:
        q = q.where(Outbox.sent_at >= since)
    rows = session.execute(q).all()
    return {item_id: _utc(sent) for item_id, sent in rows}


def pipeline_latency(session: Session, since: datetime | None = None) -> list[float]:
    """Seconds from first seen to sent on the channel, one value per alerted item
    (only alerts sent since ``since``, if given)."""
    sends = _channel_sends(session, since)
    if not sends:
        return []
    items = session.execute(select(Item.id, Item.first_seen_at).where(Item.id.in_(list(sends)))).all()
    return [max(0.0, (sends[i] - _utc(seen)).total_seconds()) for i, seen in items]


MAX_DETECTION = timedelta(days=7)


@dataclass
class Detection:
    seconds: list[float] = field(default_factory=list)
    skipped: int = 0
    from_header: int = 0
    from_pdf: int = 0  # CreationDate fallbacks: upper bounds


def _upload_time(header: str | None, created: datetime | None) -> tuple[datetime | None, str]:
    if header:
        try:
            return _utc(parsedate_to_datetime(header)), "header"
        except (TypeError, ValueError):
            pass
    if created is not None:
        return _utc(created), "pdf"
    return None, ""


def detection_latency(session: Session) -> Detection:
    """Seconds from upload to first seen, which estimate was used, and how many were left out."""
    rows = session.execute(
        select(Item.first_seen_at, Document.http_last_modified, Document.pdf_created)
        .join(Document, Document.sha256 == Item.document_sha256)
        .where(Item.is_baseline.is_(False),
               or_(Document.http_last_modified.is_not(None), Document.pdf_created.is_not(None)))
    ).all()
    det = Detection()
    for seen, header, created in rows:
        uploaded, basis = _upload_time(header, created)
        gap = _utc(seen) - uploaded if uploaded else None
        if gap is None or not timedelta(0) <= gap <= MAX_DETECTION:
            det.skipped += 1
            continue
        det.seconds.append(gap.total_seconds())
        if basis == "header":
            det.from_header += 1
        else:
            det.from_pdf += 1
    return det


def log_competitor(session: Session, channel: str, item_id: int, posted_at: datetime,
                   note: str | None = None) -> CompetitorPost:
    """Record (or correct) when ``channel`` posted the notice behind ``item_id``."""
    if session.get(Item, item_id) is None:
        raise ValueError(f"no item {item_id}")
    if posted_at.tzinfo is None:
        raise ValueError("posted_at needs a timezone")
    posted_at = posted_at.astimezone(UTC)  # SQLite keeps the wall time and drops the zone
    channel = channel.strip()
    post = session.scalar(select(CompetitorPost).where(CompetitorPost.channel == channel,
                                                       CompetitorPost.item_id == item_id))
    if post is None:
        post = CompetitorPost(channel=channel, item_id=item_id, posted_at=posted_at, note=note)
        session.add(post)
    else:
        post.posted_at, post.note = posted_at, note
    session.flush()
    return post


def competitor_leads(session: Session) -> dict[str, list[float]]:
    """Per channel: minutes by which Vardi was ahead (negative = behind)."""
    sends = _channel_sends(session)
    out: dict[str, list[float]] = defaultdict(list)
    for p in session.scalars(select(CompetitorPost)):
        if p.item_id in sends:
            out[p.channel].append((_utc(p.posted_at) - sends[p.item_id]).total_seconds() / 60)
    return dict(out)


def dur(seconds: float) -> str:
    if abs(seconds) < 90:
        return f"{seconds:.0f} s"
    if abs(seconds) < 90 * 60:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} h"


def render_latency(session: Session) -> str:
    lines = ["### Latency"]
    found = detection_latency(session)
    det, skipped = found.seconds, found.skipped
    if det:
        lines += ["", md_table(["Notices", "p50", "p95", "Max"],
                               [[len(det), dur(percentile(det, 50)), dur(percentile(det, 95)), dur(max(det))]])]
        basis = "its HTTP Last-Modified"
        if found.from_pdf:
            basis += (f" ({found.from_pdf} from the PDF's creation date instead, an upper bound)"
                      if found.from_header else " (here the PDF's creation date, an upper bound)")
        lines.append(f"(PDF uploaded, per {basis} → first seen by Vardi"
                     + (f"; {skipped} left out as not an upload time)" if skipped else ")"))
    lat = pipeline_latency(session)
    if lat:
        lines += ["", md_table(["Alerts sent", "p50", "p95", "Max"],
                               [[len(lat), dur(percentile(lat, 50)), dur(percentile(lat, 95)), dur(max(lat))]])]
        lines.append("(first seen on the official site → posted on the channel)")
    else:
        lines += ["", "No channel alerts sent yet."]
    leads = competitor_leads(session)
    if leads:
        rows = [[ch, len(v), f"{median(v):+.0f} min", pct(sum(x > 0 for x in v) / len(v))]
                for ch, v in sorted(leads.items())]
        lines += ["", md_table(["Channel", "Notices compared", "Median lead", "Vardi first"], rows),
                  "(lead = their post time − our alert time; positive means Vardi was first)"]
    else:
        lines += ["", "No competitor posts logged yet (`vardi competitor`)."]
    return "\n".join(lines)
