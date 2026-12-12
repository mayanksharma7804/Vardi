"""Runtime settings from environment variables (secrets never live in the repo).

    VARDI_BOT_TOKEN       Telegram bot token from @BotFather
    VARDI_CHANNEL_ID      public channel, e.g. @VardiAlerts or -100123...
    VARDI_ADMIN_CHAT_ID   private admin/test chat for health alerts
    VARDI_DB              path to the SQLite file (default: data/vardi.db)
    VARDI_HEALTHCHECK_URL optional healthchecks.io ping URL
    VARDI_PUBLIC_URL      optional public base URL of the API, e.g. https://vardi.duckdns.org
                          (enables /calendar links in the bot)
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    bot_token: str = ""
    channel_id: str = ""
    admin_chat_id: str = ""
    db_path: str | None = None
    healthcheck_url: str = ""
    public_url: str = ""
    ocr: bool = False  # VARDI_OCR=1: read scanned pages with tesseract (install it first)

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.bot_token and (self.channel_id or self.admin_chat_id))


def load_settings() -> Settings:
    return Settings(
        bot_token=os.environ.get("VARDI_BOT_TOKEN", "").strip(),
        channel_id=os.environ.get("VARDI_CHANNEL_ID", "").strip(),
        admin_chat_id=os.environ.get("VARDI_ADMIN_CHAT_ID", "").strip(),
        db_path=os.environ.get("VARDI_DB") or None,
        healthcheck_url=os.environ.get("VARDI_HEALTHCHECK_URL", "").strip(),
        public_url=os.environ.get("VARDI_PUBLIC_URL", "").strip().rstrip("/"),
        ocr=os.environ.get("VARDI_OCR", "").strip() == "1",
    )
