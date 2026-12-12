"""One watcher cycle for a source: fetch → parse → diff → store."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from vardi.config import Source
from vardi.db.models import FetchRun, Item, utcnow
from vardi.detect.differ import DiffResult, apply_diff, get_state
from vardi.fetch.client import FetchError, PoliteFetcher
from vardi.parse.parsers import parse_page

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "data" / "snapshots"

log = logging.getLogger("vardi.pipeline")


@dataclass
class CycleResult:
    source_id: str
    status: str  # ok | not_modified | degraded | error
    new_items: list[Item]
    diff: DiffResult | None = None
    error: str | None = None


async def run_source_once(fetcher: PoliteFetcher, session: Session, source: Source,
                          *, use_conditional: bool = True,
                          snapshot_dir: Path | None | str = "default") -> CycleResult:
    """One fetch → parse → diff cycle. ``snapshot_dir=None`` disables HTML snapshots;
    the default is resolved at call time so tests can redirect it."""
    if snapshot_dir == "default":
        snapshot_dir = SNAPSHOT_DIR
    state = get_state(session, source.id)
    run = FetchRun(source_id=source.id, started_at=utcnow())
    session.add(run)
    try:
        res = await fetcher.fetch(
            source.url,
            etag=state.etag if use_conditional else None,
            last_modified=state.last_modified if use_conditional else None,
        )
    except (FetchError, httpx.HTTPError) as exc:  # httpx: e.g. a redirect loop or a bad encoding
        msg = str(exc) if isinstance(exc, FetchError) else f"{type(exc).__name__}: {exc}"
        run.error = state.last_error = msg[:500]
        state.status = "error"
        session.commit()
        return CycleResult(source.id, "error", [], error=run.error)

    run.http_status, run.bytes, run.duration_ms = res.status, len(res.content), res.elapsed_ms
    if res.not_modified:
        state.last_success_at = utcnow()
        run.items_parsed = run.new_items = 0
        session.commit()
        return CycleResult(source.id, "not_modified", [])
    if res.status >= 400:
        run.error = state.last_error = f"HTTP {res.status}"
        state.status = "error"
        session.commit()
        return CycleResult(source.id, "error", [], error=run.error)

    try:
        html = res.text()
        parsed = parse_page(html, res.url, source)
    except Exception as exc:  # odd HTML or charset must mark this source, not stop the watcher
        log.exception("parsing %s failed", source.id)
        run.error = state.last_error = f"parser failed: {type(exc).__name__}: {exc}"[:500]
        state.status = "error"
        session.commit()
        return CycleResult(source.id, "error", [], error=run.error)
    diff = apply_diff(session, source.id, parsed.items)
    run.items_parsed, run.new_items, run.parser_used = len(parsed.items), len(diff.new_items), parsed.parser_used
    state.etag, state.last_modified = res.etag, res.last_modified
    state.last_success_at = utcnow()
    state.last_error = diff.suspicious or (parsed.warnings[0] if parsed.warnings else None)
    if (diff.suspicious or parsed.fell_back) and snapshot_dir is not None:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        (snapshot_dir / f"{source.id}-{stamp}.html").write_text(html, encoding="utf-8")
        state.status = "degraded"
    session.commit()
    status = "degraded" if state.status == "degraded" else "ok"
    return CycleResult(source.id, status, diff.new_items, diff=diff)
