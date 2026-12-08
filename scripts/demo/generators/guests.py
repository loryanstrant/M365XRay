"""Demo rows for ``guests`` and ``user_sponsors`` (collector ``entra.guests``, issue #16).

The guests are the demo guests the ``users`` generator makes (``Demo Guest
001`` … from reserved ``.example`` partner domains); this rebuilds them from
the same seed and derives each one's domain and activity state with the same
pure functions the collector and derive step use. Sponsors are demo people
(mostly department heads and their staff), one demo group, and some guests
deliberately have none so the "without sponsor" figures have something to show.

Markers: guest IDs and sponsor rows' ``user_id`` start with the demo GUID prefix.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows as demo_group_rows
from scripts.demo.generators.users import demo_users
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.guest_activity import guest_row
from shared.guest_models import Guest, UserSponsor


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _guests(ctx: DemoContext) -> list[dict[str, Any]]:
    users = demo_users(random.Random(f"{ctx.seed}:users"), ctx)
    return [u for u in users if u["user_type"] == "Guest"]


def _sponsors(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    """Guest ID → sponsor rows. Deterministic from the seed."""
    rng = random.Random(f"{ctx.seed}:user_sponsors")
    people = ctx.tenant.people
    heads = [p for p in people if p.job_title.startswith("Head of")]
    group = next((g for g in demo_group_rows(ctx) if g["display_name"] == "Sales team"), None)
    out: dict[str, list[dict[str, Any]]] = {}
    for n, g in enumerate(_guests(ctx), start=1):
        roll = rng.random()
        chosen: list[dict[str, Any]] = []
        if roll < 0.2:
            pass  # no sponsor
        else:
            first = rng.choice(heads if rng.random() < 0.5 else people)
            picks = [first]
            if roll > 0.85:
                picks.append(rng.choice(people))
            for p in dict.fromkeys(picks):
                chosen.append({"sponsor_id": p.object_id, "sponsor_type": "user",
                               "display_name": p.display_name,
                               "user_principal_name": p.upn, "mail": p.mail})
            if group and n % 9 == 0:
                chosen.append({"sponsor_id": group["id"], "sponsor_type": "group",
                               "display_name": group["display_name"],
                               "user_principal_name": None, "mail": group["mail"]})
        out[g["id"]] = [{"user_id": g["id"], **c, "raw_json": {"demo": True},
                         "updated_at": _seen_at(ctx)} for c in chosen]
    return out


@demo_generator("guests", order=32)
class GuestsDemo(DemoGenerator):
    model = Guest

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = _seen_at(ctx)
        sponsors = _sponsors(ctx)
        rows = []
        for u in _guests(ctx):
            row = guest_row(u, now=ctx.now)
            rows.append({
                **row,
                "sponsor_count": len(sponsors.get(u["id"], [])),
                "sponsors_collected_at": seen,
                "raw_json": {"demo": True, "id": u["id"]},
                "updated_at": seen,
            })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return Guest.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("user_sponsors", order=33)
class UserSponsorsDemo(DemoGenerator):
    model = UserSponsor

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [r for rows in _sponsors(ctx).values() for r in rows]

    def demo_rows(self) -> ColumnElement[bool]:
        return UserSponsor.user_id.startswith(DEMO_GUID_PREFIX)
