"""`vardi doctor`: check configuration and environment before (re)starting the services.

Read-only: it never migrates, fetches or sends anything, and never prints secrets.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from vardi.settings import Settings

OK, WARN, FAIL = "OK", "WARN", "FAIL"


@dataclass(frozen=True)
class Check:
    level: str
    message: str

    def render(self) -> str:
        return f"{self.level:4}  {self.message}"


def _config_checks() -> list[Check]:
    from vardi.catalog.entries import read_catalogue
    from vardi.config import load_sources
    from vardi.exams.lifecycle import load_lifecycles
    from vardi.exams.linker import load_families

    out = []
    try:
        sources = load_sources()
    except Exception as e:
        return [Check(FAIL, f"config/sources.yaml: {e}")]
    unverified = [s.id for s in sources if not s.verified]
    out.append(Check(OK, f"{len(sources)} sources configured"))
    if unverified:
        out.append(Check(WARN, f"{len(unverified)} sources not verified in a browser yet: {', '.join(unverified)}"))
    try:
        out.append(Check(OK, f"{len(load_families())} exam families, {len(load_lifecycles())} lifecycles"))
    except Exception as e:
        out.append(Check(FAIL, f"config/exams.yaml: {e}"))
    try:
        cat = read_catalogue()
    except Exception as e:
        out.append(Check(FAIL, f"config/entries.yaml does not load: {str(e)[:300]}"))
    else:
        if cat.entries:
            out.append(Check(OK, f"catalogue: {len(cat.entries)} entries, {len(cat.cycles)} cited cycles"))
        else:
            out.append(Check(WARN, "catalogue is empty: /eligible and /attempts stay closed until "
                                   "config/entries.yaml is filled"))
    return out


def _settings_checks(s: Settings) -> list[Check]:
    out = []
    for name, value, level in [("VARDI_BOT_TOKEN", s.bot_token, FAIL), ("VARDI_CHANNEL_ID", s.channel_id, WARN),
                               ("VARDI_ADMIN_CHAT_ID", s.admin_chat_id, WARN),
                               ("VARDI_HEALTHCHECK_URL", s.healthcheck_url, WARN)]:
        out.append(Check(OK, f"{name} is set") if value else Check(level, f"{name} is not set"))
    if not s.bot_username:
        out.append(Check(WARN, "VARDI_BOT_USERNAME is not set (or not a valid username): channel posts "
                               "will not carry one-tap follow links"))
    if s.public_url and not s.public_url.startswith("https://"):
        out.append(Check(FAIL, "VARDI_PUBLIC_URL must start with https:// (calendar links carry a private token)"))
    elif not s.public_url:
        out.append(Check(WARN, "VARDI_PUBLIC_URL is not set: /calendar is off (Telegram reminders still work)"))
    return out


def _db_checks(db_path: Path) -> list[Check]:
    from vardi.db.migrate import current_revision, head_revision
    from vardi.db.models import make_engine

    if not db_path.parent.is_dir():
        return [Check(FAIL, f"database folder {db_path.parent} does not exist")]
    if not os.access(db_path.parent, os.W_OK):
        return [Check(FAIL, f"database folder {db_path.parent} is not writable by this user")]
    if not db_path.exists():
        return [Check(WARN, f"no database at {db_path} yet: run `vardi migrate --db {db_path}`")]
    engine = make_engine(db_path)
    try:
        current, head = current_revision(engine), head_revision(engine)
    finally:
        engine.dispose()
    if current != head:
        return [Check(FAIL, f"database schema is at {current}, code expects {head}: run `vardi migrate`")]
    return [Check(OK, f"database schema is current ({head})")]


def _ocr_checks(s: Settings) -> list[Check]:
    if not s.ocr:
        return [Check(OK, "OCR is off (VARDI_OCR=0): scanned pages are reported, not read")]
    binary = shutil.which("tesseract")
    if binary is None:
        return [Check(FAIL, "VARDI_OCR=1 but tesseract is not installed (apt-get install tesseract-ocr "
                            "tesseract-ocr-hin)")]
    try:
        langs = subprocess.run([binary, "--list-langs"], capture_output=True, text=True, timeout=20).stdout.split()
    except (OSError, subprocess.TimeoutExpired) as e:
        return [Check(FAIL, f"tesseract does not run: {e}")]
    missing = [lang for lang in ("eng", "hin") if lang not in langs]
    if missing:
        return [Check(FAIL, f"tesseract is missing language data: {', '.join(missing)}")]
    return [Check(OK, "tesseract with eng + hin is ready")]


def run_checks(settings: Settings, db_path: Path) -> list[Check]:
    return _config_checks() + _settings_checks(settings) + _db_checks(db_path) + _ocr_checks(settings)
