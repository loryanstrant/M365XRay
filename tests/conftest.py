"""Pytest configuration and shared fixtures.

Tests run against a file-based SQLite database (via aiosqlite) so the suite
needs no Postgres. Environment must be configured *before* importing any app
module, because ``shared.db`` builds its engine at import time.

Two kinds of test need more than SQLite and are marked so CI can pick them:

* ``@pytest.mark.postgres`` — runs against a real Postgres named by
  ``MXR_TEST_DATABASE_URL`` (skipped when it is not set). See
  ``tests/test_migrations.py``.

Fixtures for collector tests that talk to a fake Microsoft Graph are at the
bottom of this file (``fake_graph``, ``graph_client``); the payload builders
they use are in ``tests/payloads/graph.py``.
"""
from __future__ import annotations

import atexit
import os
import tempfile

# --- Configure environment before importing app modules ------------------
# Force an isolated SQLite database so the suite never touches a real Postgres
# (compose sets DATABASE_URL in the container; a plain setdefault wouldn't win).
#
# The filename carries the process ID. It used to be a fixed "copilot_test.db",
# which is also what the Usage Reporter's conftest picks — so two suites running
# at once on one machine shared a single SQLite file, each dropping the other's
# tables between tests. That shows up as "sqlite3.OperationalError: disk I/O
# error" in tests that have nothing to do with each other, and it is the kind of
# failure people re-run rather than diagnose.
_TMP_DB = os.path.join(tempfile.gettempdir(), f"mxr_test_{os.getpid()}.db")
if os.path.exists(_TMP_DB):
    os.remove(_TMP_DB)


@atexit.register
def _remove_test_db() -> None:
    """Per-process files would otherwise accumulate in the temp directory."""
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(_TMP_DB + suffix)
        except OSError:
            pass


from cryptography.fernet import Fernet  # noqa: E402

# shared.config reads `.env` from the working directory, and a developer's local
# `.env` (APP_ENV=production, TRUSTED_PROXY_HOPS=2, an ADMIN_PASSWORD ...) would
# otherwise change what the tests see. Real environment variables beat `.env`
# in pydantic-settings, so every setting a test depends on is pinned here, and
# `.env` reading is then switched off altogether below for anything not pinned.
#: Environment the suite runs under. ``tests/test_env_isolation.py`` checks it.
TEST_ENV: dict[str, str] = {
    "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP_DB}",
    "RUN_MIGRATIONS_ON_STARTUP": "false",
    "APP_ENV": "development",
    "TRUSTED_PROXY_HOPS": "1",
    # A fixed, obviously-fake signing key: long enough not to trip the
    # placeholder warning, and never a real secret.
    "SECRET_KEY": "test-secret-key-not-for-production-0123456789",
    "FERNET_KEY": Fernet.generate_key().decode(),
    # Disable first-run admin seeding during tests (tests create their own
    # users). Empty rather than unset, so a `.env` value cannot fill the gap.
    "ADMIN_USERNAME": "",
    "ADMIN_PASSWORD": "",
}
os.environ.update(TEST_ENV)

import shared.config as _config  # noqa: E402

# Belt and braces for settings not pinned above (and ones added later): stop
# pydantic-settings reading `.env` at all, then reset the already-built
# singleton in place (other modules hold a reference to that object).
_config.Settings.model_config["env_file"] = None
_clean = _config.Settings()
for _name in _config.Settings.model_fields:
    setattr(_config.settings, _name, getattr(_clean, _name))
del _clean
#: The settings as the suite started with them (tests may monkeypatch later).
SETTINGS_AT_START: dict = _config.settings.model_dump()

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from shared.db import Base, engine  # noqa: E402
import shared.models  # noqa: F401,E402  (register tables)


@pytest_asyncio.fixture(autouse=True)
async def _create_schema():
    """Create all tables before each test and drop them afterwards."""
    from api.routers import auth as auth_routes

    auth_routes._failures.clear()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def session():
    from shared.db import SessionLocal

    async with SessionLocal() as s:
        yield s


# --- Fake Microsoft Graph -------------------------------------------------


@pytest.fixture
def fake_graph():
    """A scripted Microsoft Graph behind ``httpx.MockTransport``.

    Script responses with ``fake_graph.add("GET", "/v1.0/users", page1, page2)``
    (see ``tests/payloads/graph.py`` for builders), then hand
    ``fake_graph.transport`` or ``fake_graph.client()`` to the code under test.
    Every request is recorded in ``fake_graph.requests``.
    """
    from tests.payloads.graph import FakeGraph

    return FakeGraph()


@pytest_asyncio.fixture
async def graph_client(fake_graph, monkeypatch):
    """A ``worker.graph.GraphClient`` wired to ``fake_graph``, with no real waits.

    Token acquisition returns a static fake token, and the client's
    ``asyncio.sleep`` (used for ``Retry-After`` and backoff) returns at once and
    records the requested delay in ``fake_graph.sleeps``.
    """
    import asyncio

    from tests.payloads.graph import StaticAuth
    from worker import graph as graph_module

    class _InstantSleep:
        """Proxy for the module's ``asyncio`` whose ``sleep`` does not wait."""

        def __getattr__(self, name):
            return getattr(asyncio, name)

        @staticmethod
        async def sleep(delay, result=None):
            fake_graph.sleeps.append(delay)
            return result

    monkeypatch.setattr(graph_module, "asyncio", _InstantSleep())
    client = graph_module.GraphClient(StaticAuth())
    await client._client.aclose()
    client._client = fake_graph.client()
    try:
        yield client
    finally:
        await client.aclose()
