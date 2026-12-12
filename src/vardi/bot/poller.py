"""Long-polling loop for the bot (`vardi bot`). No webhook, so no open port is needed."""

from __future__ import annotations

import asyncio
import logging
from html import escape
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from vardi.bot.commands import MENU, BotContext, DocReply, handle
from vardi.db.models import Document
from vardi.docs.store import sha256_bytes
from vardi.notify.telegram import TelegramClient, TelegramError

log = logging.getLogger("vardi.bot")
MAX_TEXT = 4096


def reply_for(session: Session, update: dict, ctx: BotContext) -> tuple[int, str | DocReply] | None:
    """(chat id, reply) for one update, or None if the bot should ignore it."""
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    text = msg.get("text")
    # Private chats only: personal data (/mydata, /myroll) must never be posted in a group.
    if chat.get("type") != "private" or not text or sender.get("is_bot") or "id" not in sender:
        return None
    reply = handle(session, int(sender["id"]), text, ctx)
    session.commit()
    if isinstance(reply, DocReply):
        return int(chat["id"]), reply
    reply = escape(reply, quote=False)  # sendMessage uses parse_mode=HTML
    if len(reply) > MAX_TEXT:
        reply = reply[: MAX_TEXT - 1] + "…"
    return int(chat["id"]), reply


async def send_doc(make_session: sessionmaker, client: TelegramClient, chat_id: int, reply: DocReply,
                   docs_dir: Path) -> str:
    """Send a stored PDF: by cached file_id if possible, else upload once and cache the id.

    Returns "cached", "uploaded" or "missing".
    """
    chat = str(chat_id)
    with make_session() as s:
        doc = s.get(Document, reply.sha256)
        file_id = doc.tg_file_id if doc else None
    if file_id:
        try:
            await client.send_document(chat, caption=reply.caption, file_id=file_id)
            return "cached"
        except TelegramError as exc:
            if exc.retry_after:
                raise
            log.warning("cached file_id rejected, uploading again: %s", exc)
    path = docs_dir / f"{reply.sha256}.pdf"
    data = path.read_bytes() if path.exists() else None
    if data is None or sha256_bytes(data) != reply.sha256:  # never send a file that changed on disk
        await client.send_message(chat, "Vardi no longer has a verified copy of this PDF. "
                                        "Please use the official link:\n" + reply.caption)
        return "missing"
    result = await client.send_document(chat, caption=reply.caption, data=data,
                                        filename=f"vardi-{reply.sha256[:12]}.pdf")
    new_id = (result.get("document") or {}).get("file_id")
    if new_id:
        with make_session() as s:
            doc = s.get(Document, reply.sha256)
            if doc is not None:
                doc.tg_file_id = new_id
                s.commit()
    return "uploaded"


async def register_menu(client: TelegramClient) -> bool:
    """Best effort: a failure here must not stop the bot from answering."""
    try:
        await client.set_my_commands(MENU)
    except TelegramError as exc:
        log.warning("setMyCommands failed: %s", exc)
        return False
    return True


async def poll_forever(make_session: sessionmaker, client: TelegramClient, ctx: BotContext, *,
                       sleep=asyncio.sleep) -> None:
    offset: int | None = None
    while True:
        try:
            updates = await client.get_updates(offset)
        except TelegramError as exc:
            log.warning("getUpdates failed: %s", exc)
            await sleep(exc.retry_after or 5)
            continue
        for update in updates:
            offset = update["update_id"] + 1  # acknowledge even if handling fails
            with make_session() as session:
                try:
                    out = reply_for(session, update, ctx)
                except Exception:  # one bad message must not stop the bot
                    session.rollback()
                    log.exception("handler failed for update %s", update.get("update_id"))
                    continue
            if out is None:
                continue
            try:
                if isinstance(out[1], DocReply):
                    await send_doc(make_session, client, out[0], out[1], ctx.docs_dir)
                else:
                    await client.send_message(str(out[0]), out[1])
            except (TelegramError, OSError) as exc:
                log.warning("reply failed: %s", exc)
