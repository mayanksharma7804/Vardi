"""Nightly SQLite backup: an online copy (safe while the worker, bot and API write),
checked with ``PRAGMA integrity_check``, keeping the newest ``keep`` copies."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

PREFIX = "vardi-"


class BackupFailed(RuntimeError):
    pass


def backup_db(db_path: Path, out_dir: Path, *, keep: int = 14, now: datetime | None = None) -> Path:
    if not db_path.is_file():
        # sqlite3.connect would quietly create an empty database and "back it up"
        raise FileNotFoundError(f"no database at {db_path}")
    if keep < 1:
        raise ValueError("keep must be at least 1")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    dest = out_dir / f"{PREFIX}{stamp}.db"
    part = out_dir / f"{PREFIX}{stamp}.db.part"
    part.unlink(missing_ok=True)

    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(part)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
            result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    if result != "ok":
        part.unlink(missing_ok=True)
        raise BackupFailed(f"integrity check failed: {result}")
    part.replace(dest)

    copies = sorted(out_dir.glob(f"{PREFIX}*.db"))
    for old in copies[:-keep]:
        old.unlink()
    return dest
