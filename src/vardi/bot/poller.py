"""Long-polling loop for the bot (`vardi bot`). No webhook, so no open port is needed."""

from __future__ import annotations

import asyncio
import logging
from html import escape

from sqlalchemy.orm import Session, sessionmaker

from vardi.bot.commands import BotContext, handle
from vardi.notify.telegram import TelegramClient, TelegramError

log = logging.getLogger("vardi.bot")
MAX_TEXT = 4096


def reply_for(session: Session, update: dict, ctx: BotContext) -> tuple[int, str] | None:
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
    reply = escape(reply, quote=False)  # sendMessage uses parse_mode=HTML
    if len(reply) > MAX_TEXT:
        reply = reply[: MAX_TEXT - 1] + "…"
    return int(chat["id"]), reply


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
                await client.send_message(str(out[0]), out[1])
            except TelegramError as exc:
                log.warning("reply failed: %s", exc)
