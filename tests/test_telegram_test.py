"""`vardi telegram-test`: token check and a test message, never printing the token."""

import json

import httpx
import respx

from vardi.cli import main

TOKEN = "123456:SECRET-TOKEN"
BASE = f"https://api.telegram.org/bot{TOKEN}"


def _env(monkeypatch, **extra):
    for k in ("VARDI_BOT_TOKEN", "VARDI_ADMIN_CHAT_ID", "VARDI_CHANNEL_ID", "VARDI_BOT_USERNAME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("VARDI_BOT_TOKEN", TOKEN)
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def test_sends_to_admin_and_channel(monkeypatch, capsys):
    _env(monkeypatch, VARDI_ADMIN_CHAT_ID="111", VARDI_CHANNEL_ID="@vardi", VARDI_BOT_USERNAME="OtherBot")
    with respx.mock:
        respx.post(f"{BASE}/getMe").respond(200, json={"ok": True, "result": {"id": 9, "username": "VardiAlertsBot"}})
        sent = respx.post(f"{BASE}/sendMessage").mock(side_effect=[
            httpx.Response(200, json={"ok": True, "result": {}}),
            httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"}),
        ])
        assert main(["telegram-test", "--channel"]) == 1
    out = capsys.readouterr().out
    assert "bot: @VardiAlertsBot (id 9)" in out and "warning: VARDI_BOT_USERNAME is OtherBot" in out
    assert "admin chat (111): sent" in out and "channel (@vardi): FAILED: 400: Bad Request: chat not found" in out
    assert json.loads(sent.calls[0].request.content)["chat_id"] == "111"
    assert TOKEN not in out


def test_bad_token_and_missing_token(monkeypatch, capsys):
    _env(monkeypatch)
    with respx.mock:
        respx.post(f"{BASE}/getMe").respond(401, json={"ok": False, "description": "Unauthorized"})
        assert main(["telegram-test"]) == 1
    out = capsys.readouterr().out
    assert "token check failed: 401: Unauthorized" in out and TOKEN not in out
    monkeypatch.delenv("VARDI_BOT_TOKEN")
    assert main(["telegram-test"]) == 1


def test_admin_not_configured_is_skipped(monkeypatch, capsys):
    _env(monkeypatch)
    with respx.mock:
        respx.post(f"{BASE}/getMe").respond(200, json={"ok": True, "result": {"id": 9, "username": "VardiAlertsBot"}})
        assert main(["telegram-test"]) == 0
    assert "admin chat: not configured, skipped" in capsys.readouterr().out
