"""Shared test setup: nothing a test does may write into the repository's data/ folder."""

import pytest

import vardi.docs.store
import vardi.pipeline


@pytest.fixture(autouse=True)
def _isolate_data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(vardi.pipeline, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(vardi.docs.store, "DOCS_DIR", tmp_path / "docs")
