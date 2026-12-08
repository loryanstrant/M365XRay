"""The manager chain (api.scope): reporting lines, cycles, and the empty default.

Uses a fake direct-reports provider; the real one reads ``users.manager_id``,
which arrives with the phase 1 ``entra.users`` collector.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from api import scope

# Fictional org chart. ceo -> (cfo, cto); cto -> (dev-lead, ops-lead);
# dev-lead -> (dev-1, dev-2). A separate loop: loop-a -> loop-b -> loop-c -> loop-a.
CHART: dict[str, str] = {
    "cfo": "ceo",
    "cto": "ceo",
    "dev-lead": "cto",
    "ops-lead": "cto",
    "dev-1": "dev-lead",
    "dev-2": "dev-lead",
    "loop-b": "loop-a",
    "loop-c": "loop-b",
    "loop-a": "loop-c",
    "self-managed": "self-managed",
}


class FakeProvider:
    def __init__(self, chart: dict[str, str]):
        self.chart = chart
        self.calls = 0

    async def __call__(self, session, manager_ids):
        self.calls += 1
        return {u for u, m in self.chart.items() if m in set(manager_ids)}


@pytest.fixture
def chart():
    provider = FakeProvider(CHART)
    scope.set_provider(provider)
    yield provider
    scope.set_provider(None)


async def test_whole_reporting_line(chart):
    assert await scope.reporting_line(None, "cto") == {"dev-lead", "ops-lead", "dev-1", "dev-2"}
    assert await scope.reporting_line(None, "ceo") == {
        "cfo", "cto", "dev-lead", "ops-lead", "dev-1", "dev-2",
    }


async def test_direct_reports_only(chart):
    assert await scope.reporting_line(None, "cto", direct_only=True) == {"dev-lead", "ops-lead"}
    assert chart.calls == 1


async def test_one_query_per_level_not_per_person(chart):
    await scope.reporting_line(None, "ceo")
    # ceo -> level 1, level 2, level 3, then an empty level 4 ends the walk.
    assert chart.calls == 4


async def test_a_cycle_ends_the_walk_and_excludes_the_manager(chart):
    assert await scope.reporting_line(None, "loop-a") == {"loop-b", "loop-c"}
    assert await scope.reporting_line(None, "self-managed") == set()


async def test_no_reports_and_no_identity(chart):
    assert await scope.reporting_line(None, "dev-1") == set()
    assert await scope.reporting_line(None, None) == set()
    assert await scope.has_direct_reports(None, "dev-1") is False
    assert await scope.has_direct_reports(None, "dev-lead") is True


async def test_default_provider_is_empty_until_users_are_collected(session):
    """No ``users`` table in the models yet, so nobody manages anyone."""
    scope.set_provider(None)
    from shared.db import Base

    assert "users" not in Base.metadata.tables
    assert await scope.reporting_line(session, "ceo") == set()
    assert await scope.has_direct_reports(session, "ceo") is False


async def test_default_provider_reads_users_manager_id(session):
    """Once a ``users`` table with ``manager_id`` exists the default provider
    uses it, and skips soft-deleted accounts."""
    import sqlalchemy as sa

    from shared.db import Base, engine

    users = sa.Table(
        "users",
        Base.metadata,
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("manager_id", sa.Text),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(users.create)
            await conn.execute(
                users.insert(),
                [
                    {"id": "m", "manager_id": None, "deleted_at": None},
                    {"id": "r1", "manager_id": "m", "deleted_at": None},
                    {"id": "r2", "manager_id": "r1", "deleted_at": None},
                    {"id": "gone", "manager_id": "m", "deleted_at": datetime(2026, 11, 1, tzinfo=timezone.utc)},
                ],
            )
        assert await scope.reporting_line(session, "m") == {"r1", "r2"}
        assert await scope.reporting_line(session, "m", direct_only=True) == {"r1"}
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(users.drop)
        Base.metadata.remove(users)
