"""Tests for the dialect-aware bulk upsert (dedupe + idempotency).

No collector table exists yet, so the tests use a throwaway model with a
composite key on its own metadata, created and dropped around each test.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import Text, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.db import engine
from shared.upsert import bulk_upsert


class _Base(DeclarativeBase):
    pass


class Item(_Base):
    __tablename__ = "upsert_test_items"

    scope_id: Mapped[str] = mapped_column(Text, primary_key=True)
    item_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)


_KEYS = ["scope_id", "item_id"]
_UPDATE = ["text"]


@pytest_asyncio.fixture(autouse=True)
async def _items_table():
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.drop_all)


def _row(scope: str, item: str, text: str) -> dict:
    return {"scope_id": scope, "item_id": item, "owner": "u1", "text": text}


async def _count(session) -> int:
    return (await session.execute(select(func.count()).select_from(Item))).scalar_one()


async def _text(session, scope: str, item: str) -> str | None:
    return await session.scalar(
        select(Item.text).where(Item.scope_id == scope, Item.item_id == item)
    )


@pytest.mark.asyncio
async def test_dedupes_duplicate_conflict_keys_in_one_batch(session):
    # Two rows with the same composite key must not raise "cannot affect row twice".
    n = await bulk_upsert(
        session,
        Item,
        [_row("s1", "i1", "A"), _row("s1", "i1", "B"), _row("s1", "i2", "C")],
        index_elements=_KEYS,
        update_keys=_UPDATE,
    )
    await session.commit()
    assert n == 2  # de-duplicated
    assert await _count(session) == 2
    # Last occurrence wins for the duplicated key.
    assert await _text(session, "s1", "i1") == "B"


@pytest.mark.asyncio
async def test_same_item_id_in_another_scope_is_a_different_row(session):
    await bulk_upsert(
        session, Item, [_row("s1", "i1", "A"), _row("s2", "i1", "B")],
        index_elements=_KEYS, update_keys=_UPDATE,
    )
    await session.commit()
    assert await _count(session) == 2


@pytest.mark.asyncio
async def test_upsert_is_idempotent_across_calls(session):
    await bulk_upsert(session, Item, [_row("s1", "i1", "A")], index_elements=_KEYS, update_keys=_UPDATE)
    await bulk_upsert(session, Item, [_row("s1", "i1", "Z")], index_elements=_KEYS, update_keys=_UPDATE)
    await session.commit()
    assert await _count(session) == 1
    assert await _text(session, "s1", "i1") == "Z"


@pytest.mark.asyncio
async def test_without_update_keys_a_conflict_is_ignored(session):
    await bulk_upsert(session, Item, [_row("s1", "i1", "A")], index_elements=_KEYS)
    await bulk_upsert(session, Item, [_row("s1", "i1", "Z")], index_elements=_KEYS)
    await session.commit()
    assert await _count(session) == 1
    assert await _text(session, "s1", "i1") == "A"


@pytest.mark.asyncio
async def test_empty_rows_noop(session):
    assert await bulk_upsert(session, Item, [], index_elements=_KEYS) == 0
