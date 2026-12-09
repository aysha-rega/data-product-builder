import os

import pytest

from app import db


@pytest.fixture
def engine(tmp_path):
    """A fresh database per test: SQLite by default (a file, so several connections see the same data), or the
    Postgres in TEST_DATABASE_URL, emptied first, to run the same tests on Postgres or Lakebase."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return db.connect(f"sqlite:///{tmp_path / 'test.db'}")
    engine = db.connect(url)
    db.metadata.drop_all(engine)
    db.metadata.create_all(engine)
    return engine
