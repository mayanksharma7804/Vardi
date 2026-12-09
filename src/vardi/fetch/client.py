"""Polite HTTP fetcher for official sites.

Rules (see PLAN.md §5.1):
- respect robots.txt;
- at most one request per host at a time, with a minimum gap between requests;
- conditional GET (ETag / If-Modified-Since) so unchanged pages cost almost nothing;
- retries with exponential backoff on network errors and 5xx/429;
- strict TLS: certificate verification is never disabled;
- size cap so a misbehaving server cannot fill the disk.
"""

from __future__ import annotations

import asyncio
import time
import urllib.robotparser
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlsplit

import httpx

from vardi import __version__

USER_AGENT = f"VardiBot/{__version__} (+https://github.com/mayanksharma7804/Vardi)"
DEFAULT_MIN_GAP_S = 5.0
DEFAULT_MAX_BYTES = 25 * 1024 * 1024
RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchError(Exception):
    pass


class RobotsDisallowed(FetchError):
    pass


@dataclass
class FetchResult:
    url: str
    status: int
    content: bytes
    headers: dict[str, str]
    elapsed_ms: int
    not_modified: bool = False

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")

    def text(self) -> str:
        ctype = self.headers.get("content-type", "")
        charset = "utf-8"
        if "charset=" in ctype:
            charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


@dataclass
class _HostState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_request: float = 0.0
    robots: urllib.robotparser.RobotFileParser | None = None
    robots_checked: bool = False


class PoliteFetcher:
    def __init__(
        self,
        *,
        min_gap_s: float = DEFAULT_MIN_GAP_S,
        max_bytes: int = DEFAULT_MAX_BYTES,
        retries: int = 3,
        backoff_s: float = 2.0,
        timeout_s: float = 30.0,
        respect_robots: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep=asyncio.sleep,
    ) -> None:
        self.min_gap_s = min_gap_s
        self.max_bytes = max_bytes
        self.retries = retries
        self.backoff_s = backoff_s
        self.respect_robots = respect_robots
        self._sleep = sleep
        self._hosts: dict[str, _HostState] = {}
        self._client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"},
            timeout=timeout_s,
            follow_redirects=True,
            verify=True,  # never disabled; broken chains get a per-source CA bundle instead
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _host(self, url: str) -> _HostState:
        host = (urlsplit(url).hostname or "").lower()
        return self._hosts.setdefault(host, _HostState())

    async def _wait_turn(self, state: _HostState) -> None:
        gap = time.monotonic() - state.last_request
        if state.last_request and gap < self.min_gap_s:
            await self._sleep(self.min_gap_s - gap)

    async def _robots_allows(self, url: str, state: _HostState) -> bool:
        if not self.respect_robots:
            return True
        if not state.robots_checked:
            state.robots_checked = True
            parts = urlsplit(url)
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            try:
                await self._wait_turn(state)
                resp = await self._client.get(robots_url)
                state.last_request = time.monotonic()
                if resp.status_code == 200:
                    rp = urllib.robotparser.RobotFileParser()
                    rp.parse(resp.text.splitlines())
                    state.robots = rp
            except httpx.HTTPError:
                state.robots = None  # unreachable robots.txt: treat as allow-all
        return state.robots is None or state.robots.can_fetch(USER_AGENT, url)

    async def fetch(self, url: str, *, etag: str | None = None,
                    last_modified: str | None = None) -> FetchResult:
        state = self._host(url)
        async with state.lock:
            if not await self._robots_allows(url, state):
                raise RobotsDisallowed(f"robots.txt disallows {url}")
            headers: dict[str, str] = {}
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified
            last_exc: Exception | None = None
            for attempt in range(self.retries + 1):
                await self._wait_turn(state)
                started = time.monotonic()
                try:
                    result = await self._get(url, headers)
                except (httpx.TransportError, FetchError) as exc:
                    if isinstance(exc, FetchError) and "too large" in str(exc):
                        raise
                    last_exc = exc
                    result = None
                finally:
                    state.last_request = time.monotonic()
                if result is not None:
                    result.elapsed_ms = int((time.monotonic() - started) * 1000)
                    if result.status not in RETRY_STATUSES:
                        return result
                    last_exc = FetchError(f"HTTP {result.status} for {url}")
                if attempt < self.retries:
                    await self._sleep(self.backoff_s * (2 ** attempt))
            raise FetchError(f"giving up on {url}: {last_exc}") from last_exc

    async def _get(self, url: str, headers: dict[str, str]) -> FetchResult:
        async with self._client.stream("GET", url, headers=headers) as resp:
            declared = int(resp.headers.get("content-length") or 0)
            if declared > self.max_bytes:
                raise FetchError(f"response too large ({declared} bytes) for {url}")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > self.max_bytes:
                    raise FetchError(f"response too large (>{self.max_bytes} bytes) for {url}")
                chunks.append(chunk)
            return FetchResult(
                url=str(resp.url),
                status=resp.status_code,
                content=b"".join(chunks),
                headers={k.lower(): v for k, v in resp.headers.items()},
                elapsed_ms=0,
                not_modified=resp.status_code == 304,
            )
