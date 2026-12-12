"""Alembic migrations stay in sync with the models and guard the shared database file."""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text

from vardi.cli import main
from vardi.db.migrate import SchemaOutdated, current_revision, head_revision
from vardi.db.models import Base, init_db, make_engine


def test_fresh_file_database_is_built_by_migrations(tmp_path):
    engine = make_engine(tmp_path / "fresh.db")
    init_db(engine)
    assert current_revision(engine) == head_revision(engine)
    assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())


def test_migrations_match_the_models(tmp_path):
    engine = make_engine(tmp_path / "sync.db")
    init_db(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models changed without a migration: {diff}"


def test_pre_alembic_database_is_adopted(tmp_path):
    engine = make_engine(tmp_path / "legacy.db")
    Base.metadata.create_all(engine)  # how databases were made before migrations existed
    init_db(engine)
    assert current_revision(engine) == head_revision(engine)


def test_outdated_schema_refuses_to_start(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'older'"))
    with pytest.raises(SchemaOutdated, match="vardi migrate"):
        init_db(engine)


def test_migrate_command(tmp_path, capsys):
    db = tmp_path / "cli.db"
    assert main(["migrate", "--db", str(db)]) == 0
    assert f"revision {head_revision(make_engine(db))}" in capsys.readouterr().out


def test_database_at_0001_upgrades_to_head(tmp_path):
    from vardi.db.migrate import migrate, upgrade

    engine = make_engine(tmp_path / "v1.db")
    upgrade(engine, "0001")
    assert "competitor_posts" not in inspect(engine).get_table_names()
    with pytest.raises(SchemaOutdated):
        init_db(engine)
    assert migrate(engine) == head_revision(engine)
    assert "competitor_posts" in inspect(engine).get_table_names()
