"""Integration test against a real local HTTP server on 127.0.0.1:8011 (PLAN §14.2).

No mocks of the network layer: the polite fetcher, robots.txt, conditional GET, PDF
download, Telegram client and outbox all talk HTTP to a fake official site and a fake
Telegram API served by the same local server. Nothing leaves the machine.
"""

import asyncio
import hashlib
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pdfgen import make_pdf
from sqlalchemy import select

from vardi.config import Source
from vardi.db.models import FetchRun, init_db, make_engine
from vardi.exams.facts import history
from vardi.fetch.client import PoliteFetcher
from vardi.lists.store import find_everywhere
from vardi.notify.telegram import TelegramClient
from vardi.settings import Settings
from vardi.users.store import subscribe, watch_roll
from vardi.worker import run_cycle

HOST, PORT = "127.0.0.1", 8011  # plan: fake-site test server on 8011, never 8000
BASE = f"http://{HOST}:{PORT}"

PAGE = """<html><body><h2>What's New</h2><table>
<tr><th>S.No</th><th>Notice</th><th>Date</th></tr>
<tr><td>1</td><td><a href="/docs/old-1.pdf">Old notice about canteen tender</a></td><td>01.11.2026</td></tr>
<tr><td>2</td><td><a href="/docs/old-2.pdf">Old notice about holiday list</a></td><td>02.11.2026</td></tr>
{rows}</table></body></html>"""
NOTIF = ('<tr><td>3</td><td><a href="/docs/notif.pdf">AFCAT 01/2027 Notification for courses '
         'commencing Jan 2028</a></td><td>01.12.2026</td></tr>')
CORR = ('<tr><td>4</td><td><a href="/docs/corr.pdf">Corrigendum: AFCAT 01/2027 last date extended</a>'
        '</td><td>28.12.2026</td></tr>')
MERIT = ('<tr><td>5</td><td><a href="/docs/merit.pdf">AFCAT 01/2027 Merit List for courses commencing '
         'Jan 2028</a></td><td>10.12.2026</td></tr>')
PDFS = {
    "/docs/notif.pdf": make_pdf([["AFCAT 01/2027 (test document)",
                                  "Online registration will open on 01 Dec 2026.",
                                  "Online registration will close on 30 Dec 2026."]]),
    "/docs/corr.pdf": make_pdf([["Corrigendum (test document)",
                                 "The last date for online registration is extended to 06 Jan 2027."]]),
    "/docs/merit.pdf": make_pdf([["AFCAT 01/2027 merit list (test document) - 2 candidates",
                                  "S.No  Roll No   Name                 Total",
                                  "1  2701234  TEST CANDIDATE ONE   451",
                                  "2  2705551  A. B. SAMPLE         430"]]),
}


class FakeWorld:
    def __init__(self):
        self.rows = ""
        self.sent: list[dict] = []
        self.conditional_hits = 0

    def page(self) -> bytes:
        return PAGE.format(rows=self.rows).encode()


def _handler(world: FakeWorld):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/robots.txt":
                self._send(200, b"User-agent: *\nDisallow: /private/\n", "text/plain")
            elif self.path == "/whats-new/":
                body = world.page()
                etag = '"' + hashlib.sha1(body).hexdigest() + '"'
                if self.headers.get("If-None-Match") == etag:
                    world.conditional_hits += 1
                    self._send(304, headers={"ETag": etag})
                else:
                    self._send(200, body, headers={"ETag": etag})
            elif self.path in PDFS:
                self._send(200, PDFS[self.path], "application/pdf")
            else:
                self._send(404, b"not found")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/tg/botTEST:TOKEN/sendMessage":
                world.sent.append(payload)
                self._send(200, json.dumps({"ok": True, "result": {}}).encode(), "application/json")
            else:
                self._send(404, b"{}", "application/json")

    return Handler


@pytest.fixture
def world():
    with socket.socket() as probe:
        if probe.connect_ex((HOST, PORT)) == 0:
            pytest.skip(f"port {PORT} is busy")
    w = FakeWorld()
    server = ThreadingHTTPServer((HOST, PORT), _handler(w))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield w
    server.shutdown()
    server.server_close()


async def _nosleep(_s):
    return None


def test_full_flow_over_real_http(world, tmp_path):
    make = init_db(make_engine(tmp_path / "fake.db"))
    s = make()
    source = Source(id="fake", name="Fake Air Force portal", category="airforce", url=f"{BASE}/whats-new/")
    settings = Settings(bot_token="TEST:TOKEN", channel_id="@VardiTest")
    subscribe(s, 77, "afcat")
    watch_roll(s, 77, "afcat-2027-1", "2705551")
    s.commit()

    def cycle():
        async def go():
            tg = TelegramClient("TEST:TOKEN", api_base=f"{BASE}/tg")
            try:
                async with PoliteFetcher(min_gap_s=0, sleep=_nosleep) as f:
                    return await run_cycle(s, f, [source], settings, tg, docs_dir=tmp_path / "docs")
            finally:
                await tg.aclose()
        return asyncio.run(go())[0]

    def texts_for(chat):
        return [m["text"] for m in world.sent if str(m["chat_id"]) == chat]

    # 1. baseline: existing notices are stored, nothing is sent
    assert cycle().status == "ok" and world.sent == []

    # 2. unchanged page: conditional GET answered with 304
    cycle()
    assert world.conditional_hits == 1 and world.sent == []

    # 3. a new notification: one channel alert and one subscriber DM, with extracted dates
    world.rows = NOTIF
    cycle()
    assert len(texts_for("@VardiTest")) == 1 and len(texts_for("77")) == 1
    assert "Last date: 30 Dec 2026 [p.1]" in texts_for("@VardiTest")[0]

    # 4. corrigendum: a diff alert and a new fact version
    world.rows = NOTIF + CORR
    cycle()
    assert "Last date: 30 Dec 2026 → 06 Jan 2027" in texts_for("@VardiTest")[-1]
    assert history(s, "afcat-2027-1", "apply_end") == ["30 Dec 2026", "06 Jan 2027"]

    # 5. merit list: stored, the roll-number watcher is told, /find works
    world.rows = NOTIF + CORR + MERIT
    cycle()
    assert any(t.startswith("🎉 Roll no 2705551 is in the merit list") for t in texts_for("77"))
    assert [h.name for h in find_everywhere(s, "2701234")] == ["TEST CANDIDATE ONE"]

    runs = s.scalars(select(FetchRun).where(FetchRun.source_id == "fake")).all()
    assert len(runs) == 5 and all(r.error is None for r in runs)
