"""Seed, clear and report on demo data. The API and the CLI both call these.

Demo state is derived, not stored: demo data is "loaded" exactly when any
registered table holds demo-marked rows. There is no flag that can drift from
what the tables actually contain.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from scripts.demo.registry import DemoContext, all_generators
from scripts.demo.tenant import DEFAULT_SEED, build_tenant


class RealDataPresent(Exception):
    """Real collected rows exist, so demo data would mix with them."""

    def __init__(self, tables: dict[str, int]):
        self.tables = tables
        names = ", ".join(sorted(tables))
        super().__init__(
            f"Your tenant's data is already in M365 X-Ray ({names}), so demo data would mix "
            "with it. Demo data is for trying the app before you run a collection."
        )


@dataclass
class SeedResult:
    #: "seeded" — rows inserted; "already_loaded" — demo data was there and
    #: ``reset`` was not asked for, so nothing changed.
    status: str
    counts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"status": self.status, "counts": self.counts, "demo_data": True}


async def demo_counts(session: AsyncSession) -> dict[str, int]:
    """Demo rows per registered table (tables with none are left out)."""
    out: dict[str, int] = {}
    for gen in all_generators():
        n = await gen.count(session)
        if n:
            out[gen.table] = n
    return out


async def demo_status(session: AsyncSession) -> dict:
    counts = await demo_counts(session)
    return {"demo_data": bool(counts)}


async def clear_demo(session: AsyncSession) -> dict[str, int]:
    """Delete every demo-marked row, in reverse insert order. Real rows stay."""
    removed: dict[str, int] = {}
    for gen in reversed(all_generators()):
        n = await gen.clear(session)
        if n:
            removed[gen.table] = n
    await session.commit()
    return removed


async def seed_demo(
    session: AsyncSession,
    *,
    reset: bool = False,
    seed: int = DEFAULT_SEED,
    now: datetime | None = None,
) -> SeedResult:
    """Load the fictional demo tenant.

    Idempotent: when demo data is already loaded this does nothing unless
    ``reset`` is set, in which case the demo rows are cleared and seeded again.
    Refuses (:class:`RealDataPresent`) when real collected rows exist.
    """
    gens = all_generators()
    real = {g.table: n for g in gens if (n := await g.real_count(session))}
    if real:
        raise RealDataPresent(real)

    existing = await demo_counts(session)
    if existing:
        if not reset:
            return SeedResult(status="already_loaded", counts=existing)
        await clear_demo(session)

    ctx = DemoContext(
        tenant=build_tenant(seed),
        now=now or datetime.now(timezone.utc),
        seed=seed,
    )
    counts: dict[str, int] = {}
    for gen in gens:
        # One RNG per table, seeded from the table name, so adding a generator
        # never changes what the existing ones produce.
        rng = random.Random(f"{seed}:{gen.table}")
        rows = gen.generate(rng, ctx)
        objs = [gen.model(**row) for row in rows]
        session.add_all(objs)
        await session.flush()
        ctx.inserted[gen.table] = objs
        counts[gen.table] = len(objs)
    for gen in gens:
        await gen.after_seed(session, ctx)
    await session.commit()
    return SeedResult(status="seeded", counts=counts)
