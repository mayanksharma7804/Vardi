"""Database backup."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from vardi.backup import backup_db
from vardi.cli import main
from vardi.db.models import SourceState, init_db, make_engine

T = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)


def _db(tmp_path):
    db = tmp_path / "vardi.db"
    s = init_db(make_engine(db))()
    s.add(SourceState(id="afcat", status="ok"))
    s.commit()
    return db, s


def test_backup_is_a_complete_standalone_copy(tmp_path):
    db, s = _db(tmp_path)  # session still open: the copy is taken while the DB is in use
    dest = backup_db(db, tmp_path / "b", now=T)
    assert dest.name == "vardi-20261213-220000.db"
    con = sqlite3.connect(dest)
    assert con.execute("SELECT id FROM sources").fetchall() == [("afcat",)]
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    con.close()
    assert not list((tmp_path / "b").glob("*.part"))
    s.close()


def test_backup_keeps_only_newest(tmp_path):
    db, s = _db(tmp_path)
    for d in range(5):
        backup_db(db, tmp_path / "b", keep=3, now=T + timedelta(days=d))
    names = sorted(p.name for p in (tmp_path / "b").iterdir())
    assert names == ["vardi-20261215-220000.db", "vardi-20261216-220000.db", "vardi-20261217-220000.db"]
    s.close()


def test_backup_refuses_missing_db_and_bad_keep(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_db(tmp_path / "missing.db", tmp_path / "b")
    assert not (tmp_path / "missing.db").exists()  # did not create an empty one
    db, s = _db(tmp_path)
    with pytest.raises(ValueError):
        backup_db(db, tmp_path / "b", keep=0)
    s.close()


def test_cli_backup(tmp_path, capsys):
    db, s = _db(tmp_path)
    s.close()
    assert main(["backup", "--db", str(db)]) == 0
    assert "backup ok" in capsys.readouterr().out
    assert len(list((tmp_path / "backups").glob("vardi-*.db"))) == 1
    assert main(["backup", "--db", str(tmp_path / "nope.db")]) == 2
