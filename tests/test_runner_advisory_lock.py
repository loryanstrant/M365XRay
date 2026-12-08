"""The runner's advisory lock, against a real Postgres: taken and released on one connection.

A session-level ``pg_advisory_lock`` belongs to the server connection that took
it. If the unlock runs on a different pooled connection it unlocks nothing (and
Postgres only warns), so the lock stays held until the first connection is
closed, and the next ``Run`` from another process waits for ever.

The collector below holds two sessions at once, so the pool has more than one
connection to hand out; the engine is not disposed before ``pg_locks`` is read,
so a lock left on a pooled connection would still show.

Skipped unless ``MXR_TEST_DATABASE_URL`` names a **throwaway** Postgres 16
database (see ``tests/test_migrations.py``)::

    MXR_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:55432/postgres \\
        pytest -q -m postgres
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from shared.models import CollectionRun, CollectorRun
from worker.collectors import runner
from worker.collectors.base import CollectorResult
from worker.collectors.registry import Registry

DATABASE_URL = os.environ.get("MXR_TEST_DATABASE_URL", "")
REPO_ROOT = Path(__file__).resolve().parent.parent

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not DATABASE_URL, reason="MXR_TEST_DATABASE_URL is not set"),
]

_ADVISORY_LOCKS = text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")


def _upgrade_head() -> None:
    env = {**os.environ, "DATABASE_URL": DATABASE_URL, "APP_ENV": "development"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert proc.returncode == 0, f"alembic upgrade head failed\n{proc.stdout}\n{proc.stderr}"


async def test_two_runs_in_a_row_leave_no_advisory_lock():
    _upgrade_head()
    engine = create_async_engine(DATABASE_URL, pool_size=5)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    held_during_run: list[int] = []

    reg = Registry()

    @reg.collector(id="test.locks", title="Lock probe", source="reference")
    async def probe(ctx):
        # Two sessions at once, so the pool holds more than one connection.
        async with ctx.session_factory() as a, ctx.session_factory() as b:
            await a.execute(text("SELECT 1"))
            held_during_run.append(await b.scalar(_ADVISORY_LOCKS))
        return CollectorResult(items_read=1)

    try:
        run_ids = [
            await runner.run_collection(factory, trigger="manual", registry=reg),
            await runner.run_collection(factory, trigger="manual", registry=reg, wait=False),
        ]

        async with factory() as s:
            statuses = (await s.execute(
                select(CollectorRun.status).where(CollectorRun.collection_run_id.in_(run_ids))
            )).scalars().all()
            assert statuses == ["succeeded", "succeeded"]
            runs = (await s.execute(
                select(CollectionRun.status).where(CollectionRun.id.in_(run_ids))
            )).scalars().all()
            assert runs == ["succeeded", "succeeded"]

        # Held while each run was going…
        assert held_during_run == [1, 1]
        # …and gone afterwards, with the pooled connections still open.
        checker = create_async_engine(DATABASE_URL)
        try:
            async with checker.connect() as conn:
                assert await conn.scalar(_ADVISORY_LOCKS) == 0
        finally:
            await checker.dispose()
    finally:
        await engine.dispose()
