"""Alembic migrations against a real Postgres: upgrade, downgrade, upgrade, no drift.

The rest of the suite builds its schema with ``Base.metadata.create_all`` on
SQLite, which says nothing about whether the migrations work, whether they can
be undone, or whether they still match the models. This test does, on the
database the product runs on.

Skipped unless ``MXR_TEST_DATABASE_URL`` names a **throwaway** Postgres 16
database (it is wiped to ``base``), e.g.::

    MXR_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:55432/postgres \
        pytest -q -m postgres

Alembic runs in a subprocess because ``alembic/env.py`` takes its URL from
``shared.config.settings``, which in this process is pinned to SQLite.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

DATABASE_URL = os.environ.get("MXR_TEST_DATABASE_URL", "")
REPO_ROOT = Path(__file__).resolve().parent.parent

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not DATABASE_URL, reason="MXR_TEST_DATABASE_URL is not set"),
]


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": DATABASE_URL, "APP_ENV": "development"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, (
        f"alembic {' '.join(args)} failed ({proc.returncode})\n{proc.stdout}\n{proc.stderr}"
    )
    return proc


def _tables() -> set[str]:
    from sqlalchemy import create_engine, inspect

    engine = create_engine(DATABASE_URL)
    try:
        with engine.connect() as conn:
            return set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def _head() -> str:
    return _alembic("heads").stdout.split()[0]


def test_upgrade_downgrade_upgrade_with_no_drift():
    # Start from nothing, whatever an earlier run left behind.
    _alembic("downgrade", "base")

    _alembic("upgrade", "head")
    assert _alembic("current").stdout.split()[0] == _head()
    first = _tables()
    import shared.models  # noqa: F401  (register tables)
    from shared.db import Base

    assert set(Base.metadata.tables) <= first, "models without a migration"

    _alembic("downgrade", "base")
    assert _tables() <= {"alembic_version"}, "downgrade left tables behind"

    _alembic("upgrade", "head")
    assert _tables() == first

    # `alembic check` fails if autogenerate would write a new migration, i.e. the
    # models and the migrated schema have drifted apart.
    _alembic("check")
