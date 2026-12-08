"""Whose data a signed-in person may see: the manager chain.

Manager scope is derived, not configured. It comes from the collected manager
attribute (``users.manager_id``), so it changes when the directory changes and
needs no group to maintain (docs/plan/access-model.md).

The chain is walked level by level: one query per level of the reporting line,
however many people are in it, which matters at 330,000 users. The walk keeps
a set of everyone already visited, so a cycle in the directory data (A manages
B manages A, which Entra does not forbid) ends the walk instead of looping.

The ``users`` table arrives with the ``entra.users`` collector in phase 1. Until
then the default provider finds no table in the model metadata and reports an
empty reporting line, so nobody is a manager yet and every manager check fails
closed. Tests plug in a fake provider with :func:`set_provider`.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db import Base

# Given a set of manager object IDs, return the object IDs of everyone whose
# manager is one of them. One call per level of the reporting line.
DirectReportsProvider = Callable[[AsyncSession, Collection[str]], Awaitable[set[str]]]


async def users_table_provider(session: AsyncSession, manager_ids: Collection[str]) -> set[str]:
    """Direct reports from the collected ``users`` table, when there is one.

    Looks the table up in the model metadata rather than importing a model, so
    this module works before phase 1 defines it. Soft-deleted users (an account
    missing from the latest complete run) are not anyone's reports.
    """
    users = Base.metadata.tables.get("users")
    if users is None or "manager_id" not in users.c or not manager_ids:
        return set()
    query = select(users.c.id).where(users.c.manager_id.in_(list(manager_ids)))
    if "deleted_at" in users.c:
        query = query.where(users.c.deleted_at.is_(None))
    return {str(row) for row in (await session.scalars(query)).all()}


_provider: DirectReportsProvider = users_table_provider


def set_provider(provider: DirectReportsProvider | None) -> None:
    """Swap the direct-reports source (tests). ``None`` restores the default."""
    global _provider
    _provider = provider or users_table_provider


async def reporting_line(
    session: AsyncSession, manager_id: str | None, *, direct_only: bool = False
) -> set[str]:
    """Everyone who reports to ``manager_id``, directly or through others.

    The manager themselves is never in the result, even when a cycle leads back
    to them. ``direct_only`` stops after the first level (the "direct reports
    only" toggle on My team).
    """
    if not manager_id:
        return set()
    seen: set[str] = {manager_id}
    found: set[str] = set()
    frontier: set[str] = {manager_id}
    while frontier:
        reports = await _provider(session, frontier) - seen
        if not reports:
            break
        found |= reports
        seen |= reports
        if direct_only:
            break
        frontier = reports
    return found


async def has_direct_reports(session: AsyncSession, user_id: str | None) -> bool:
    """Whether this directory user manages anyone. Decides the manager role."""
    return bool(await reporting_line(session, user_id, direct_only=True))


def not_found() -> HTTPException:
    """What an out-of-scope object returns: exactly what a missing one does."""
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


__all__ = [
    "DirectReportsProvider",
    "has_direct_reports",
    "not_found",
    "reporting_line",
    "set_provider",
    "users_table_provider",
]
