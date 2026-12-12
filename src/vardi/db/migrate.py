"""Schema migrations (Alembic) for the SQLite file shared by worker, bot and API.

- new file database      → upgraded to head
- database made before Alembic (tables, no version) → stamped as the baseline, then upgraded
- database behind head   → refuse to start; run ``vardi migrate`` once (no start-up races
                           between three services upgrading the same file)
- in-memory (tests)      → plain ``create_all``
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
BASELINE = "0001"


class SchemaOutdated(RuntimeError):
    pass


def alembic_config(engine: Engine) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser treats % as interpolation; URLs of paths with spaces contain %20-style escapes
    cfg.set_main_option("sqlalchemy.url", engine.url.render_as_string(hide_password=False).replace("%", "%%"))
    cfg.attributes["engine"] = engine
    return cfg


def head_revision(engine: Engine) -> str:
    return ScriptDirectory.from_config(alembic_config(engine)).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def upgrade(engine: Engine, revision: str = "head") -> None:
    command.upgrade(alembic_config(engine), revision)


def migrate(engine: Engine) -> str | None:
    """Bring any file database to head (``vardi migrate``). Returns the new revision."""
    tables = set(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        command.stamp(alembic_config(engine), BASELINE)  # created by create_all before Alembic
    upgrade(engine)
    return current_revision(engine)


def ensure_schema(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    if not tables or "alembic_version" not in tables:
        migrate(engine)
        return
    current, head = current_revision(engine), head_revision(engine)
    if current != head:
        raise SchemaOutdated(f"database schema is at {current}, code expects {head}: run `vardi migrate`")
