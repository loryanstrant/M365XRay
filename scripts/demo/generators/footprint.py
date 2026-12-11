"""Demo rows for ``user_footprint`` and ``user_footprint_column`` (derived, issue #58).

Nothing is generated here: the figures come from the same computation the ``footprint.build`` derive step runs
(:func:`shared.footprint_store.rebuild`), so the demo cannot drift from it. The hook :meth:`after_seed` runs it
once every demo table is in, and the generators below only give the two tables their demo marker so clearing
demo data removes the rows.
"""
from __future__ import annotations

import logging
import random
from typing import Any

from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.footprint_models import UserFootprint, UserFootprintColumn

logger = logging.getLogger("scripts.demo.footprint")


@demo_generator("user_footprint", order=870)
class UserFootprintDemo(DemoGenerator):
    model = UserFootprint

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return []

    async def after_seed(self, session: AsyncSession, ctx: DemoContext) -> None:
        from shared import footprint_store

        try:
            async with session.begin_nested():  # a failure rolls back only this, not the demo rows
                await footprint_store.rebuild(session, run_id=None, now=ctx.now)
        except Exception:  # demo data must still load; the pages say the figures are not built yet
            logger.exception("Building the demo footprint table failed")

    def demo_rows(self) -> ColumnElement[bool]:
        return UserFootprint.user_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("user_footprint_column", order=871)
class UserFootprintColumnDemo(DemoGenerator):
    model = UserFootprintColumn

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return []

    def demo_rows(self) -> ColumnElement[bool]:
        # A derive run outside a collection run also writes NULL run ids, so NULL alone is not enough:
        # the column rows are demo rows only while the demo people's footprint rows exist beside them.
        demo_people = select(UserFootprint.user_id).where(UserFootprint.user_id.startswith(DEMO_GUID_PREFIX))
        return and_(UserFootprintColumn.run_id.is_(None), demo_people.exists())
