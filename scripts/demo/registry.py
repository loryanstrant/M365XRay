"""Registry of demo-data generators, one per table.

Each collector that adds a table also adds a generator for it::

    from scripts.demo.registry import DemoGenerator, demo_generator

    @demo_generator("users", order=20)
    class UsersDemo(DemoGenerator):
        model = User

        def generate(self, rng, ctx):
            return [{"id": p.object_id, "display_name": p.display_name, ...}
                    for p in ctx.tenant.people]

        def demo_rows(self):
            return User.id.startswith(DEMO_GUID_PREFIX)

``order`` decides the insert order (lower first) and clearing runs in reverse,
so a table is always seeded after the tables it references and cleared before
them. ``demo_rows()`` is the marker: the SQL condition that picks out demo rows
and nothing else. ``clear`` and the "is demo data loaded?" check are built on
it, which is how clearing can never touch real collected rows.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, TypeVar

from sqlalchemy import ColumnElement, delete, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from scripts.demo.tenant import DemoTenant
from shared.db import Base

# Tables a generator may never touch: credentials, settings and sign-in accounts.
PROTECTED_TABLES = frozenset({"app_config", "app_users", "branding_asset"})


@dataclass
class DemoContext:
    """What every generator can read while seeding."""

    tenant: DemoTenant
    #: "Now" for the seed. Fixed in tests; generators date rows relative to it.
    now: datetime
    seed: int
    #: Rows already inserted this seed, by table, as ORM objects (with their
    #: database-assigned keys), so a later generator can reference them.
    inserted: dict[str, list[Any]] = field(default_factory=dict)


class DemoGenerator:
    """Base class: subclass, set ``model``, implement ``generate`` and ``demo_rows``."""

    #: Set by :func:`demo_generator`.
    table: ClassVar[str]
    order: ClassVar[int]
    #: The ORM model the rows are for.
    model: ClassVar[type[Base]]

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        """Return the demo rows as column dicts. Must be deterministic for ``rng`` and ``ctx``."""
        raise NotImplementedError

    def demo_rows(self) -> ColumnElement[bool]:
        """SQL condition matching this table's demo rows, and only those."""
        raise NotImplementedError

    async def after_seed(self, session: AsyncSession, ctx: DemoContext) -> None:
        """Optional hook, run for every generator once all the demo tables are inserted (derived tables)."""
        return None

    async def clear(self, session: AsyncSession) -> int:
        """Delete this table's demo rows. Returns how many went."""
        result = await session.execute(delete(self.model).where(self.demo_rows()))
        return result.rowcount or 0

    async def count(self, session: AsyncSession) -> int:
        """How many demo rows the table holds."""
        return (
            await session.scalar(
                select(func.count()).select_from(self.model).where(self.demo_rows())
            )
        ) or 0

    async def real_count(self, session: AsyncSession) -> int:
        """How many rows the table holds that are *not* demo rows."""
        return (
            await session.scalar(
                select(func.count()).select_from(self.model).where(not_(self.demo_rows()))
            )
        ) or 0


_REGISTRY: dict[str, DemoGenerator] = {}

G = TypeVar("G", bound=type[DemoGenerator])


def demo_generator(table: str, order: int):
    """Register a :class:`DemoGenerator` subclass for ``table``."""

    def register(cls: G) -> G:
        if table in PROTECTED_TABLES:
            raise ValueError(f"Demo data may never touch {table!r}.")
        if table in _REGISTRY:
            raise ValueError(f"A demo generator for {table!r} is already registered.")
        model_table = getattr(getattr(cls, "model", None), "__tablename__", None)
        if model_table != table:
            raise ValueError(
                f"Demo generator {cls.__name__} is registered for {table!r} "
                f"but its model is for {model_table!r}."
            )
        cls.table = table
        cls.order = order
        _REGISTRY[table] = cls()
        return cls

    return register


def all_generators() -> list[DemoGenerator]:
    """Every registered generator in insert order (``order``, then table name)."""
    import scripts.demo.generators  # noqa: F401  (importing registers them)

    return sorted(_REGISTRY.values(), key=lambda g: (g.order, g.table))


def unregister(table: str) -> None:
    """Remove a generator (tests only)."""
    _REGISTRY.pop(table, None)
