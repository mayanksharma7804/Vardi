"""One broken source must not stop the watcher (or make systemd restart it in a loop)."""

import asyncio

import httpx
import respx

from vardi import pipeline, worker
from vardi.config import Source
from vardi.db.models import SourceState, init_db, make_engine
from vardi.fetch.client import PoliteFetcher
from vardi.pipeline import CycleResult, run_source_once
from vardi.settings import Settings

URL = "https://portal.example.gov.in/whats-new/"
SRC = Source(id="sample", name="Sample", category="airforce", url=URL)
OTHER = Source(id="other", name="Other", category="army", url="https://other.example.gov.in/news/")


async def _nosleep(_s):
    return None


def _session():
    return init_db(make_engine(":memory:"))()


def _run(session, side_effect=None, html="<html></html>"):
    async def go():
        with respx.mock:
            respx.get("https://portal.example.gov.in/robots.txt").respond(404)
            route = respx.get(URL)
            if side_effect is not None:
                route.mock(side_effect=side_effect)
            else:
                route.respond(200, text=html)
            async with PoliteFetcher(sleep=_nosleep, min_gap_s=0, retries=0) as f:
                return await run_source_once(f, session, SRC, snapshot_dir=None)

    return asyncio.run(go())


def test_redirect_loop_marks_the_source_not_the_worker():
    s = _session()
    r = _run(s, side_effect=httpx.TooManyRedirects("Exceeded maximum allowed redirects."))
    assert r.status == "error" and r.error.startswith("TooManyRedirects")
    st = s.get(SourceState, "sample")
    assert st.status == "error" and st.last_error.startswith("TooManyRedirects")


def test_parser_crash_marks_the_source(monkeypatch):
    def boom(*a, **k):
        raise ValueError("unexpected markup")

    monkeypatch.setattr(pipeline, "parse_page", boom)
    s = _session()
    r = _run(s)
    assert r.status == "error" and r.error == "parser failed: ValueError: unexpected markup"
    assert s.get(SourceState, "sample").status == "error"


def test_run_cycle_survives_one_failing_source(monkeypatch):
    async def fake(fetcher, session, source, **kw):
        if source.id == "sample":
            raise RuntimeError("something unforeseen")
        return CycleResult(source.id, "ok", [])

    monkeypatch.setattr(worker, "run_source_once", fake)
    s = _session()

    async def go():
        async with PoliteFetcher(sleep=_nosleep, min_gap_s=0) as f:
            return await worker.run_cycle(s, f, [SRC, OTHER], Settings(), None)

    results = asyncio.run(go())
    assert [(r.source_id, r.status) for r in results] == [("sample", "error"), ("other", "ok")]
    assert results[0].error == "RuntimeError: something unforeseen"
