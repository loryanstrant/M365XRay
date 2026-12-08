"""Programmatic Alembic migration runner (used on API startup and in scripts).

Also :func:`wait_for_schema`, which the worker calls before it starts: the API
applies migrations when it starts, and on a first ``docker compose up`` (or a
fresh Azure Container Apps deployment, which has no ``depends_on``) the worker
would otherwise query tables that do not exist yet.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Callable

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger("migrate")

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _alembic_config() -> Config:
    cfg = Config(os.path.join(_PROJECT_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(_PROJECT_ROOT, "alembic"))
    return cfg


def upgrade_to_head() -> None:
    """Run ``alembic upgrade head``. Safe to call repeatedly."""
    logger.info("Running database migrations to head...")
    command.upgrade(_alembic_config(), "head")
    logger.info("Migrations complete.")


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(_alembic_config())


def head_revisions() -> frozenset[str]:
    """The head revision(s) of the migrations shipped with this code."""
    return frozenset(_script().get_heads())


async def current_revisions(
    session_factory: async_sessionmaker[AsyncSession],
) -> frozenset[str] | None:
    """The revision(s) stamped in ``alembic_version``.

    ``None`` when they can't be read: the database isn't accepting connections
    yet, or the ``alembic_version`` table doesn't exist yet.
    """
    try:
        async with session_factory() as session:
            rows = await session.execute(text("SELECT version_num FROM alembic_version"))
            return frozenset(r[0] for r in rows)
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready yet"
        logger.debug("Couldn't read alembic_version: %s", exc)
        return None


def _is_at_or_past_head(current: frozenset[str], heads: frozenset[str]) -> bool:
    if heads <= current:
        return True
    # A revision this code doesn't know means a newer API has migrated past us
    # (e.g. mid-upgrade). Waiting would never end, so carry on and say so.
    script = _script()
    unknown = set()
    for rev in current:
        try:
            if script.get_revision(rev) is None:
                unknown.add(rev)
        except CommandError:
            unknown.add(rev)
    if unknown:
        logger.warning(
            "The database is at revision %s, which this code doesn't know (head %s); "
            "carrying on", ", ".join(sorted(unknown)), ", ".join(sorted(heads)),
        )
        return True
    return False


async def wait_for_schema(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    stop: asyncio.Event | None = None,
    poll_seconds: float = 3.0,
    log_every_seconds: float = 30.0,
    clock: Callable[[], float] = time.monotonic,
    heads: frozenset[str] | None = None,
) -> bool:
    """Wait until ``alembic_version`` reaches the head revision.

    Polls every ``poll_seconds``; logs that it is waiting on the first poll
    that finds the schema behind, then at most every ``log_every_seconds``.
    Returns ``True`` once the schema is at head, ``False`` if ``stop`` was set
    first.
    """
    heads = head_revisions() if heads is None else frozenset(heads)
    stop = stop or asyncio.Event()
    head_label = ", ".join(sorted(heads))
    last_logged: float | None = None
    while not stop.is_set():
        current = await current_revisions(session_factory)
        if current and _is_at_or_past_head(current, heads):
            if last_logged is not None:
                logger.info("Database schema is at %s; carrying on", head_label)
            return True
        now = clock()
        if last_logged is None or now - last_logged >= log_every_seconds:
            state = ", ".join(sorted(current)) if current else "none"
            logger.info(
                "Waiting for the database schema to reach %s (currently %s)...",
                head_label, state,
            )
            last_logged = now
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
        except asyncio.TimeoutError:
            pass
    return False
