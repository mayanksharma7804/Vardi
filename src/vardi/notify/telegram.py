"""Minimal Telegram Bot API client: send messages and long-poll for updates."""

from __future__ import annotations

import httpx

API = "https://api.telegram.org"


class TelegramError(Exception):
    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, *, transport: httpx.AsyncBaseTransport | None = None,
                 api_base: str = API):
        if not token:
            raise ValueError("Telegram bot token is empty (set VARDI_BOT_TOKEN)")
        self._base = f"{api_base.rstrip('/')}/bot{token}"  # api_base: a fake server in tests
        self._file_base = f"{api_base.rstrip('/')}/file/bot{token}"
        self._client = httpx.AsyncClient(timeout=20, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get_me(self) -> dict:
        """The bot's own account (checks that the token works)."""
        return await self._call("getMe", {})

    async def send_message(self, chat_id: str, text: str) -> dict:
        return await self._call("sendMessage", {
            "chat_id": chat_id, "text": text, "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })

    async def get_updates(self, offset: int | None, *, timeout_s: int = 30) -> list[dict]:
        """Long-poll for new messages (only "message" updates are requested)."""
        payload = {"timeout": timeout_s, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        return await self._call("getUpdates", payload, timeout=timeout_s + 10)

    async def send_document(self, chat_id: str, *, caption: str, file_id: str | None = None,
                            data: bytes | None = None, filename: str = "document.pdf") -> dict:
        """Send a PDF by cached ``file_id`` (no upload) or upload ``data`` once."""
        base = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
        if file_id:
            return await self._call("sendDocument", {**base, "document": file_id})
        if data is None:
            raise ValueError("need file_id or data")
        return await self._call("sendDocument", base,
                                files={"document": (filename, data, "application/pdf")}, timeout=120)

    async def download_file(self, file_id: str, *, max_bytes: int) -> bytes:
        """A file a user sent to the bot (getFile, then download). Size-capped."""
        info = await self._call("getFile", {"file_id": file_id})
        if (info.get("file_size") or 0) > max_bytes or not info.get("file_path"):
            raise TelegramError("file too large or not downloadable")
        try:
            resp = await self._client.get(f"{self._file_base}/{info['file_path']}", timeout=60)
        except httpx.HTTPError as exc:
            raise TelegramError(f"network error: {exc.__class__.__name__}") from exc
        if resp.status_code != 200 or len(resp.content) > max_bytes:
            raise TelegramError(f"file download failed: HTTP {resp.status_code}")
        return resp.content

    async def set_my_commands(self, commands: list[tuple[str, str]]) -> bool:
        """The command menu users see in Telegram: (command without "/", description)."""
        return await self._call("setMyCommands", {
            "commands": [{"command": c, "description": d} for c, d in commands]})

    async def _call(self, method: str, payload: dict, *, files: dict | None = None,
                    timeout: float | None = None) -> dict | list:
        # multipart (form fields + file) for uploads, JSON otherwise
        body = {"data": payload, "files": files} if files else {"json": payload}
        try:
            resp = await self._client.post(f"{self._base}/{method}", **body,
                                           timeout=timeout or self._client.timeout)
        except httpx.HTTPError as exc:
            raise TelegramError(f"network error: {exc.__class__.__name__}") from exc
        try:
            data = resp.json()
        except ValueError:
            raise TelegramError(f"HTTP {resp.status_code}, non-JSON body") from None
        if not data.get("ok"):
            retry = (data.get("parameters") or {}).get("retry_after")
            # Never include the token-bearing URL in errors or logs.
            raise TelegramError(f"{resp.status_code}: {data.get('description', 'error')}", retry)
        return data["result"]
