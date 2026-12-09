"""Watcher cycle end-to-end against a mocked official site (no real network)."""

import asyncio
from pathlib import Path

import httpx
import respx
from sqlalchemy import func, select

from vardi.config import Source
from vardi.db.models import FetchRun, Item, SourceState, init_db, make_engine
from vardi.fetch.client import PoliteFetcher
from vardi.pipeline import run_source_once

FIXTURE = (Path(__file__).parent / "fixtures" / "html" / "sample_notices.html").read_text("utf-8")
URL = "https://portal.example.gov.in/whats-new/"
SRC = Source(id="sample", name="Sample", category="airforce", url=URL)
NEW_ROW = (
    '<tr><td>5</td><td><a href="/docs/TES_57_Notification.pdf">'
    "Notification: 10+2 Technical Entry Scheme (TES-57)</a></td><td>08.12.2026</td></tr>"
)


async def _nosleep(_s):
    return None


def _session():
    return init_db(make_engine(":memory:"))()


def _cycle(session, html, tmp_path, status=200, headers=None):
    async def go():
        with respx.mock:
            respx.get("https://portal.example.gov.in/robots.txt").respond(404)
            respx.get(URL).mock(return_value=httpx.Response(status, text=html, headers=headers or {}))
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
                return await run_source_once(f, session, SRC, snapshot_dir=tmp_path)

    return asyncio.run(go())


def test_baseline_then_new_item_then_cosmetic_change(tmp_path):
    s = _session()

    first = _cycle(s, FIXTURE, tmp_path)
    assert first.status == "ok" and first.diff.baseline and first.new_items == []
    baseline_count = s.scalar(select(func.count()).select_from(Item))
    assert baseline_count >= 4
    assert s.scalar(select(func.count()).select_from(Item).where(Item.is_baseline.is_(False))) == 0

    with_new = FIXTURE.replace("</table>", NEW_ROW + "</table>")
    second = _cycle(s, with_new, tmp_path)
    assert [i.title_norm for i in second.new_items] == ["Notification: 10+2 Technical Entry Scheme (TES-57)"]
    assert second.new_items[0].type == "notification"

    cosmetic = with_new.replace("Visitors: 987654", "Visitors: 999999").replace("NEW!", "")
    assert _cycle(s, cosmetic, tmp_path).new_items == []

    # item disappears, then comes back: never re-alerted
    assert _cycle(s, FIXTURE, tmp_path).new_items == []
    assert _cycle(s, with_new, tmp_path).new_items == []
    assert s.scalar(select(func.count()).select_from(FetchRun)) == 5


def test_classification_stored_for_corrigendum(tmp_path):
    s = _session()
    _cycle(s, FIXTURE, tmp_path)
    corr = s.scalars(select(Item).where(Item.title_norm.like("Corrigendum%"))).one()
    assert corr.type == "corrigendum" and corr.type_conf == 0.9


def test_layout_change_marks_degraded_and_saves_snapshot(tmp_path):
    s = _session()
    _cycle(s, FIXTURE, tmp_path)
    broken = "<html><body><p>Site under maintenance</p></body></html>"
    res = _cycle(s, broken, tmp_path)
    assert res.status == "degraded"
    state = s.get(SourceState, "sample")
    assert state.status == "degraded" and "0 items" in state.last_error
    assert list(tmp_path.glob("sample-*.html"))


def test_http_error_recorded(tmp_path):
    s = _session()
    res = _cycle(s, "nope", tmp_path, status=404)
    assert res.status == "error" and s.get(SourceState, "sample").status == "error"


def test_not_modified_is_cheap(tmp_path):
    s = _session()
    _cycle(s, FIXTURE, tmp_path, headers={"ETag": '"abc"'})
    assert s.get(SourceState, "sample").etag == '"abc"'
    res = _cycle(s, "", tmp_path, status=304)
    assert res.status == "not_modified" and res.new_items == []
