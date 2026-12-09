import asyncio

import httpx
import pytest
import respx

from vardi.fetch.client import FetchError, PoliteFetcher, RobotsDisallowed


class FakeSleep:
    def __init__(self):
        self.calls: list[float] = []

    async def __call__(self, s: float):
        self.calls.append(s)


def run(coro):
    return asyncio.run(coro)


@respx.mock
def test_robots_disallow_blocks_fetch():
    respx.get("https://a.gov.in/robots.txt").respond(200, text="User-agent: *\nDisallow: /private/\n")
    respx.get("https://a.gov.in/private/x").respond(200, text="secret")

    async def go():
        async with PoliteFetcher(sleep=FakeSleep()) as f:
            with pytest.raises(RobotsDisallowed):
                await f.fetch("https://a.gov.in/private/x")

    run(go())


@respx.mock
def test_conditional_get_sends_validators_and_reports_304():
    respx.get("https://a.gov.in/robots.txt").respond(404)
    route = respx.get("https://a.gov.in/news").respond(304, headers={"ETag": '"v1"'})

    async def go():
        async with PoliteFetcher(sleep=FakeSleep()) as f:
            res = await f.fetch("https://a.gov.in/news", etag='"v1"', last_modified="Tue, 01 Dec 2026 10:00:00 GMT")
            assert res.not_modified and res.status == 304
            req = route.calls.last.request
            assert req.headers["If-None-Match"] == '"v1"'
            assert req.headers["If-Modified-Since"].startswith("Tue")
            assert "VardiBot" in req.headers["User-Agent"]

    run(go())


@respx.mock
def test_retries_with_backoff_then_succeeds():
    respx.get("https://a.gov.in/robots.txt").respond(404)
    respx.get("https://a.gov.in/news").mock(
        side_effect=[httpx.Response(503), httpx.ConnectError("boom"), httpx.Response(200, text="ok")]
    )
    sleep = FakeSleep()

    async def go():
        async with PoliteFetcher(sleep=sleep, min_gap_s=0) as f:
            res = await f.fetch("https://a.gov.in/news")
            assert res.status == 200 and res.text() == "ok"

    run(go())
    assert sleep.calls == [2.0, 4.0]


@respx.mock
def test_gives_up_after_retries():
    respx.get("https://a.gov.in/robots.txt").respond(404)
    respx.get("https://a.gov.in/news").respond(502)

    async def go():
        async with PoliteFetcher(sleep=FakeSleep(), retries=1, min_gap_s=0) as f:
            with pytest.raises(FetchError):
                await f.fetch("https://a.gov.in/news")

    run(go())


@respx.mock
def test_size_cap():
    respx.get("https://a.gov.in/robots.txt").respond(404)
    respx.get("https://a.gov.in/big.pdf").respond(200, content=b"x" * 2048)

    async def go():
        async with PoliteFetcher(sleep=FakeSleep(), max_bytes=1024) as f:
            with pytest.raises(FetchError, match="too large"):
                await f.fetch("https://a.gov.in/big.pdf")

    run(go())


@respx.mock
def test_min_gap_between_requests_to_same_host():
    respx.get("https://a.gov.in/robots.txt").respond(404)
    respx.get("https://a.gov.in/1").respond(200)
    respx.get("https://a.gov.in/2").respond(200)
    sleep = FakeSleep()

    async def go():
        async with PoliteFetcher(sleep=sleep, min_gap_s=5) as f:
            await f.fetch("https://a.gov.in/1")
            await f.fetch("https://a.gov.in/2")

    run(go())
    # robots.txt, then /1, then /2: each later request waits for the gap
    assert len(sleep.calls) == 2 and all(0 < s <= 5 for s in sleep.calls)
