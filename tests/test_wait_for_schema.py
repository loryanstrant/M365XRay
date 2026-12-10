"""The worker waits for the API's migrations before it starts (``wait_for_schema``)."""
from __future__ import annotations

import asyncio
import logging

import pytest_asyncio
from sqlalchemy import text

from shared import migrate
from shared.db import SessionLocal, engine

HEADS = migrate.head_revisions()
HEAD = next(iter(HEADS))


def _previous(rev: str) -> str:
    down = migrate._script().get_revision(rev).down_revision
    return down if isinstance(down, str) else down[0]


async def _stamp(*revs: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE IF NOT EXISTS alembic_version "
            "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        await conn.execute(text("DELETE FROM alembic_version"))
        for rev in revs:
            await conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": rev})


@pytest_asyncio.fixture(autouse=True)
async def _drop_alembic_version():
    """``alembic_version`` isn't in the models' metadata, so drop it by hand."""
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))


def _waiting(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Waiting")]


def test_heads_come_from_the_script_directory():
    assert len(HEADS) == 1
    assert migrate._script().get_revision(HEAD) is not None


async def test_returns_at_once_when_at_head(caplog):
    caplog.set_level(logging.INFO, logger="migrate")
    await _stamp(HEAD)
    assert await asyncio.wait_for(migrate.wait_for_schema(SessionLocal, poll_seconds=10), 1)
    assert _waiting(caplog) == []


async def test_waits_while_missing_and_behind_then_proceeds(caplog):
    caplog.set_level(logging.INFO, logger="migrate")
    now = [0.0]
    polls = []

    def clock() -> float:  # a second passes per poll
        polls.append(now[0])
        now[0] += 1.0
        return now[0]

    task = asyncio.create_task(migrate.wait_for_schema(
        SessionLocal, poll_seconds=0.01, log_every_seconds=1000, clock=clock,
    ))
    # Table missing: wait for several polls. Poll for them rather than sleeping a fixed
    # time, which is flaky on a busy CI runner with parallel workers.
    for _ in range(500):
        if len(polls) > 1:
            break
        await asyncio.sleep(0.01)
    assert not task.done()
    missing_polls = len(polls)
    assert missing_polls > 1
    assert _waiting(caplog) == [
        f"Waiting for the database schema to reach {HEAD} (currently none)..."
    ], "logged once, not on every poll"

    await _stamp(_previous(HEAD))
    now[0] += 1000  # let the throttle allow one more message
    for _ in range(500):
        if len(_waiting(caplog)) > 1:
            break
        await asyncio.sleep(0.01)
    assert not task.done()
    assert _waiting(caplog)[1:] == [
        f"Waiting for the database schema to reach {HEAD} (currently {_previous(HEAD)})..."
    ]

    await _stamp(HEAD)
    assert await asyncio.wait_for(task, 1) is True
    assert any("carrying on" in r.getMessage() for r in caplog.records)


async def test_keeps_waiting_while_the_database_is_unreachable(caplog):
    caplog.set_level(logging.INFO, logger="migrate")
    calls = 0

    def broken_factory():
        nonlocal calls
        calls += 1
        raise ConnectionRefusedError("database is starting up")

    stop = asyncio.Event()
    task = asyncio.create_task(migrate.wait_for_schema(
        broken_factory, stop=stop, poll_seconds=0.01, heads=HEADS,
    ))
    for _ in range(500):
        if calls > 1:
            break
        await asyncio.sleep(0.01)
    assert not task.done() and calls > 1
    assert len(_waiting(caplog)) == 1
    stop.set()
    assert await asyncio.wait_for(task, 1) is False


async def test_stops_promptly_when_told_to():
    stop = asyncio.Event()
    task = asyncio.create_task(migrate.wait_for_schema(
        SessionLocal, stop=stop, poll_seconds=60,
    ))
    await asyncio.sleep(0.05)
    assert not task.done()
    stop.set()
    # Long poll interval, but the stop wakes it at once.
    assert await asyncio.wait_for(task, 1) is False


async def test_already_stopped_returns_without_polling():
    stop = asyncio.Event()
    stop.set()

    def factory():
        raise AssertionError("should not poll")

    assert await migrate.wait_for_schema(factory, stop=stop, heads=HEADS) is False


async def test_carries_on_when_the_database_is_ahead(caplog):
    """A newer API migrated past this code's head: waiting would never end."""
    caplog.set_level(logging.INFO, logger="migrate")
    await _stamp("9999_from_the_future")
    assert await asyncio.wait_for(migrate.wait_for_schema(SessionLocal, poll_seconds=10), 1)
    assert any("doesn't know" in r.getMessage() for r in caplog.records)
