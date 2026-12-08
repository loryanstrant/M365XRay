"""The manager chain (api.scope): reporting lines, cycles, and the empty default.

Mostly uses a fake direct-reports provider; the real one reads
``users.manager_id``, written by the ``entra.users`` collector (issue #14).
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
    """No users collected yet, so nobody manages anyone."""
    scope.set_provider(None)
    assert await scope.reporting_line(session, "ceo") == set()
    assert await scope.has_direct_reports(session, "ceo") is False


async def test_default_provider_reads_users_manager_id(session):
    """The default provider reads ``users.manager_id`` (issue #14) and skips
    soft-deleted accounts."""
    from shared.models import User

    scope.set_provider(None)
    session.add_all([
        User(id="m", manager_id=None),
        User(id="r1", manager_id="m"),
        User(id="r2", manager_id="r1"),
        User(id="gone", manager_id="m", deleted_at=datetime(2026, 11, 1, tzinfo=timezone.utc)),
    ])
    await session.commit()
    assert await scope.reporting_line(session, "m") == {"r1", "r2"}
    assert await scope.reporting_line(session, "m", direct_only=True) == {"r1"}
