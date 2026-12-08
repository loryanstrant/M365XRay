"""Object-table upsert: run tracking, change counting and soft delete.

The helpers address ``first_seen_run_id`` / ``last_seen_run_id`` / ``deleted_at``
/ ``updated_at`` by name, so a throwaway model with those columns stands in for
the real object tables (and for issue #7's shared mixin).
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import DateTime, Integer, Text, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.db import engine
from shared.upsert import mark_deleted, soft_delete_missing, upsert_objects


class _Base(DeclarativeBase):
    pass


class Member(_Base):
    __tablename__ = "upsert_test_members"

    group_id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    role: Mapped[str | None] = mapped_column(Text)
    first_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    last_seen_run_id: Mapped[int | None] = mapped_column(Integer)
    deleted_at = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at = mapped_column(DateTime(timezone=True), nullable=True)


class NoTracking(_Base):
    __tablename__ = "upsert_test_untracked"

    id: Mapped[str] = mapped_column(Text, primary_key=True)


@pytest_asyncio.fixture(autouse=True)
async def _tables():
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.drop_all)


_KEY = ["group_id", "user_id"]


def _m(g: str, u: str, role: str = "member") -> dict:
    return {"group_id": g, "user_id": u, "role": role}


async def _all(session) -> dict[tuple, Member]:
    session.expire_all()
    return {(m.group_id, m.user_id): m for m in (await session.execute(select(Member))).scalars()}


async def test_insert_update_unchanged_counts_and_first_seen_kept(session):
    c1 = await upsert_objects(session, Member, [_m("g1", "u1"), _m("g1", "u2")], key=_KEY, run_id=1)
    await session.commit()
    assert (c1.inserted, c1.updated, c1.unchanged) == (2, 0, 0)

    c2 = await upsert_objects(
        session, Member, [_m("g1", "u1", "owner"), _m("g1", "u2"), _m("g2", "u1")], key=_KEY, run_id=2
    )
    await session.commit()
    assert (c2.inserted, c2.updated, c2.unchanged) == (1, 1, 1)
    assert c2.changed_keys == [("g1", "u1")]
    rows = await _all(session)
    assert rows[("g1", "u1")].role == "owner"
    assert rows[("g1", "u1")].first_seen_run_id == 1
    assert rows[("g1", "u1")].last_seen_run_id == 2
    assert rows[("g2", "u1")].first_seen_run_id == 2
    assert rows[("g1", "u1")].updated_at is not None


async def test_soft_delete_missing_and_restore(session):
    await upsert_objects(session, Member, [_m("g1", "u1"), _m("g1", "u2"), _m("g2", "u3")], key=_KEY, run_id=1)
    await upsert_objects(session, Member, [_m("g1", "u1")], key=_KEY, run_id=2)
    # Scoped: only g1's rows are this sweep's business.
    n = await soft_delete_missing(session, Member, seen_since_run_id=2, scope={"group_id": "g1"})
    await session.commit()
    assert n == 1
    rows = await _all(session)
    assert rows[("g1", "u2")].deleted_at is not None
    assert rows[("g2", "u3")].deleted_at is None  # out of scope
    assert len(rows) == 3  # never hard-deleted

    # Seen again: restored, and counted as an update.
    c = await upsert_objects(session, Member, [_m("g1", "u2")], key=_KEY, run_id=3)
    await session.commit()
    assert c.updated == 1
    assert (await _all(session))[("g1", "u2")].deleted_at is None

    # Already-deleted rows aren't re-stamped by a later sweep.
    assert await soft_delete_missing(session, Member, seen_since_run_id=4) == 3
    assert await soft_delete_missing(session, Member, seen_since_run_id=5) == 0


async def test_mark_deleted_by_id(session):
    await upsert_objects(session, Member, [_m("g1", "u1"), _m("g2", "u1")], key=_KEY, run_id=1)
    assert await mark_deleted(session, Member, key="group_id", ids=["g1", "g1", None]) == 1
    await session.commit()
    assert (await _all(session))[("g1", "u1")].deleted_at is not None


async def test_duplicates_in_one_call_collapse(session):
    c = await upsert_objects(session, Member, [_m("g1", "u1", "a"), _m("g1", "u1", "b")], key=_KEY, run_id=1)
    await session.commit()
    assert c.inserted == 1
    assert (await _all(session))[("g1", "u1")].role == "b"


async def test_empty_rows_noop(session):
    c = await upsert_objects(session, Member, [], key=_KEY, run_id=1)
    assert (c.inserted, c.updated) == (0, 0)


async def test_model_without_tracking_columns_is_refused(session):
    with pytest.raises(TypeError, match="last_seen_run_id"):
        await upsert_objects(session, NoTracking, [{"id": "x"}], key=["id"], run_id=1)
