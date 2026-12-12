"""`vardi doctor`: read-only pre-flight checks."""

import subprocess

from sqlalchemy import text

from vardi import doctor
from vardi.cli import main
from vardi.db.models import init_db, make_engine
from vardi.doctor import FAIL, OK, WARN, run_checks
from vardi.settings import Settings

TOKEN = "123456:SECRET-TOKEN-VALUE"
FULL = Settings(bot_token=TOKEN, channel_id="@vardi", admin_chat_id="1", healthcheck_url="https://hc.example/x",
                public_url="https://vardi.example", bot_username="VardiAlertsBot")


def _levels(checks, needle):
    return [c.level for c in checks if needle in c.message]


def test_settings_checks_never_print_secrets(tmp_path):
    checks = run_checks(FULL, tmp_path / "v.db")
    assert all(TOKEN not in c.render() and "SECRET" not in c.render() for c in checks)
    assert _levels(checks, "VARDI_BOT_TOKEN") == [OK]
    bare = run_checks(Settings(), tmp_path / "v.db")
    assert _levels(bare, "VARDI_BOT_TOKEN") == [FAIL]
    assert _levels(bare, "VARDI_CHANNEL_ID") == [WARN]
    assert _levels(bare, "VARDI_BOT_USERNAME") == [WARN] and _levels(checks, "VARDI_BOT_USERNAME") == []
    http = run_checks(Settings(bot_token=TOKEN, public_url="http://vardi.example"), tmp_path / "v.db")
    assert _levels(http, "VARDI_PUBLIC_URL") == [FAIL]


def test_database_checks(tmp_path):
    assert _levels(run_checks(FULL, tmp_path / "missing" / "v.db"), "database folder") == [FAIL]
    assert _levels(run_checks(FULL, tmp_path / "v.db"), "no database") == [WARN]
    db = tmp_path / "v.db"
    engine = make_engine(db)
    init_db(engine)
    assert _levels(run_checks(FULL, db), "schema is current") == [OK]
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    engine.dispose()
    assert _levels(run_checks(FULL, db), "run `vardi migrate`") == [FAIL]


def test_ocr_checks(tmp_path, monkeypatch):
    on = Settings(bot_token=TOKEN, ocr=True)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    assert _levels(run_checks(on, tmp_path / "v.db"), "tesseract is not installed") == [FAIL]
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, "List of available languages (2):\neng\nosd\n", ""))
    assert _levels(run_checks(on, tmp_path / "v.db"), "missing language data: hin") == [FAIL]
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, "List of available languages (3):\neng\nhin\nosd\n", ""))
    assert _levels(run_checks(on, tmp_path / "v.db"), "eng + hin is ready") == [OK]


def test_cli_doctor_exit_code(tmp_path, monkeypatch, capsys):
    for k in ("VARDI_BOT_TOKEN", "VARDI_OCR"):
        monkeypatch.delenv(k, raising=False)
    assert main(["doctor", "--db", str(tmp_path / "v.db")]) == 1
    out = capsys.readouterr().out
    assert "FAIL  VARDI_BOT_TOKEN is not set" in out and "problem(s) to fix" in out
    monkeypatch.setenv("VARDI_BOT_TOKEN", TOKEN)
    assert main(["doctor", "--db", str(tmp_path / "v.db")]) == 0
    out = capsys.readouterr().out
    assert TOKEN not in out and out.rstrip().endswith("Ready.")
