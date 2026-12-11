"""Demo markers can never match real collected rows (issue #186).

Demo state is derived from each generator's ``demo_rows()``; ``clear_demo`` deletes whatever it matches.
So a marker that a real row can satisfy would show a false "demo data loaded" banner and let
"Clear demo data" delete real rows.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from scripts.demo import all_generators, clear_demo, demo_status, seed_demo
from shared.footprint_models import UserFootprintColumn
from shared.secure_score_models import SecureScoreControl

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


async def _count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


@pytest.mark.asyncio
async def test_real_secure_score_control_is_not_demo_data(session) -> None:
    # The shape the collector writes: the plain Microsoft control name as the id.
    for name in ("AdminMFAV2", "MFARegistrationV2", "BlockLegacyAuthentication", "mdo_atpprotection"):
        session.add(SecureScoreControl(id=name, title="Real control", service="AzureAD", state="Default",
                                       raw_json={"id": name}))
    await session.commit()

    assert (await demo_status(session))["demo_data"] is False
    assert await clear_demo(session) == {}
    assert await _count(session, SecureScoreControl) == 4


@pytest.mark.asyncio
async def test_real_footprint_column_without_a_run_is_not_demo_data(session) -> None:
    # A derive step run outside a collection run writes NULL run ids; that is still real data.
    session.add(UserFootprintColumn(key="mail_sent", position=0, label="Mail sent", unit="count",
                                    available=True, reason=None, computed_at=NOW, run_id=None))
    await session.commit()

    assert (await demo_status(session))["demo_data"] is False
    assert await clear_demo(session) == {}
    assert await _count(session, UserFootprintColumn) == 1


@pytest.mark.asyncio
async def test_clear_removes_exactly_what_the_seed_added(session) -> None:
    seeded = await seed_demo(session, now=NOW)
    assert (await demo_status(session))["demo_data"] is True

    for gen in all_generators():
        # Everything in a generator's table is a demo row, and the marker finds every one of them.
        assert await gen.real_count(session) == 0, gen.table
        if seeded.counts.get(gen.table):
            assert await gen.count(session) == seeded.counts[gen.table], gen.table

    removed = await clear_demo(session)
    for table, n in seeded.counts.items():
        if n:
            assert removed.get(table) == n, table
    for gen in all_generators():
        assert await _count(session, gen.model) == 0, gen.table
    assert (await demo_status(session))["demo_data"] is False
